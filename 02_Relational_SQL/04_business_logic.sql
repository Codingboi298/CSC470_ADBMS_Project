-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- The shipment life cycle: status rules, audit trail, outbox, the remaining
-- procedures and database roles. Installed after 03_views_procs_triggers.sql.
-- Tests: 06_business_logic_tests.sql
--
-- More business errors:
--   CR020 invalid shipment details   CR022 booking not in the right state
--   CR021 status change not allowed  CR023 alert not in the right state
-- ============================================================================

-- -------------------------------------------------- 1. Allowed status changes
CREATE TABLE status_rules (
    entity      VARCHAR(20) NOT NULL,
    old_status  VARCHAR(20) NOT NULL,
    new_status  VARCHAR(20) NOT NULL,
    CONSTRAINT pk_status_rules PRIMARY KEY (entity, old_status, new_status)
);
INSERT INTO status_rules VALUES
    ('shipment', 'BOOKED', 'DISPATCHED'),
    ('shipment', 'BOOKED', 'CANCELLED'),
    ('shipment', 'DISPATCHED', 'IN_TRANSIT'),
    ('shipment', 'DISPATCHED', 'BREACHED'),
    ('shipment', 'DISPATCHED', 'DELIVERED'),
    ('shipment', 'IN_TRANSIT', 'BREACHED'),
    ('shipment', 'IN_TRANSIT', 'DELIVERED'),
    ('shipment', 'BREACHED', 'DELIVERED'),
    ('dock booking', 'CONFIRMED', 'CHECKED_IN'),
    ('dock booking', 'CONFIRMED', 'CANCELLED'),
    ('dock booking', 'CHECKED_IN', 'COMPLETED'),
    ('alert', 'OPEN', 'ACKNOWLEDGED'),
    ('alert', 'OPEN', 'QUARANTINED'),
    ('alert', 'OPEN', 'RESOLVED'),
    ('alert', 'ACKNOWLEDGED', 'QUARANTINED'),
    ('alert', 'ACKNOWLEDGED', 'RESOLVED'),
    ('alert', 'QUARANTINED', 'RESOLVED'),
    ('truck', 'AVAILABLE', 'IN_TRANSIT'),
    ('truck', 'AVAILABLE', 'MAINTENANCE'),
    ('truck', 'IN_TRANSIT', 'AVAILABLE'),
    ('truck', 'IN_TRANSIT', 'MAINTENANCE'),
    ('truck', 'MAINTENANCE', 'AVAILABLE'),
    ('truck', 'AVAILABLE', 'QUARANTINED'),
    ('truck', 'IN_TRANSIT', 'QUARANTINED'),
    ('truck', 'QUARANTINED', 'AVAILABLE'),
    ('truck', 'QUARANTINED', 'MAINTENANCE');

-- ------------------------------------------------------------ 2. Audit trail
-- Dock bookings keep their own trail in dock_audit_log.
CREATE TABLE status_audit_log (
    audit_id        BIGINT         GENERATED ALWAYS AS IDENTITY,
    entity          VARCHAR(20)    NOT NULL,
    entity_id       BIGINT         NOT NULL,
    shipment_id     BIGINT         NULL,
    old_status      VARCHAR(20)    NULL,
    new_status      VARCHAR(20)    NOT NULL,
    note            TEXT           NULL,
    changed_by      VARCHAR(128)   NOT NULL,
    changed_at_utc  TIMESTAMPTZ(3) NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_status_audit_log PRIMARY KEY (audit_id)
);
CREATE INDEX ix_status_audit_entity ON status_audit_log (entity, entity_id);
CREATE INDEX ix_status_audit_shipment ON status_audit_log (shipment_id);

-- The signed-in user, which the API sets for each transaction
CREATE FUNCTION fn_actor() RETURNS TEXT LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('crlp.user', true), ''), session_user::text);
$$;
ALTER TABLE dock_audit_log ALTER COLUMN changed_by SET DEFAULT fn_actor();

-- One trigger function for every table with a status.
-- Arguments: entity name, status column, key column
CREATE FUNCTION trg_fn_status_change() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    v_new  JSONB := to_jsonb(NEW);
    v_from TEXT := CASE WHEN TG_OP = 'UPDATE' THEN to_jsonb(OLD) ->> TG_ARGV[1] END;
    v_to   TEXT := v_new ->> TG_ARGV[1];
