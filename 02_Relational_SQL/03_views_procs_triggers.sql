-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 2.3: views (3), functions (2), procedures (2) and triggers (2)
-- Installed by the setup container after the seed data is loaded, so that the
-- triggers do not fire for historic rows. Tests: 05_programming_tests.sql
--
-- Business errors use their own SQLSTATE codes:
--   CR001 invalid time slot          CR011 shipment not ready for dispatch
--   CR002 dock not available         CR012 truck not available
--   CR003 cargo does not suit dock   CR013 truck cannot hold the temperature
--   CR004 slot already taken         CR014 truck too small
-- ============================================================================

-- ---------------------------------------------------------------- 1. Views
CREATE OR REPLACE VIEW vw_hub_dock_availability AS
SELECT
    h.hub_id, h.hub_code, h.city,
    d.dock_id, d.dock_code, d.temp_zone_min_c, d.temp_zone_max_c, d.max_capacity_kg, d.dock_status,
    count(r.reservation_id) AS active_reservations
FROM hubs h
JOIN loading_docks d ON d.hub_id = h.hub_id
LEFT JOIN dock_reservations r
       ON r.dock_id = d.dock_id AND r.reservation_status IN ('CONFIRMED', 'CHECKED_IN')
GROUP BY h.hub_id, d.dock_id;

CREATE OR REPLACE VIEW vw_coldchain_compliance_summary AS
SELECT
    h.hub_code AS origin_hub_code,
    s.cargo_category,
    count(*)                                     AS total_shipments,
    count(*) FILTER (WHERE s.breach_count = 0)   AS compliant_shipments,
    count(*) FILTER (WHERE s.breach_count > 0)   AS breached_shipments,
    round(100.0 * count(*) FILTER (WHERE s.breach_count = 0) / count(*), 2) AS compliance_rate_pct
FROM shipments s
JOIN hubs h ON h.hub_id = s.origin_hub_id
GROUP BY h.hub_code, s.cargo_category;

CREATE OR REPLACE VIEW vw_highvalue_atrisk_shipments AS
SELECT
    s.shipment_id, s.tracking_number, c.company_name, c.customer_tier, s.cargo_category,
    s.declared_value_pkr, s.shipment_status, s.breach_count, s.sla_deadline_utc
FROM shipments s
JOIN customers c ON c.customer_id = s.customer_id
WHERE s.breach_count > 0
   OR (s.cargo_category = 'VACCINE' AND s.declared_value_pkr >= 1000000);

-- ------------------------------------------------------------ 2. Functions
-- Risk score from 0 to 100: cargo type (10-40) + breaches (0-40) + value (5-20)
CREATE OR REPLACE FUNCTION fn_calculate_coldchain_riskscore(p_shipment_id BIGINT)
RETURNS INTEGER
LANGUAGE sql STABLE AS $$
    SELECT coalesce((
        SELECT CASE s.cargo_category
                   WHEN 'VACCINE' THEN 40
                   WHEN 'PHARMA' THEN 30
                   WHEN 'DAIRY_MEAT' THEN 20
                   ELSE 10
               END
             + least(s.breach_count * 20, 40)
             + CASE
                   WHEN s.declared_value_pkr >= 2000000 THEN 20
                   WHEN s.declared_value_pkr >= 500000 THEN 10
                   ELSE 5
               END
        FROM shipments s
        WHERE s.shipment_id = p_shipment_id
    ), 0);
$$;

