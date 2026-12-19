-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Success and failure tests for 04_business_logic.sql. Everything runs in one
-- transaction that is rolled back at the end.
-- Run: docker compose exec -T core_db psql -U postgres crlp_core < 02_Relational_SQL/06_business_logic_tests.sql
-- ============================================================================
\set ON_ERROR_STOP on
\set QUIET on
\pset footer off
SET client_min_messages = warning;
BEGIN;
SELECT set_config('crlp.user', 'test.user', true) \g /dev/null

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

INSERT INTO loading_docks (dock_id, hub_id, dock_code, temp_zone_min_c, temp_zone_max_c, max_capacity_kg, dock_status) VALUES
    (900001, 1, 'TEST-KHI', -25, 8, 25000, 'OPERATIONAL'), (900002, 2, 'TEST-LHR', -25, 8, 25000, 'OPERATIONAL');
INSERT INTO reefer_units (reefer_id, unit_code, unit_type, home_hub_id, min_temp_capability_c, max_temp_capability_c, payload_capacity_kg, health_status, last_calibration_date) VALUES
    (900001, 'TEST-OK', 'REEFER_TRUCK', 1, -25, 12, 15000, 'AVAILABLE', '2026-11-01');

\o /dev/null
-- Creating a shipment
CALL sp_create_shipment(1, 1, 2, 'VACCINE', -22, -15, 9000, 4500000, 320000, now() + interval '2 days') \gset a_
CALL sp_create_shipment(2, 1, 2, 'DAIRY_MEAT', 0, 4, 9000, 900000, 210000, now() + interval '2 days') \gset b_
SELECT set_config('t.a', :'a_p_shipment_id', true), set_config('t.b', :'b_p_shipment_id', true);
SELECT pg_temp.same('Create: booked with a tracking number', 'BOOKED CRLP-9-' || lpad(:'a_p_shipment_id', 7, '0'), (SELECT shipment_status || ' ' || tracking_number FROM shipments WHERE shipment_id = :a_p_shipment_id));
SELECT pg_temp.expect('Create: same origin and destination refused', 'CR020', $$CALL sp_create_shipment(1, 1, 1, 'PHARMA', 2, 8, 100, 1, 1, now() + interval '1 day')$$);
SELECT pg_temp.expect('Create: unknown customer refused', 'CR020', $$CALL sp_create_shipment(-1, 1, 2, 'PHARMA', 2, 8, 100, 1, 1, now() + interval '1 day')$$);
SELECT pg_temp.expect('Create: reversed temperatures refused', 'CR020', $$CALL sp_create_shipment(1, 1, 2, 'PHARMA', 8, 2, 100, 1, 1, now() + interval '1 day')$$);
SELECT pg_temp.expect('Create: deadline in the past refused', 'CR020', $$CALL sp_create_shipment(1, 1, 2, 'PHARMA', 2, 8, 100, 1, 1, now() - interval '1 day')$$);
SELECT pg_temp.expect('Create: missing weight refused', 'CR020', $$CALL sp_create_shipment(1, 1, 2, 'PHARMA', 2, 8, NULL, 1, 1, now() + interval '1 day')$$);

-- The road to delivery, with procedures only
CALL sp_reserve_dock_slot(900001, :a_p_shipment_id, now() + interval '1 hour', now() + interval '3 hours') \gset a1_
CALL sp_reserve_dock_slot(900002, :a_p_shipment_id, now() + interval '24 hours', now() + interval '26 hours') \gset a2_
SELECT set_config('t.a1', :'a1_p_reservation_id', true), set_config('t.a2', :'a2_p_reservation_id', true);
SELECT pg_temp.expect('Deliver: refused before dispatch', 'CR021', $$CALL sp_deliver_shipment(current_setting('t.a')::bigint)$$);
SELECT pg_temp.expect('Check in: origin dock', 'OK', $$CALL sp_check_in_dock(current_setting('t.a1')::bigint)$$);
SELECT pg_temp.expect('Check in: twice refused', 'CR022', $$CALL sp_check_in_dock(current_setting('t.a1')::bigint)$$);
SELECT pg_temp.expect('Dispatch', 'OK', $$CALL sp_dispatch_shipment_and_manifest(current_setting('t.a')::bigint, 900001, 'PK-T', 120)$$);
SELECT pg_temp.same('Dispatch: origin dock is free again', 'COMPLETED', (SELECT reservation_status FROM dock_reservations WHERE reservation_id = :a1_p_reservation_id));
SELECT pg_temp.expect('Cancel: refused after dispatch', 'CR021', $$CALL sp_cancel_shipment(current_setting('t.a')::bigint, 'too late')$$);