BEGIN
    IF v_from = v_to THEN
        RETURN NULL;
    END IF;
    IF v_from IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM status_rules WHERE entity = TG_ARGV[0] AND old_status = v_from AND new_status = v_to
    ) THEN
        RAISE EXCEPTION 'The status of a % cannot change from % to %.', TG_ARGV[0], v_from, v_to USING ERRCODE = 'CR021';
    END IF;
    IF TG_ARGV[0] <> 'dock booking' THEN
        INSERT INTO status_audit_log (entity, entity_id, shipment_id, old_status, new_status, note, changed_by)
        VALUES (TG_ARGV[0], (v_new ->> TG_ARGV[2])::bigint, (v_new ->> 'shipment_id')::bigint, v_from, v_to,
                nullif(current_setting('crlp.note', true), ''), fn_actor());
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_shipment_status AFTER INSERT OR UPDATE OF shipment_status ON shipments
    FOR EACH ROW EXECUTE FUNCTION trg_fn_status_change('shipment', 'shipment_status', 'shipment_id');
CREATE TRIGGER trg_booking_status AFTER UPDATE OF reservation_status ON dock_reservations
    FOR EACH ROW EXECUTE FUNCTION trg_fn_status_change('dock booking', 'reservation_status', 'reservation_id');
CREATE TRIGGER trg_alert_status AFTER INSERT OR UPDATE OF resolution_status ON compliance_breach_alerts
    FOR EACH ROW EXECUTE FUNCTION trg_fn_status_change('alert', 'resolution_status', 'alert_id');
CREATE TRIGGER trg_truck_status AFTER UPDATE OF health_status ON reefer_units
    FOR EACH ROW EXECUTE FUNCTION trg_fn_status_change('truck', 'health_status', 'reefer_id');

-- ----------------------------------------------------------------- 3. Outbox
-- Every change that a hub must know is written here by the same transaction.
-- The sync worker delivers it later, so a hub that is offline misses nothing.
CREATE TABLE outbox_events (
    event_id      BIGINT         GENERATED ALWAYS AS IDENTITY,
    hub_id        INTEGER        NOT NULL,
    entity        VARCHAR(20)    NOT NULL,
    entity_id     BIGINT         NOT NULL,
    payload       JSONB          NOT NULL,
    created_at    TIMESTAMPTZ(3) NOT NULL DEFAULT clock_timestamp(),
    delivered_at  TIMESTAMPTZ(3) NULL,
    CONSTRAINT pk_outbox_events PRIMARY KEY (event_id),
    CONSTRAINT fk_outbox_hub FOREIGN KEY (hub_id) REFERENCES hubs (hub_id),
    CONSTRAINT ck_outbox_entity CHECK (entity IN ('shipment', 'dock_reservation', 'manifest'))
);
CREATE INDEX ix_outbox_waiting ON outbox_events (hub_id, event_id) WHERE delivered_at IS NULL;

CREATE FUNCTION trg_fn_outbox() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    v_hub INTEGER;
    v_id  BIGINT;
BEGIN
    CASE TG_ARGV[0]
        WHEN 'shipment' THEN
            v_hub := NEW.origin_hub_id;
            v_id := NEW.shipment_id;
        WHEN 'dock_reservation' THEN
            v_hub := NEW.hub_id;
            v_id := NEW.reservation_id;
        WHEN 'manifest' THEN
            SELECT origin_hub_id INTO v_hub FROM shipments WHERE shipment_id = NEW.shipment_id;
            v_id := NEW.manifest_id;
    END CASE;
    INSERT INTO outbox_events (hub_id, entity, entity_id, payload) VALUES (v_hub, TG_ARGV[0], v_id, to_jsonb(NEW));
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_outbox_shipment_new AFTER INSERT ON shipments
    FOR EACH ROW EXECUTE FUNCTION trg_fn_outbox('shipment');
CREATE TRIGGER trg_outbox_shipment AFTER UPDATE ON shipments
    FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION trg_fn_outbox('shipment');
CREATE TRIGGER trg_outbox_booking AFTER INSERT OR UPDATE ON dock_reservations
    FOR EACH ROW EXECUTE FUNCTION trg_fn_outbox('dock_reservation');
CREATE TRIGGER trg_outbox_manifest AFTER INSERT ON cargo_manifests
    FOR EACH ROW EXECUTE FUNCTION trg_fn_outbox('manifest');

-- ------------------------------------------------------ 4. Duplicate readings
-- One reading is identified by truck, time and packet number. The second copy
-- is refused here, whatever its sender claims. Seed rows that were already
-- flagged as duplicates are kept as history.
CREATE UNIQUE INDEX uq_telemetry_reading ON coldchain_telemetry_logs (reefer_id, recorded_at_utc, packet_seq_no)
    WHERE NOT is_duplicate_flag;

-- ------------------------------------------------------------- 5. Procedures
-- Lock order everywhere: shipment, truck, dock booking.
CREATE PROCEDURE sp_create_shipment(
    p_customer_id INTEGER, p_origin_hub_id INTEGER, p_dest_hub_id INTEGER, p_cargo_category VARCHAR,
    p_min_temp NUMERIC, p_max_temp NUMERIC, p_weight_kg NUMERIC, p_value_pkr NUMERIC, p_fee_pkr NUMERIC,
    p_deadline TIMESTAMPTZ, INOUT p_shipment_id BIGINT DEFAULT NULL, INOUT p_tracking_number VARCHAR DEFAULT NULL
)
LANGUAGE plpgsql AS $$
DECLARE
    v_constraint TEXT;