-- Docks at one hub that suit the cargo and are free for the whole slot
CREATE OR REPLACE FUNCTION fn_get_compatible_docks(
    p_hub_id INTEGER, p_min_temp NUMERIC, p_max_temp NUMERIC,
    p_slot_start TIMESTAMPTZ, p_slot_end TIMESTAMPTZ, p_weight_kg NUMERIC DEFAULT 0
)
RETURNS TABLE (
    dock_id INTEGER, dock_code VARCHAR, temp_zone_min_c NUMERIC, temp_zone_max_c NUMERIC, max_capacity_kg NUMERIC
)
LANGUAGE sql STABLE AS $$
    SELECT d.dock_id, d.dock_code, d.temp_zone_min_c, d.temp_zone_max_c, d.max_capacity_kg
    FROM loading_docks d
    WHERE d.hub_id = p_hub_id
      AND d.dock_status = 'OPERATIONAL'
      AND d.temp_zone_min_c <= p_min_temp
      AND d.temp_zone_max_c >= p_max_temp
      AND d.max_capacity_kg >= p_weight_kg
      AND NOT EXISTS (
          SELECT 1 FROM dock_reservations r
          WHERE r.dock_id = d.dock_id
            AND r.reservation_status IN ('CONFIRMED', 'CHECKED_IN')
            AND tstzrange(r.slot_start_utc, r.slot_end_utc) && tstzrange(p_slot_start, p_slot_end)
      );
$$;

-- ----------------------------------------------------------- 3. Procedures
-- Both lock rows in the same order (shipment, truck, dock), which prevents deadlocks.
CREATE OR REPLACE PROCEDURE sp_reserve_dock_slot(
    p_dock_id INTEGER, p_shipment_id BIGINT, p_slot_start TIMESTAMPTZ, p_slot_end TIMESTAMPTZ,
    INOUT p_reservation_id BIGINT DEFAULT NULL
)
LANGUAGE plpgsql AS $$
DECLARE
    v_dock loading_docks%ROWTYPE;
    v_ship shipments%ROWTYPE;
BEGIN
    IF p_slot_end <= p_slot_start THEN
        RAISE EXCEPTION 'The slot must end after it starts.' USING ERRCODE = 'CR001';
    END IF;
    IF p_slot_end <= now() THEN
        RAISE EXCEPTION 'This slot is already over.' USING ERRCODE = 'CR001';
    END IF;

    SELECT * INTO v_ship FROM shipments WHERE shipment_id = p_shipment_id FOR NO KEY UPDATE;
    IF NOT FOUND OR v_ship.shipment_status IN ('CANCELLED', 'DELIVERED') THEN
        RAISE EXCEPTION 'Shipment % does not exist or is already closed.', p_shipment_id USING ERRCODE = 'CR003';
    END IF;

    -- Two people booking the same dock queue here, so the second one sees the first booking
    SELECT * INTO v_dock FROM loading_docks WHERE dock_id = p_dock_id FOR NO KEY UPDATE;
    IF NOT FOUND OR v_dock.dock_status <> 'OPERATIONAL' THEN
        RAISE EXCEPTION 'Dock % does not exist or is not in service.', p_dock_id USING ERRCODE = 'CR002';
    END IF;

    IF v_dock.temp_zone_min_c > v_ship.req_min_temp_c OR v_dock.temp_zone_max_c < v_ship.req_max_temp_c THEN
        RAISE EXCEPTION 'Dock % covers % to % C, but the cargo needs % to % C.', v_dock.dock_code,
            v_dock.temp_zone_min_c, v_dock.temp_zone_max_c, v_ship.req_min_temp_c, v_ship.req_max_temp_c
            USING ERRCODE = 'CR003';
    END IF;
    IF v_ship.cargo_weight_kg > v_dock.max_capacity_kg THEN
        RAISE EXCEPTION 'The cargo weighs % kg, above the dock limit of % kg.', v_ship.cargo_weight_kg,
            v_dock.max_capacity_kg USING ERRCODE = 'CR003';
    END IF;

    INSERT INTO dock_reservations (dock_id, hub_id, shipment_id, slot_start_utc, slot_end_utc)
    VALUES (p_dock_id, v_dock.hub_id, p_shipment_id, p_slot_start, p_slot_end)
    RETURNING reservation_id INTO p_reservation_id;
EXCEPTION
    WHEN exclusion_violation THEN
        RAISE EXCEPTION 'Dock % is already booked for part of that time.', v_dock.dock_code USING ERRCODE = 'CR004';
END;
$$;

