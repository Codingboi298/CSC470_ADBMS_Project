-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Preventing spoilage: early warnings, rescue options, the decisions staff take,
-- and the value at risk. Installed after 04_business_logic.sql.
-- Tests: 08_spoilage_prevention_tests.sql
--
-- More business errors:
--   CR031 shipment not on the road   CR032 warning not open
-- ============================================================================

INSERT INTO status_rules VALUES
    ('warning', 'OPEN', 'ACTED'),       -- staff moved the cargo
    ('warning', 'OPEN', 'CLOSED'),      -- the problem went away, or was fixed on the road
    ('warning', 'OPEN', 'TOO_LATE');    -- the limit was crossed first

-- Where each hub is, for distances
CREATE TABLE hub_locations (
    hub_id     INTEGER       NOT NULL,
    latitude   NUMERIC(9,6)  NOT NULL,
    longitude  NUMERIC(9,6)  NOT NULL,
    CONSTRAINT pk_hub_locations PRIMARY KEY (hub_id),
    CONSTRAINT fk_hub_locations_hub FOREIGN KEY (hub_id) REFERENCES hubs (hub_id)
);
INSERT INTO hub_locations VALUES (1, 24.860700, 67.001100), (2, 31.520400, 74.358700), (3, 33.684400, 73.047900);

-- A steady temperature rise that will cross the limit soon. Raised by the sync worker.
CREATE TABLE early_warnings (
    warning_id          BIGINT         GENERATED ALWAYS AS IDENTITY,
    shipment_id         BIGINT         NOT NULL,
    reefer_id           INTEGER        NOT NULL,
    raised_at_utc       TIMESTAMPTZ(3) NOT NULL,  -- time of the reading that triggered it
    temp_c              NUMERIC(5,2)   NOT NULL,
    limit_c             NUMERIC(5,2)   NOT NULL,
    change_c_per_min    NUMERIC(6,3)   NOT NULL,
    minutes_left        NUMERIC(6,1)   NOT NULL,
    warning_status      VARCHAR(20)    NOT NULL DEFAULT 'OPEN',
    created_at          TIMESTAMPTZ(3) NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_early_warnings PRIMARY KEY (warning_id),
    CONSTRAINT fk_warnings_shipment FOREIGN KEY (shipment_id) REFERENCES shipments (shipment_id),
    CONSTRAINT fk_warnings_reefer FOREIGN KEY (reefer_id) REFERENCES reefer_units (reefer_id),
    CONSTRAINT ck_warnings_status CHECK (warning_status IN ('OPEN', 'ACTED', 'CLOSED', 'TOO_LATE'))
);
CREATE UNIQUE INDEX uq_warnings_open ON early_warnings (shipment_id) WHERE warning_status = 'OPEN';
CREATE INDEX ix_warnings_shipment ON early_warnings (shipment_id, raised_at_utc);
CREATE TRIGGER trg_warning_status AFTER INSERT OR UPDATE OF warning_status ON early_warnings
    FOR EACH ROW EXECUTE FUNCTION trg_fn_status_change('warning', 'warning_status', 'warning_id');

-- What staff decided, and for a change of truck, which truck gave and took the cargo
CREATE TABLE rescue_actions (
    action_id       BIGINT         GENERATED ALWAYS AS IDENTITY,
    shipment_id     BIGINT         NOT NULL,
    warning_id      BIGINT         NULL,
    action_type     VARCHAR(10)    NOT NULL,
    old_reefer_id   INTEGER        NULL,
    new_reefer_id   INTEGER        NULL,
    reservation_id  BIGINT         NULL,
    note            TEXT           NULL,
    decided_by      VARCHAR(128)   NOT NULL DEFAULT fn_actor(),
    decided_at_utc  TIMESTAMPTZ(3) NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_rescue_actions PRIMARY KEY (action_id),
    CONSTRAINT fk_rescue_shipment FOREIGN KEY (shipment_id) REFERENCES shipments (shipment_id),
    CONSTRAINT fk_rescue_warning FOREIGN KEY (warning_id) REFERENCES early_warnings (warning_id),
    CONSTRAINT fk_rescue_old_truck FOREIGN KEY (old_reefer_id) REFERENCES reefer_units (reefer_id),
    CONSTRAINT fk_rescue_new_truck FOREIGN KEY (new_reefer_id) REFERENCES reefer_units (reefer_id),
    CONSTRAINT fk_rescue_booking FOREIGN KEY (reservation_id) REFERENCES dock_reservations (reservation_id),
    CONSTRAINT ck_rescue_type CHECK (
        (action_type = 'TRUCK' AND new_reefer_id IS NOT NULL AND reservation_id IS NULL)
        OR (action_type = 'DOCK' AND reservation_id IS NOT NULL AND new_reefer_id IS NULL)
    )
);
CREATE INDEX ix_rescue_shipment ON rescue_actions (shipment_id);