BEGIN
    IF p_deadline <= now() THEN
        RAISE EXCEPTION 'The delivery deadline must be in the future.' USING ERRCODE = 'CR020';
    END IF;
    p_shipment_id := nextval(pg_get_serial_sequence('shipments', 'shipment_id'));
    p_tracking_number := 'CRLP-9-' || lpad(p_shipment_id::text, 7, '0');
    INSERT INTO shipments (
        shipment_id, tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c,
        cargo_weight_kg, declared_value_pkr, freight_fee_pkr, sla_deadline_utc
    ) VALUES (
        p_shipment_id, p_tracking_number, p_customer_id, p_origin_hub_id, p_dest_hub_id, p_cargo_category, p_min_temp, p_max_temp,
        p_weight_kg, p_value_pkr, p_fee_pkr, p_deadline
    );
EXCEPTION
    WHEN check_violation OR foreign_key_violation OR not_null_violation THEN
        GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
        RAISE EXCEPTION '%', CASE v_constraint
            WHEN 'fk_shipments_customer' THEN 'This customer does not exist.'
            WHEN 'fk_shipments_origin_hub' THEN 'The origin hub does not exist.'
            WHEN 'fk_shipments_dest_hub' THEN 'The destination hub does not exist.'
            WHEN 'ck_shipments_diff_hubs' THEN 'Origin and destination must be different hubs.'
            WHEN 'ck_shipments_temp_range' THEN 'The lowest temperature must be below the highest.'
            WHEN 'ck_shipments_category' THEN 'This cargo type is not supported.'
            WHEN 'ck_shipments_weight' THEN 'The weight must be above zero.'
            WHEN 'ck_shipments_value' THEN 'The declared value cannot be negative.'
            WHEN 'ck_shipments_fee' THEN 'The freight fee must be above zero.'
            ELSE 'A required shipment detail is missing.'
        END USING ERRCODE = 'CR020';
END;
$$;

CREATE PROCEDURE sp_check_in_dock(p_reservation_id BIGINT)
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE dock_reservations SET reservation_status = 'CHECKED_IN'
    WHERE reservation_id = p_reservation_id AND reservation_status = 'CONFIRMED' AND slot_end_utc > now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Booking % does not exist, is not confirmed, or its slot is over.', p_reservation_id USING ERRCODE = 'CR022';
    END IF;
END;
$$;

CREATE PROCEDURE sp_cancel_dock_slot(p_reservation_id BIGINT)
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE dock_reservations SET reservation_status = 'CANCELLED'
    WHERE reservation_id = p_reservation_id AND reservation_status = 'CONFIRMED';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Booking % does not exist or is no longer waiting.', p_reservation_id USING ERRCODE = 'CR022';
    END IF;
END;
$$;

-- Frees the docks of a finished shipment: used ones are completed, unused ones cancelled
CREATE PROCEDURE sp_close_bookings(p_shipment_id BIGINT)
LANGUAGE sql AS $$
    UPDATE dock_reservations
    SET reservation_status = CASE reservation_status WHEN 'CHECKED_IN' THEN 'COMPLETED' ELSE 'CANCELLED' END
    WHERE shipment_id = p_shipment_id AND reservation_status IN ('CONFIRMED', 'CHECKED_IN');
$$;

CREATE PROCEDURE sp_deliver_shipment(p_shipment_id BIGINT)
LANGUAGE plpgsql AS $$
DECLARE
    v_ship shipments%ROWTYPE;
BEGIN
    SELECT * INTO v_ship FROM shipments WHERE shipment_id = p_shipment_id FOR NO KEY UPDATE;
    IF NOT FOUND OR v_ship.shipment_status NOT IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED') THEN
        RAISE EXCEPTION 'Shipment % does not exist or is not on the road.', p_shipment_id USING ERRCODE = 'CR021';
    END IF;
    UPDATE shipments SET shipment_status = 'DELIVERED', delivered_at = now() WHERE shipment_id = p_shipment_id;

    -- The truck is free again, unless it has already left with a later shipment
    UPDATE reefer_units SET health_status = 'AVAILABLE'
    WHERE reefer_id = v_ship.reefer_id
      AND health_status = 'IN_TRANSIT'
      AND NOT EXISTS (
          SELECT 1 FROM shipments later
          WHERE later.reefer_id = v_ship.reefer_id
            AND later.shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED')
            AND later.dispatched_at > v_ship.dispatched_at
      );
    CALL sp_close_bookings(p_shipment_id);
END;
$$;