CREATE OR REPLACE PROCEDURE sp_dispatch_shipment_and_manifest(
    p_shipment_id BIGINT, p_reefer_id INTEGER, p_customs_code VARCHAR, p_total_packages INTEGER,
    INOUT p_manifest_id BIGINT DEFAULT NULL
)
LANGUAGE plpgsql AS $$
DECLARE
    v_ship shipments%ROWTYPE;
    v_unit reefer_units%ROWTYPE;
BEGIN
    SELECT * INTO v_ship FROM shipments WHERE shipment_id = p_shipment_id FOR NO KEY UPDATE;
    IF NOT FOUND OR v_ship.shipment_status <> 'BOOKED' THEN
        RAISE EXCEPTION 'Shipment % does not exist or is not waiting for dispatch.', p_shipment_id USING ERRCODE = 'CR011';
    END IF;

    SELECT * INTO v_unit FROM reefer_units WHERE reefer_id = p_reefer_id FOR NO KEY UPDATE;
    IF NOT FOUND OR v_unit.health_status <> 'AVAILABLE' THEN
        RAISE EXCEPTION 'Truck % does not exist or is not available.', p_reefer_id USING ERRCODE = 'CR012';
    END IF;
    IF v_unit.min_temp_capability_c > v_ship.req_min_temp_c OR v_unit.max_temp_capability_c < v_ship.req_max_temp_c THEN
        RAISE EXCEPTION 'Truck % cannot hold % to % C.', v_unit.unit_code, v_ship.req_min_temp_c, v_ship.req_max_temp_c
            USING ERRCODE = 'CR013';
    END IF;
    IF v_ship.cargo_weight_kg > v_unit.payload_capacity_kg THEN
        RAISE EXCEPTION 'The cargo weighs % kg, above the truck limit of % kg.', v_ship.cargo_weight_kg,
            v_unit.payload_capacity_kg USING ERRCODE = 'CR014';
    END IF;

    UPDATE reefer_units SET health_status = 'IN_TRANSIT' WHERE reefer_id = p_reefer_id;
    UPDATE shipments
    SET reefer_id = p_reefer_id, shipment_status = 'DISPATCHED', dispatched_at = now()
    WHERE shipment_id = p_shipment_id;
    INSERT INTO cargo_manifests (shipment_id, customs_code, total_packages, gross_weight_kg, billing_amount_pkr)
    VALUES (p_shipment_id, p_customs_code, p_total_packages, v_ship.cargo_weight_kg, v_ship.freight_fee_pkr)
    RETURNING manifest_id INTO p_manifest_id;

    -- The truck has left, so the dock where it was loaded is free again
    UPDATE dock_reservations SET reservation_status = 'COMPLETED'
    WHERE shipment_id = p_shipment_id AND hub_id = v_ship.origin_hub_id AND reservation_status = 'CHECKED_IN';
END;
$$;

