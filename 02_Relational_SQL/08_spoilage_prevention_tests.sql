-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Success and failure tests for 07_spoilage_prevention.sql. Everything runs in
-- one transaction that is rolled back at the end.
-- Run: docker compose exec -T core_db psql -U postgres crlp_core < 02_Relational_SQL/08_spoilage_prevention_tests.sql
-- ============================================================================
\set ON_ERROR_STOP on
\set QUIET on
\pset footer off
SET client_min_messages = warning;
BEGIN;

CREATE TEMP TABLE results (n INT GENERATED ALWAYS AS IDENTITY, test TEXT, expected TEXT, actual TEXT, passed BOOLEAN);

CREATE FUNCTION pg_temp.expect(p_test TEXT, p_state TEXT, p_sql TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE v_state TEXT := 'OK'; v_message TEXT := '';
BEGIN
    BEGIN
        EXECUTE p_sql;
    EXCEPTION WHEN OTHERS THEN
        v_state := SQLSTATE; v_message := ' ' || SQLERRM;
    END;
    INSERT INTO results (test, expected, actual, passed) VALUES (p_test, p_state, v_state || v_message, v_state = p_state);
END $$;

CREATE FUNCTION pg_temp.same(p_test TEXT, p_expected TEXT, p_actual TEXT) RETURNS VOID LANGUAGE sql AS $$
    INSERT INTO results (test, expected, actual, passed)
    VALUES (p_test, p_expected, p_actual, p_expected IS NOT DISTINCT FROM p_actual);
$$;

INSERT INTO reefer_units (reefer_id, unit_code, unit_type, home_hub_id, min_temp_capability_c, max_temp_capability_c, payload_capacity_kg, health_status, last_calibration_date) VALUES
    (900001, 'TEST-1', 'REEFER_TRUCK', 1, -25, 12, 15000, 'AVAILABLE', '2026-11-01'),
    (900002, 'TEST-2', 'REEFER_TRUCK', 1, -25, 12, 15000, 'AVAILABLE', '2026-11-01'),
    (900003, 'TEST-WARM', 'REEFER_TRUCK', 1, 5, 12, 15000, 'AVAILABLE', '2026-11-01'),
    (900004, 'TEST-TINY', 'REEFER_TRUCK', 1, -25, 12, 900, 'AVAILABLE', '2026-11-01');

\o /dev/null
CALL sp_create_shipment(1, 1, 2, 'PHARMA', 2, 8, 5000, 2000000, 180000, now() + interval '2 days') \gset a_
CALL sp_create_shipment(1, 1, 2, 'PHARMA', 2, 8, 5000, 3000000, 180000, now() + interval '2 days') \gset b_
SELECT set_config('t.a', :'a_p_shipment_id', true), set_config('t.b', :'b_p_shipment_id', true);

SELECT pg_temp.expect('Rescue: refused before dispatch', 'CR031', $$CALL sp_rescue_with_truck(current_setting('t.a')::bigint, 900002)$$);
SELECT pg_temp.same('Options: none before dispatch', '0', (SELECT count(*)::text FROM fn_rescue_options(:a_p_shipment_id, 25.0, 67.2)));
CALL sp_dispatch_shipment_and_manifest(:a_p_shipment_id, 900001, 'PK-T', 10);

-- Warnings
CALL sp_raise_warning(:a_p_shipment_id, 900001, now(), 6, 8, 0.1, 20);
CALL sp_raise_warning(:a_p_shipment_id, 900001, now() + interval '1 minute', 6.1, 8, 0.1, 19);
SELECT pg_temp.same('Warning: one, however often it is raised', '1 OPEN', (SELECT count(*) || ' ' || min(warning_status) FROM early_warnings WHERE shipment_id = :a_p_shipment_id));
SELECT pg_temp.same('Value: counted as under early warning', '1 2000000.00', (SELECT shipments || ' ' || value_pkr FROM vw_value_at_risk WHERE state = 'Under early warning'));

-- Options: every one of them must be bookable
SELECT pg_temp.same('Options: docks and trucks from all three hubs', '12', (SELECT count(*)::text FROM fn_rescue_options(:a_p_shipment_id, 25.0, 67.2)));
SELECT pg_temp.same('Options: quickest first', 'true', (SELECT bool_and(minutes_away >= before)::text FROM (SELECT minutes_away, lag(minutes_away, 1, 0) OVER () AS before FROM fn_rescue_options(:a_p_shipment_id, 25.0, 67.2)) o));
SELECT pg_temp.same('Distance: Karachi to Lahore is about 1,020 km', 'true', (SELECT (fn_distance_km(24.8607, 67.0011, 31.5204, 74.3587) BETWEEN 1000 AND 1040)::text));
SELECT pg_temp.expect('Options: each offered dock and truck can be booked', 'OK', $$DO $x$
DECLARE o RECORD; v_tried INT := 0; v_id BIGINT;
BEGIN
    FOR o IN SELECT * FROM fn_rescue_options(current_setting('t.a')::bigint, 25.0, 67.2, 10) LOOP
        BEGIN
            IF o.action_type = 'DOCK' THEN
                CALL sp_rescue_with_dock(current_setting('t.a')::bigint, o.dock_id, o.slot_start, o.slot_end, NULL, v_id);
            ELSE
                CALL sp_rescue_with_truck(current_setting('t.a')::bigint, o.reefer_id);
            END IF;
            v_tried := v_tried + 1;
            RAISE EXCEPTION 'undo' USING ERRCODE = 'TT000';
        EXCEPTION WHEN SQLSTATE 'TT000' THEN NULL;
        END;
    END LOOP;
    ASSERT v_tried = 60, 'tried ' || v_tried;
END $x$ $$);

-- Changing trucks: the same checks as a dispatch
SELECT pg_temp.expect('Truck: too warm refused', 'CR013', $$CALL sp_rescue_with_truck(current_setting('t.a')::bigint, 900003)$$);
SELECT pg_temp.expect('Truck: too small refused', 'CR014', $$CALL sp_rescue_with_truck(current_setting('t.a')::bigint, 900004)$$);
SELECT pg_temp.expect('Truck: same truck refused', 'CR012', $$CALL sp_rescue_with_truck(current_setting('t.a')::bigint, 900001)$$);
SELECT pg_temp.expect('Truck: load moved', 'OK', $$CALL sp_rescue_with_truck(current_setting('t.a')::bigint, 900002, 'Met at the ring road')$$);
SELECT pg_temp.same('Truck: old one to maintenance, new one on the road, warning closed', 'MAINTENANCE IN_TRANSIT 900002 ACTED', (SELECT (SELECT health_status FROM reefer_units WHERE reefer_id = 900001) || ' ' || r.health_status || ' ' || s.reefer_id || ' ' || w.warning_status FROM shipments s JOIN reefer_units r USING (reefer_id) JOIN early_warnings w USING (shipment_id) WHERE s.shipment_id = :a_p_shipment_id));
CALL sp_deliver_shipment(:a_p_shipment_id);
SELECT pg_temp.same('Value: counted as saved after delivery', '1 2000000.00', (SELECT shipments || ' ' || value_pkr FROM vw_value_at_risk WHERE state = 'Saved by early action'));
SELECT pg_temp.expect('Rescue: refused after delivery', 'CR031', $$CALL sp_rescue_with_truck(current_setting('t.a')::bigint, 900002)$$);

-- A breach before anyone acted
CALL sp_dispatch_shipment_and_manifest(:b_p_shipment_id, 900002, 'PK-T', 10);
CALL sp_raise_warning(:b_p_shipment_id, 900002, now(), 6, 8, 0.1, 20);
INSERT INTO coldchain_telemetry_logs (reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct, latitude, longitude, packet_seq_no) VALUES (900002, :b_p_shipment_id, 1, now(), now(), 9, 50, 24.86, 67.0, 1);
SELECT pg_temp.same('Breach: open warning becomes TOO_LATE', 'TOO_LATE', (SELECT warning_status FROM early_warnings WHERE shipment_id = :b_p_shipment_id));
CALL sp_raise_warning(:b_p_shipment_id, 900002, now() + interval '3 hours', 6, 8, 0.1, 20);
SELECT pg_temp.same('Warning: none while a breach is open', '1', (SELECT count(*)::text FROM early_warnings WHERE shipment_id = :b_p_shipment_id));
SELECT set_config('t.w', (SELECT warning_id::text FROM early_warnings WHERE shipment_id = :b_p_shipment_id), true);
SELECT pg_temp.expect('Warning: a finished one cannot be closed', 'CR032', $$CALL sp_close_warning(current_setting('t.w')::bigint, 'x')$$);
SELECT pg_temp.expect('Dock: rescue after a breach is still possible', 'OK', $$DO $x$ DECLARE o RECORD; v_id BIGINT; BEGIN SELECT * INTO o FROM fn_rescue_options(current_setting('t.b')::bigint, 25.0, 67.2) WHERE action_type = 'DOCK' LIMIT 1; CALL sp_rescue_with_dock(current_setting('t.b')::bigint, o.dock_id, o.slot_start, o.slot_end, 'Back to Karachi', v_id); END $x$ $$);
CALL sp_deliver_shipment(:b_p_shipment_id);
SELECT pg_temp.same('Value: a breached shipment is not counted as saved', '1', (SELECT shipments::text FROM vw_value_at_risk WHERE state = 'Saved by early action'));

\o
SELECT n, CASE WHEN passed THEN 'PASS' ELSE 'FAIL' END AS result, test, expected, left(actual, 90) AS actual FROM results ORDER BY n;
SELECT count(*) FILTER (WHERE passed) || ' of ' || count(*) || ' tests passed' AS summary FROM results;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM results WHERE NOT passed) THEN RAISE EXCEPTION 'Some tests failed.'; END IF;
END $$;
ROLLBACK;
