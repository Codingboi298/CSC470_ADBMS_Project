-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 2.3: success and failure tests for the views, functions, procedures and
-- triggers. Everything runs in one transaction that is rolled back at the end.
-- Run: docker compose exec -T core_db psql -U postgres crlp_core < 02_Relational_SQL/05_programming_tests.sql
-- ============================================================================
\set ON_ERROR_STOP on
\set QUIET on
\pset footer off
SET client_min_messages = warning;
BEGIN;

CREATE TEMP TABLE results (n INT GENERATED ALWAYS AS IDENTITY, test TEXT, expected TEXT, actual TEXT, passed BOOLEAN);

-- Runs a statement and records the SQLSTATE and message it ends with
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

-- Fixtures: ids from 900001 so they cannot meet the seed rows
INSERT INTO loading_docks (dock_id, hub_id, dock_code, temp_zone_min_c, temp_zone_max_c, max_capacity_kg, dock_status) VALUES
    (900001, 1, 'TEST-COLD', -25, 8, 25000, 'OPERATIONAL'),
    (900002, 1, 'TEST-MILD', 2, 15, 30000, 'OPERATIONAL'),
    (900003, 1, 'TEST-OFF', -25, 8, 25000, 'OFFLINE'),
    (900004, 1, 'TEST-SMALL', -25, 8, 500, 'OPERATIONAL');
INSERT INTO reefer_units (reefer_id, unit_code, unit_type, home_hub_id, min_temp_capability_c, max_temp_capability_c, payload_capacity_kg, health_status, last_calibration_date) VALUES
    (900001, 'TEST-OK', 'REEFER_TRUCK', 1, -25, 12, 15000, 'AVAILABLE', '2026-11-01'),
    (900002, 'TEST-WARM', 'REEFER_TRUCK', 1, 0, 12, 15000, 'AVAILABLE', '2026-11-01'),
    (900003, 'TEST-TINY', 'REEFER_TRUCK', 1, -25, 12, 900, 'AVAILABLE', '2026-11-01'),
    (900004, 'TEST-MAINT', 'REEFER_TRUCK', 1, -25, 12, 15000, 'MAINTENANCE', '2026-11-01');
INSERT INTO shipments (shipment_id, tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c, cargo_weight_kg, declared_value_pkr, freight_fee_pkr, sla_deadline_utc, shipment_status) VALUES
    (900001, 'TEST-1', 1, 1, 2, 'VACCINE', -22, -15, 9000, 4500000, 320000, now() + interval '2 days', 'BOOKED'),
    (900002, 'TEST-2', 1, 1, 2, 'DAIRY_MEAT', 0, 4, 9000, 900000, 210000, now() + interval '2 days', 'BOOKED'),
    (900003, 'TEST-3', 1, 1, 2, 'PHARMA', 2, 8, 9000, 900000, 210000, now() + interval '2 days', 'CANCELLED');

\o /dev/null
-- sp_reserve_dock_slot
SELECT pg_temp.expect('Reserve: valid booking', 'OK', $$CALL sp_reserve_dock_slot(900001, 900001, '2099-01-01 08:00+00', '2099-01-01 10:00+00')$$);
SELECT pg_temp.expect('Reserve: back-to-back slot', 'OK', $$CALL sp_reserve_dock_slot(900001, 900002, '2099-01-01 10:00+00', '2099-01-01 12:00+00')$$);
SELECT pg_temp.expect('Reserve: overlapping slot refused', 'CR004', $$CALL sp_reserve_dock_slot(900001, 900002, '2099-01-01 09:00+00', '2099-01-01 11:00+00')$$);
SELECT pg_temp.expect('Reserve: wrong temperature zone refused', 'CR003', $$CALL sp_reserve_dock_slot(900002, 900001, '2099-01-01 08:00+00', '2099-01-01 10:00+00')$$);
SELECT pg_temp.expect('Reserve: overweight cargo refused', 'CR003', $$CALL sp_reserve_dock_slot(900004, 900001, '2099-01-01 08:00+00', '2099-01-01 10:00+00')$$);
SELECT pg_temp.expect('Reserve: offline dock refused', 'CR002', $$CALL sp_reserve_dock_slot(900003, 900001, '2099-01-01 08:00+00', '2099-01-01 10:00+00')$$);
SELECT pg_temp.expect('Reserve: cancelled shipment refused', 'CR003', $$CALL sp_reserve_dock_slot(900001, 900003, '2099-01-02 08:00+00', '2099-01-02 10:00+00')$$);
SELECT pg_temp.expect('Reserve: slot ending before start refused', 'CR001', $$CALL sp_reserve_dock_slot(900001, 900001, '2099-01-01 12:00+00', '2099-01-01 10:00+00')$$);
SELECT pg_temp.expect('Reserve: slot in the past refused', 'CR001', $$CALL sp_reserve_dock_slot(900001, 900001, '2024-01-01 08:00+00', '2024-01-01 10:00+00')$$);