-- Readings: the first one puts the shipment in transit; the same one again changes nothing
PREPARE reading (timestamptz, numeric, int) AS
    INSERT INTO coldchain_telemetry_logs (reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct, latitude, longitude, packet_seq_no)
    VALUES (900001, current_setting('t.a')::bigint, 1, $1, now(), $2, 50, 24.86, 67.0, $3) ON CONFLICT DO NOTHING;
EXECUTE reading ('2099-01-01 10:00+00', -18, 1);
SELECT pg_temp.same('Reading: first one sets IN_TRANSIT', 'IN_TRANSIT', (SELECT shipment_status FROM shipments WHERE shipment_id = :a_p_shipment_id));
EXECUTE reading ('2099-01-01 10:05+00', -9, 2);
EXECUTE reading ('2099-01-01 10:05+00', -9, 2);
SELECT pg_temp.same('Reading: sent twice, one record and one alert', '2 readings, 1 alert, BREACHED 1', (SELECT (SELECT count(*) FROM coldchain_telemetry_logs t WHERE t.shipment_id = s.shipment_id) || ' readings, ' || (SELECT count(*) FROM compliance_breach_alerts a WHERE a.shipment_id = s.shipment_id) || ' alert, ' || shipment_status || ' ' || breach_count FROM shipments s WHERE shipment_id = :a_p_shipment_id));
EXECUTE reading ('2099-01-01 10:10+00', -8, 3);
SELECT pg_temp.same('Reading: no second alert while one is open', '1', (SELECT count(*)::text FROM compliance_breach_alerts WHERE shipment_id = :a_p_shipment_id));

-- Alerts
SELECT set_config('t.alert', (SELECT alert_id::text FROM compliance_breach_alerts WHERE shipment_id = :a_p_shipment_id), true);
SELECT pg_temp.expect('Alert: acknowledge', 'OK', $$CALL sp_handle_alert(current_setting('t.alert')::bigint, 'ACKNOWLEDGED')$$);
SELECT pg_temp.expect('Alert: acknowledge twice refused', 'CR023', $$CALL sp_handle_alert(current_setting('t.alert')::bigint, 'ACKNOWLEDGED')$$);
SELECT pg_temp.expect('Alert: closing without a note refused', 'CR023', $$CALL sp_handle_alert(current_setting('t.alert')::bigint, 'RESOLVED')$$);
SELECT pg_temp.expect('Alert: unknown status refused', 'CR023', $$CALL sp_handle_alert(current_setting('t.alert')::bigint, 'IGNORED', 'x')$$);
SELECT pg_temp.expect('Alert: resolve with a note', 'OK', $$CALL sp_handle_alert(current_setting('t.alert')::bigint, 'RESOLVED', 'Compressor reset')$$);
SELECT pg_temp.expect('Alert: cannot be reopened', 'CR021', $$CALL sp_handle_alert(current_setting('t.alert')::bigint, 'OPEN', 'x')$$);
EXECUTE reading ('2099-01-01 10:20+00', -8, 5);
SELECT pg_temp.same('Reading: new alert after the first is resolved', '2', (SELECT count(*)::text FROM compliance_breach_alerts WHERE shipment_id = :a_p_shipment_id));

SELECT pg_temp.expect('Deliver', 'OK', $$CALL sp_deliver_shipment(current_setting('t.a')::bigint)$$);
SELECT pg_temp.same('Deliver: truck released, unused dock slot freed', 'DELIVERED AVAILABLE CANCELLED', (SELECT s.shipment_status || ' ' || r.health_status || ' ' || d.reservation_status FROM shipments s JOIN reefer_units r USING (reefer_id) JOIN dock_reservations d USING (shipment_id) WHERE d.reservation_id = :a2_p_reservation_id));
SELECT pg_temp.expect('Deliver: twice refused', 'CR021', $$CALL sp_deliver_shipment(current_setting('t.a')::bigint)$$);
SELECT pg_temp.expect('Check in: cancelled booking refused', 'CR022', $$CALL sp_check_in_dock(current_setting('t.a2')::bigint)$$);