-- ---------------------------------------------------------- Raising a warning
CREATE PROCEDURE sp_raise_warning(
    p_shipment_id BIGINT, p_reefer_id INTEGER, p_at TIMESTAMPTZ, p_temp NUMERIC, p_limit NUMERIC, p_change NUMERIC, p_minutes_left NUMERIC
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM 1 FROM shipments
    WHERE shipment_id = p_shipment_id AND reefer_id = p_reefer_id AND shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED')
    FOR NO KEY UPDATE;
    -- Nothing to add if the shipment has ended, staff already know, or the limit was already crossed
    IF NOT FOUND
       OR EXISTS (SELECT 1 FROM early_warnings WHERE shipment_id = p_shipment_id AND reefer_id = p_reefer_id
                  AND (warning_status = 'OPEN' OR raised_at_utc > p_at - interval '60 minutes'))
       OR EXISTS (SELECT 1 FROM compliance_breach_alerts WHERE shipment_id = p_shipment_id AND resolution_status <> 'RESOLVED') THEN
        RETURN;
    END IF;
    INSERT INTO early_warnings (shipment_id, reefer_id, raised_at_utc, temp_c, limit_c, change_c_per_min, minutes_left)
    VALUES (p_shipment_id, p_reefer_id, p_at, p_temp, p_limit, p_change, p_minutes_left);
END;
$$;

-- A breach or a delivery ends an open warning
CREATE FUNCTION trg_fn_end_warning() RETURNS TRIGGER
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    UPDATE early_warnings SET warning_status = TG_ARGV[0] WHERE shipment_id = NEW.shipment_id AND warning_status = 'OPEN';
    RETURN NULL;
END;
$$;
CREATE TRIGGER trg_breach_ends_warning AFTER INSERT ON compliance_breach_alerts
    FOR EACH ROW EXECUTE FUNCTION trg_fn_end_warning('TOO_LATE');
CREATE TRIGGER trg_delivery_ends_warning AFTER UPDATE OF shipment_status ON shipments
    FOR EACH ROW WHEN (NEW.shipment_status = 'DELIVERED') EXECUTE FUNCTION trg_fn_end_warning('CLOSED');

-- ------------------------------------------------------------- Rescue options
-- Straight-line distance in km (haversine)
CREATE FUNCTION fn_distance_km(lat1 NUMERIC, lon1 NUMERIC, lat2 NUMERIC, lon2 NUMERIC) RETURNS NUMERIC
LANGUAGE sql IMMUTABLE AS $$
    SELECT (12742 * asin(sqrt(
        power(sin(radians(lat2 - lat1) / 2), 2)
        + cos(radians(lat1)) * cos(radians(lat2)) * power(sin(radians(lon2 - lon1) / 2), 2)
    )))::numeric(8,1);
$$;

-- Minutes on the road: roads are taken as 1.3 times the straight line, at 60 km/h
CREATE FUNCTION fn_drive_minutes(p_km NUMERIC) RETURNS INTEGER LANGUAGE sql IMMUTABLE AS $$
    SELECT ceil(p_km * 1.3)::integer;
$$;

-- Cold docks and spare trucks that can take the load, quickest first.
-- Docks pass fn_get_compatible_docks and trucks the checks of a normal dispatch,
-- so every option on this list can really be booked.
-- A dock is reached by the truck itself. A spare truck drives to meet it half-way.
CREATE FUNCTION fn_rescue_options(p_shipment_id BIGINT, p_latitude NUMERIC, p_longitude NUMERIC, p_per_hub INTEGER DEFAULT 2)
RETURNS TABLE (action_type TEXT, hub_code VARCHAR, dock_id INTEGER, reefer_id INTEGER, code VARCHAR, distance_km NUMERIC, minutes_away INTEGER, slot_start TIMESTAMPTZ, slot_end TIMESTAMPTZ)
LANGUAGE sql STABLE AS $$
    WITH ship AS (
        SELECT * FROM shipments WHERE shipment_id = p_shipment_id AND shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED')
    ),
    near AS (
        SELECT h.hub_id, h.hub_code, k.km, fn_drive_minutes(k.km) AS minutes,
               date_trunc('minute', now()) + fn_drive_minutes(k.km) * interval '1 minute' AS arrival
        FROM hubs h
        JOIN hub_locations l USING (hub_id)
        CROSS JOIN LATERAL (SELECT fn_distance_km(p_latitude, p_longitude, l.latitude, l.longitude) AS km) k
    )
    SELECT 'DOCK', n.hub_code, d.dock_id, NULL::integer, d.dock_code, n.km, n.minutes, n.arrival, n.arrival + interval '4 hours'
    FROM ship s CROSS JOIN near n
    CROSS JOIN LATERAL (
        SELECT * FROM fn_get_compatible_docks(n.hub_id, s.req_min_temp_c, s.req_max_temp_c, n.arrival, n.arrival + interval '4 hours', s.cargo_weight_kg) f
        ORDER BY f.max_capacity_kg, f.dock_id LIMIT p_per_hub
    ) d
    UNION ALL
    SELECT 'TRUCK', n.hub_code, NULL, t.reefer_id, t.unit_code, n.km, ceil(n.minutes / 2.0)::integer, NULL, NULL
    FROM ship s CROSS JOIN near n
    CROSS JOIN LATERAL (
        SELECT * FROM reefer_units r
        WHERE r.home_hub_id = n.hub_id AND r.health_status = 'AVAILABLE'
          AND r.min_temp_capability_c <= s.req_min_temp_c AND r.max_temp_capability_c >= s.req_max_temp_c
          AND r.payload_capacity_kg >= s.cargo_weight_kg
        ORDER BY r.payload_capacity_kg, r.reefer_id LIMIT p_per_hub
    ) t
    ORDER BY 7, 1, 5;
$$;

-- ---------------------------------------------------------------- Decisions
-- Moves the load to another truck. Same checks as a normal dispatch. The old truck
-- goes to maintenance, because its cooling is in doubt.
CREATE PROCEDURE sp_rescue_with_truck(p_shipment_id BIGINT, p_reefer_id INTEGER, p_note TEXT DEFAULT NULL)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_ship    shipments%ROWTYPE;
    v_unit    reefer_units%ROWTYPE;
    v_warning BIGINT;
BEGIN
    SELECT * INTO v_ship FROM shipments WHERE shipment_id = p_shipment_id FOR NO KEY UPDATE;
    IF NOT FOUND OR v_ship.shipment_status NOT IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED') THEN
        RAISE EXCEPTION 'Shipment % does not exist or is not on the road.', p_shipment_id USING ERRCODE = 'CR031';
    END IF;
    PERFORM 1 FROM reefer_units WHERE reefer_id IN (v_ship.reefer_id, p_reefer_id) ORDER BY reefer_id FOR NO KEY UPDATE;
    SELECT * INTO v_unit FROM reefer_units WHERE reefer_id = p_reefer_id;
    IF NOT FOUND OR v_unit.health_status <> 'AVAILABLE' THEN
        RAISE EXCEPTION 'Truck % does not exist or is not available.', p_reefer_id USING ERRCODE = 'CR012';
    END IF;
    IF v_unit.min_temp_capability_c > v_ship.req_min_temp_c OR v_unit.max_temp_capability_c < v_ship.req_max_temp_c THEN
        RAISE EXCEPTION 'Truck % cannot hold % to % C.', v_unit.unit_code, v_ship.req_min_temp_c, v_ship.req_max_temp_c USING ERRCODE = 'CR013';
    END IF;
    IF v_ship.cargo_weight_kg > v_unit.payload_capacity_kg THEN
        RAISE EXCEPTION 'The cargo weighs % kg, above the truck limit of % kg.', v_ship.cargo_weight_kg, v_unit.payload_capacity_kg USING ERRCODE = 'CR014';
    END IF;

    UPDATE shipments SET reefer_id = p_reefer_id WHERE shipment_id = p_shipment_id;
    UPDATE reefer_units SET health_status = 'IN_TRANSIT' WHERE reefer_id = p_reefer_id;
    UPDATE reefer_units SET health_status = 'MAINTENANCE' WHERE reefer_id = v_ship.reefer_id AND health_status = 'IN_TRANSIT';
    UPDATE early_warnings SET warning_status = 'ACTED' WHERE shipment_id = p_shipment_id AND warning_status = 'OPEN' RETURNING warning_id INTO v_warning;
    INSERT INTO rescue_actions (shipment_id, warning_id, action_type, old_reefer_id, new_reefer_id, note)
    VALUES (p_shipment_id, v_warning, 'TRUCK', v_ship.reefer_id, p_reefer_id, p_note);
END;
$$;

-- Sends the truck to a cold dock. Same checks as a normal dock booking.
CREATE PROCEDURE sp_rescue_with_dock(
    p_shipment_id BIGINT, p_dock_id INTEGER, p_slot_start TIMESTAMPTZ, p_slot_end TIMESTAMPTZ, p_note TEXT DEFAULT NULL, INOUT p_reservation_id BIGINT DEFAULT NULL
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_warning BIGINT;
BEGIN
    PERFORM 1 FROM shipments WHERE shipment_id = p_shipment_id AND shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED') FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Shipment % does not exist or is not on the road.', p_shipment_id USING ERRCODE = 'CR031';
    END IF;
    CALL sp_reserve_dock_slot(p_dock_id, p_shipment_id, p_slot_start, p_slot_end, p_reservation_id);
    UPDATE early_warnings SET warning_status = 'ACTED' WHERE shipment_id = p_shipment_id AND warning_status = 'OPEN' RETURNING warning_id INTO v_warning;
    INSERT INTO rescue_actions (shipment_id, warning_id, action_type, reservation_id, note)
    VALUES (p_shipment_id, v_warning, 'DOCK', p_reservation_id, p_note);
END;
$$;

-- The driver solved it, or it was nothing
CREATE PROCEDURE sp_close_warning(p_warning_id BIGINT, p_note TEXT)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM set_config('crlp.note', coalesce(p_note, ''), true);
    UPDATE early_warnings SET warning_status = 'CLOSED' WHERE warning_id = p_warning_id AND warning_status = 'OPEN';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Warning % does not exist or is not open.', p_warning_id USING ERRCODE = 'CR032';
    END IF;
    PERFORM set_config('crlp.note', '', true);
END;
$$;

-- ------------------------------------------------------------- Value at risk
-- Saved: staff acted on a warning, and the cargo arrived without any breach
CREATE VIEW vw_value_at_risk AS
SELECT 'Under alert' AS state, count(*) AS shipments, coalesce(sum(s.declared_value_pkr), 0) AS value_pkr
FROM shipments s
WHERE s.shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED')
  AND EXISTS (SELECT 1 FROM compliance_breach_alerts a WHERE a.shipment_id = s.shipment_id AND a.resolution_status IN ('OPEN', 'ACKNOWLEDGED'))
UNION ALL
SELECT 'Under early warning', count(*), coalesce(sum(s.declared_value_pkr), 0)
FROM shipments s
JOIN early_warnings w ON w.shipment_id = s.shipment_id AND w.warning_status = 'OPEN'
UNION ALL
SELECT 'Saved by early action', count(*), coalesce(sum(s.declared_value_pkr), 0)
FROM shipments s
WHERE s.shipment_status = 'DELIVERED' AND s.breach_count = 0
  AND EXISTS (SELECT 1 FROM rescue_actions r WHERE r.shipment_id = s.shipment_id AND r.warning_id IS NOT NULL);

REVOKE EXECUTE ON PROCEDURE sp_raise_warning, sp_rescue_with_truck, sp_rescue_with_dock, sp_close_warning FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION trg_fn_end_warning FROM PUBLIC;
GRANT EXECUTE ON PROCEDURE sp_raise_warning TO crlp_worker;
GRANT EXECUTE ON PROCEDURE sp_rescue_with_truck, sp_rescue_with_dock, sp_close_warning TO crlp_api;