-- sp_dispatch_shipment_and_manifest
SELECT pg_temp.expect('Dispatch: truck in maintenance refused', 'CR012', $$CALL sp_dispatch_shipment_and_manifest(900001, 900004, 'PK-T-1', 10)$$);
SELECT pg_temp.expect('Dispatch: truck too warm refused', 'CR013', $$CALL sp_dispatch_shipment_and_manifest(900001, 900002, 'PK-T-1', 10)$$);
SELECT pg_temp.expect('Dispatch: truck too small refused', 'CR014', $$CALL sp_dispatch_shipment_and_manifest(900001, 900003, 'PK-T-1', 10)$$);
SELECT pg_temp.expect('Dispatch: zero packages rolls everything back', '23514', $$CALL sp_dispatch_shipment_and_manifest(900001, 900001, 'PK-T-1', 0)$$);
SELECT pg_temp.same('Dispatch: failed attempt left no change', 'BOOKED AVAILABLE', (SELECT s.shipment_status || ' ' || r.health_status FROM shipments s, reefer_units r WHERE s.shipment_id = 900001 AND r.reefer_id = 900001));
SELECT pg_temp.expect('Dispatch: valid dispatch', 'OK', $$CALL sp_dispatch_shipment_and_manifest(900001, 900001, 'PK-T-1', 120)$$);
SELECT pg_temp.same('Dispatch: shipment, truck and bill updated', 'DISPATCHED IN_TRANSIT 320000.00', (SELECT s.shipment_status || ' ' || r.health_status || ' ' || m.billing_amount_pkr FROM shipments s JOIN reefer_units r USING (reefer_id) JOIN cargo_manifests m USING (shipment_id) WHERE s.shipment_id = 900001));
SELECT pg_temp.expect('Dispatch: second dispatch refused', 'CR011', $$CALL sp_dispatch_shipment_and_manifest(900001, 900001, 'PK-T-1', 120)$$);

-- trg_telemetry_breach_audit (one batch: in range, out of range, and a flagged duplicate)
SELECT pg_temp.same('Risk score before breach', '60', fn_calculate_coldchain_riskscore(900001)::text);
INSERT INTO coldchain_telemetry_logs (reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct, latitude, longitude, door_open, packet_seq_no, is_duplicate_flag) VALUES
    (900001, 900001, 1, '2099-01-01 13:00+00', '2099-01-01 13:00:05+00', -18.5, 42, 24.86, 67.0, FALSE, 1, FALSE),
    (900001, 900001, 1, '2099-01-01 13:05+00', '2099-01-01 13:05:05+00', -9.0, 55, 24.86, 67.0, TRUE, 2, FALSE),
    (900001, 900001, 1, '2099-01-01 13:05+00', '2099-01-01 13:05:09+00', -9.0, 55, 24.86, 67.0, TRUE, 2, TRUE);
SELECT pg_temp.same('Breach trigger: one critical alert', '1 CRITICAL', (SELECT count(*) || ' ' || min(severity) FROM compliance_breach_alerts WHERE shipment_id = 900001));
SELECT pg_temp.same('Breach trigger: shipment marked', 'BREACHED 1', (SELECT shipment_status || ' ' || breach_count FROM shipments WHERE shipment_id = 900001));
SELECT pg_temp.same('Risk score after breach', '80', fn_calculate_coldchain_riskscore(900001)::text);

-- trg_dock_reservation_guard_and_audit
UPDATE dock_reservations SET reservation_status = 'CHECKED_IN' WHERE shipment_id = 900001;
UPDATE dock_reservations SET reservation_status = 'CANCELLED' WHERE shipment_id = 900002;
SELECT pg_temp.same('Dock trigger: every change audited', 'INSERT:CONFIRMED STATUS_CHANGE:CHECKED_IN | INSERT:CONFIRMED CANCELLED:CANCELLED', (SELECT string_agg(a, ' | ' ORDER BY shipment_id) FROM (SELECT shipment_id, string_agg(action_type || ':' || new_status, ' ' ORDER BY audit_id) AS a FROM dock_audit_log WHERE shipment_id IN (900001, 900002) GROUP BY shipment_id) t));
SELECT pg_temp.expect('Dock trigger: direct insert on offline dock refused', 'CR002', $$INSERT INTO dock_reservations (dock_id, hub_id, shipment_id, slot_start_utc, slot_end_utc) VALUES (900003, 1, 900002, '2099-01-01 08:00+00', '2099-01-01 10:00+00')$$);
SELECT pg_temp.expect('Constraint: direct overlapping insert refused', '23P01', $$INSERT INTO dock_reservations (dock_id, hub_id, shipment_id, slot_start_utc, slot_end_utc) VALUES (900001, 1, 900002, '2099-01-01 09:00+00', '2099-01-01 09:30+00')$$);

-- Views and the dock search
SELECT pg_temp.same('View: dock availability', '1', (SELECT active_reservations::text FROM vw_hub_dock_availability WHERE dock_id = 900001));
SELECT pg_temp.same('View: at-risk list contains the breach', 'BREACHED', (SELECT shipment_status FROM vw_highvalue_atrisk_shipments WHERE shipment_id = 900001));
SELECT pg_temp.same('View: compliance totals match the table', (SELECT count(*)::text FROM shipments), (SELECT sum(total_shipments)::text FROM vw_coldchain_compliance_summary));
SELECT pg_temp.same('Function: booked dock is not offered', 'false', (SELECT (900001 IN (SELECT dock_id FROM fn_get_compatible_docks(1, -22, -15, '2099-01-01 09:00+00', '2099-01-01 11:00+00')))::text));
SELECT pg_temp.same('Function: free dock is offered', 'true', (SELECT (900001 IN (SELECT dock_id FROM fn_get_compatible_docks(1, -22, -15, '2099-01-01 10:00+00', '2099-01-01 12:00+00')))::text));

\o
SELECT n, CASE WHEN passed THEN 'PASS' ELSE 'FAIL' END AS result, test, expected, left(actual, 90) AS actual FROM results ORDER BY n;
SELECT count(*) FILTER (WHERE passed) || ' of ' || count(*) || ' tests passed' AS summary FROM results;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM results WHERE NOT passed) THEN RAISE EXCEPTION 'Some tests failed.'; END IF;
END $$;
ROLLBACK;