-- ------------------------------------------------------------- 4. Triggers
-- The first reading after dispatch sets the shipment to IN_TRANSIT. An out-of-range
-- reading creates an alert, raises the breach counter and, when critical, marks the
-- open shipment as BREACHED. While an alert is still being handled, more readings of
-- the same problem do not add another one. Works on whole batches.
CREATE OR REPLACE FUNCTION trg_fn_telemetry_breach_audit() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    -- Fixed lock order, so two batches touching the same shipments cannot deadlock
    PERFORM 1 FROM shipments
    WHERE shipment_id IN (SELECT n.shipment_id FROM new_rows n WHERE NOT n.is_duplicate_flag)
    ORDER BY shipment_id
    FOR NO KEY UPDATE;

    UPDATE shipments SET shipment_status = 'IN_TRANSIT'
    WHERE shipment_status = 'DISPATCHED'
      AND shipment_id IN (SELECT n.shipment_id FROM new_rows n WHERE NOT n.is_duplicate_flag);

    WITH out_of_range AS (
        SELECT DISTINCT ON (s.shipment_id)
            s.shipment_id, n.reefer_id, n.telemetry_id, n.hub_id, n.temp_c, s.req_min_temp_c, s.req_max_temp_c, k.severity
        FROM new_rows n
        JOIN shipments s ON s.shipment_id = n.shipment_id
        CROSS JOIN LATERAL (
            SELECT CASE
                WHEN s.cargo_category IN ('VACCINE', 'PHARMA') THEN 'CRITICAL'
                WHEN greatest(n.temp_c - s.req_max_temp_c, s.req_min_temp_c - n.temp_c) > 2.0 THEN 'CRITICAL'
                ELSE 'WARNING'
            END AS severity
        ) k
        WHERE NOT n.is_duplicate_flag
          AND n.temp_c NOT BETWEEN s.req_min_temp_c AND s.req_max_temp_c
        ORDER BY s.shipment_id, (k.severity = 'CRITICAL') DESC, n.recorded_at_utc
    ),
    new_alerts AS (
        INSERT INTO compliance_breach_alerts (
            shipment_id, reefer_id, telemetry_id, hub_id, observed_temp_c, allowed_min_temp_c, allowed_max_temp_c, severity
        )
        SELECT * FROM out_of_range o
        WHERE NOT EXISTS (
            SELECT 1 FROM compliance_breach_alerts a
            WHERE a.shipment_id = o.shipment_id
              AND a.resolution_status <> 'RESOLVED'
              AND (a.severity = 'CRITICAL' OR o.severity = 'WARNING')
        )
        RETURNING shipment_id, severity
    ),
    per_shipment AS (
        SELECT shipment_id, count(*) AS alerts, bool_or(severity = 'CRITICAL') AS has_critical
        FROM new_alerts
        GROUP BY shipment_id
    )
    UPDATE shipments s
    SET breach_count = s.breach_count + p.alerts,
        shipment_status = CASE
            WHEN p.has_critical AND s.shipment_status IN ('DISPATCHED', 'IN_TRANSIT') THEN 'BREACHED'
            ELSE s.shipment_status
        END
    FROM per_shipment p
    WHERE s.shipment_id = p.shipment_id;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE TRIGGER trg_telemetry_breach_audit
AFTER INSERT ON coldchain_telemetry_logs
REFERENCING NEW TABLE AS new_rows
FOR EACH STATEMENT EXECUTE FUNCTION trg_fn_telemetry_breach_audit();

-- Refuses active bookings on a dock that is out of service, and records every
-- new booking and status change. Overlaps are refused by ex_dock_res_active_slot.
CREATE OR REPLACE FUNCTION trg_fn_dock_reservation_guard_and_audit() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.reservation_status = OLD.reservation_status THEN
        RETURN NULL;
    END IF;
    IF NEW.reservation_status IN ('CONFIRMED', 'CHECKED_IN')
       AND NOT EXISTS (SELECT 1 FROM loading_docks WHERE dock_id = NEW.dock_id AND dock_status = 'OPERATIONAL') THEN
        RAISE EXCEPTION 'Dock % is not in service.', NEW.dock_id USING ERRCODE = 'CR002';
    END IF;
    INSERT INTO dock_audit_log (reservation_id, dock_id, shipment_id, action_type, old_status, new_status)
    VALUES (
        NEW.reservation_id, NEW.dock_id, NEW.shipment_id,
        CASE
            WHEN TG_OP = 'INSERT' THEN 'INSERT'
            WHEN NEW.reservation_status = 'CANCELLED' THEN 'CANCELLED'
            ELSE 'STATUS_CHANGE'
        END,
        CASE WHEN TG_OP = 'UPDATE' THEN OLD.reservation_status END,
        NEW.reservation_status
    );
    RETURN NULL;
END;
$$;

CREATE OR REPLACE TRIGGER trg_dock_reservation_guard_and_audit
AFTER INSERT OR UPDATE ON dock_reservations
FOR EACH ROW EXECUTE FUNCTION trg_fn_dock_reservation_guard_and_audit();