CREATE PROCEDURE sp_cancel_shipment(p_shipment_id BIGINT, p_reason TEXT)
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM shipments WHERE shipment_id = p_shipment_id AND shipment_status = 'BOOKED' FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Shipment % does not exist or has already left.', p_shipment_id USING ERRCODE = 'CR021';
    END IF;
    PERFORM set_config('crlp.note', coalesce(p_reason, ''), true);
    UPDATE shipments SET shipment_status = 'CANCELLED' WHERE shipment_id = p_shipment_id;
    PERFORM set_config('crlp.note', '', true);
    CALL sp_close_bookings(p_shipment_id);
END;
$$;

-- p_new_status: ACKNOWLEDGED, QUARANTINED (cargo set aside) or RESOLVED
CREATE PROCEDURE sp_handle_alert(p_alert_id BIGINT, p_new_status VARCHAR, p_note TEXT DEFAULT NULL)
LANGUAGE plpgsql AS $$
BEGIN
    IF p_new_status <> 'ACKNOWLEDGED' AND coalesce(trim(p_note), '') = '' THEN
        RAISE EXCEPTION 'Say what was done before closing an alert.' USING ERRCODE = 'CR023';
    END IF;
    PERFORM set_config('crlp.note', coalesce(p_note, ''), true);
    BEGIN
        UPDATE compliance_breach_alerts SET resolution_status = p_new_status
        WHERE alert_id = p_alert_id AND resolution_status <> p_new_status;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Alert % does not exist or is already %.', p_alert_id, lower(p_new_status) USING ERRCODE = 'CR023';
        END IF;
    EXCEPTION
        WHEN check_violation THEN
            RAISE EXCEPTION '% is not an alert status.', p_new_status USING ERRCODE = 'CR023';
    END;
    PERFORM set_config('crlp.note', '', true);
END;
$$;

-- The materialized view for reports. Readers are not blocked while it is rebuilt.
CREATE PROCEDURE sp_refresh_reports()
LANGUAGE plpgsql AS $$
BEGIN
    REFRESH MATERIALIZED VIEW CONCURRENTLY mv_hub_monthly_telemetry;
END;
$$;

-- ----------------------------------------------------- 6. Users of the system
-- Passwords are stored as salted scrypt hashes, made by the API.
CREATE TABLE app_users (
    user_id        INTEGER        GENERATED ALWAYS AS IDENTITY,
    username       VARCHAR(40)    NOT NULL,
    password_hash  VARCHAR(200)   NOT NULL,
    role           VARCHAR(20)    NOT NULL,
    active         BOOLEAN        NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ(3) NOT NULL DEFAULT now(),
    CONSTRAINT pk_app_users PRIMARY KEY (user_id),
    CONSTRAINT uq_app_users_username UNIQUE (username),
    CONSTRAINT ck_app_users_role CHECK (role IN ('DISPATCHER', 'COMPLIANCE', 'MANAGER', 'ADMIN'))
);

-- ------------------------------------------------------ 7. Database privileges
-- The services never connect as the owner. The API changes shipments, trucks,
-- bookings and alerts only through procedures, so no rule can be skipped.
-- Set-up gives both roles a login and a password.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crlp_api') THEN CREATE ROLE crlp_api NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crlp_worker') THEN CREATE ROLE crlp_worker NOLOGIN; END IF;
END $$;
-- The services run many short queries, which compiling only slows down
ALTER ROLE crlp_api SET jit = off;
ALTER ROLE crlp_worker SET jit = off;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO crlp_api, crlp_worker;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO crlp_api, crlp_worker;
REVOKE SELECT ON app_users FROM crlp_worker;
GRANT INSERT ON coldchain_telemetry_logs TO crlp_worker;
GRANT UPDATE (delivered_at) ON outbox_events TO crlp_worker;

-- Procedures and trigger functions run with the owner's rights; callers need EXECUTE
DO $$
DECLARE
    v_routine RECORD;
BEGIN
    FOR v_routine IN
        SELECT p.oid::regprocedure AS name, p.prokind, p.proname
        FROM pg_proc p
        WHERE p.pronamespace = 'public'::regnamespace AND (p.proname LIKE 'sp\_%' OR p.proname LIKE 'trg\_fn\_%')
    LOOP
        EXECUTE format('ALTER ROUTINE %s SECURITY DEFINER SET search_path = public, pg_temp', v_routine.name);
        EXECUTE format('REVOKE EXECUTE ON ROUTINE %s FROM PUBLIC', v_routine.name);
        IF v_routine.prokind = 'p' AND v_routine.proname <> 'sp_close_bookings' THEN
            EXECUTE format('GRANT EXECUTE ON PROCEDURE %s TO crlp_api', v_routine.name);
        END IF;
    END LOOP;
END $$;
GRANT EXECUTE ON PROCEDURE sp_refresh_reports() TO crlp_worker;