-- The road to cancellation
CALL sp_reserve_dock_slot(900001, :b_p_shipment_id, now() + interval '4 hours', now() + interval '5 hours');
SELECT pg_temp.expect('Cancel: booked shipment', 'OK', $$CALL sp_cancel_shipment(current_setting('t.b')::bigint, 'Customer withdrew')$$);
SELECT pg_temp.same('Cancel: dock slot freed', 'CANCELLED CANCELLED', (SELECT s.shipment_status || ' ' || d.reservation_status FROM shipments s JOIN dock_reservations d USING (shipment_id) WHERE shipment_id = :b_p_shipment_id));

-- Rules hold even for a direct UPDATE by the owner
SELECT pg_temp.expect('Rule: cancelled shipment cannot be delivered', 'CR021', $$UPDATE shipments SET shipment_status = 'DELIVERED' WHERE shipment_id = current_setting('t.b')::bigint$$);

-- Truck release with a later shipment on the same truck
CALL sp_create_shipment(2, 1, 2, 'DAIRY_MEAT', 0, 4, 900, 900000, 210000, now() + interval '2 days') \gset c_
CALL sp_create_shipment(2, 1, 2, 'DAIRY_MEAT', 0, 4, 900, 900000, 210000, now() + interval '2 days') \gset d_
UPDATE shipments SET reefer_id = 900001, shipment_status = 'DISPATCHED', dispatched_at = now() - interval '2 days' WHERE shipment_id = :c_p_shipment_id;
CALL sp_dispatch_shipment_and_manifest(:d_p_shipment_id, 900001, 'PK-T', 1);
CALL sp_deliver_shipment(:c_p_shipment_id);
SELECT pg_temp.same('Deliver: truck stays busy with a later shipment', 'IN_TRANSIT', (SELECT health_status FROM reefer_units WHERE reefer_id = 900001));

-- Audit and outbox
SELECT pg_temp.same('Audit: full trail with user and note', 'new>BOOKED>DISPATCHED>IN_TRANSIT>BREACHED>DELIVERED by test.user', (SELECT 'new>' || string_agg(new_status, '>' ORDER BY audit_id) || ' by ' || min(changed_by) FROM status_audit_log WHERE entity = 'shipment' AND entity_id = :a_p_shipment_id));
SELECT pg_temp.same('Audit: resolution note kept', 'Compressor reset', (SELECT note FROM status_audit_log WHERE entity = 'alert' AND entity_id = current_setting('t.alert')::bigint AND new_status = 'RESOLVED'));
SELECT pg_temp.same('Audit: cancellation reason kept', 'Customer withdrew', (SELECT note FROM status_audit_log WHERE entity = 'shipment' AND entity_id = :b_p_shipment_id AND new_status = 'CANCELLED'));
SELECT pg_temp.same('Outbox: last event holds the current row', 'true', (SELECT (payload = to_jsonb(s))::text FROM outbox_events e JOIN shipments s ON s.shipment_id = e.entity_id WHERE e.entity = 'shipment' AND s.shipment_id = :a_p_shipment_id ORDER BY event_id DESC LIMIT 1));
SELECT pg_temp.same('Outbox: bookings go to the hub of the dock', '1 2', (SELECT string_agg(DISTINCT hub_id::text, ' ') FROM outbox_events WHERE entity = 'dock_reservation' AND entity_id IN (:a1_p_reservation_id, :a2_p_reservation_id)));

-- Privileges of the API role
SET LOCAL ROLE crlp_api;
SELECT has_table_privilege('shipments', 'UPDATE') OR has_table_privilege('reefer_units', 'UPDATE') OR has_table_privilege('dock_reservations', 'INSERT') AS direct,
       has_function_privilege('sp_deliver_shipment(bigint)', 'EXECUTE') AS through \gset api_
RESET ROLE;
SELECT pg_temp.same('API role: no direct changes, procedures only', 'f t', :'api_direct' || ' ' || :'api_through');

\o
SELECT n, CASE WHEN passed THEN 'PASS' ELSE 'FAIL' END AS result, test, expected, left(actual, 90) AS actual FROM results ORDER BY n;
SELECT count(*) FILTER (WHERE passed) || ' of ' || count(*) || ' tests passed' AS summary FROM results;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM results WHERE NOT passed) THEN RAISE EXCEPTION 'Some tests failed.'; END IF;
END $$;
ROLLBACK;
