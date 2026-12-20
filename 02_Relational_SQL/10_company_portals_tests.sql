-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Success and failure tests for 09_company_portals.sql. Everything runs in one
-- transaction that is rolled back at the end.
-- Run: docker compose exec -T core_db psql -U postgres crlp_core < 02_Relational_SQL/10_company_portals_tests.sql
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

INSERT INTO customers (customer_id, company_name, customer_tier, primary_hub_id, tax_ntn, credit_limit_pkr, contact_email) VALUES
    (900001, 'Test One', 'PHARMA_CRITICAL', 1, 'TEST-1', 250000, 'one@test'), (900002, 'Test Two', 'RETAIL_CHAIN', 1, 'TEST-2', 9000000, 'two@test');
INSERT INTO reefer_units (reefer_id, unit_code, unit_type, home_hub_id, min_temp_capability_c, max_temp_capability_c, payload_capacity_kg, health_status, last_calibration_date) VALUES
    (900001, 'TEST-1', 'REEFER_TRUCK', 1, -25, 12, 15000, 'AVAILABLE', '2026-06-01'), (900002, 'TEST-2', 'REEFER_TRUCK', 1, -25, 12, 15000, 'AVAILABLE', '2026-06-01'),
    (900003, 'TEST-WARM', 'REEFER_TRUCK', 1, 5, 12, 15000, 'AVAILABLE', '2026-06-01');
INSERT INTO drivers (driver_id, full_name, phone, licence_no, home_hub_id, driver_status) VALUES
    (900001, 'Test Driver', '0', 'T-1', 1, 'ACTIVE'), (900002, 'Other Driver', '0', 'T-2', 1, 'ACTIVE'), (900003, 'Absent Driver', '0', 'T-3', 1, 'ON_LEAVE');

\o /dev/null
-- Prices and credit: vaccines Karachi to Lahore cost 64,000 + 23.23 a kg
SELECT pg_temp.same('Quote: price, hours and temperature range', '180200 43 -22.00 -15.00', (SELECT round(fee_pkr) || ' ' || promise_hours || ' ' || min_temp_c || ' ' || max_temp_c FROM fn_quote(1, 2, 'VACCINE', 5000)));
SELECT pg_temp.same('Quote: every route and cargo has a price', '24', (SELECT count(*)::text FROM rate_card));
CALL sp_customer_book(900001, 1, 2, 'VACCINE', 5000, 4000000) \gset a_
SELECT set_config('t.a', :'a_p_shipment_id', true);
SELECT pg_temp.same('Booking: listed fee and the range of the cargo', '180200 -22.00 -15.00', (SELECT round(freight_fee_pkr) || ' ' || req_min_temp_c || ' ' || req_max_temp_c FROM shipments WHERE shipment_id = :a_p_shipment_id));
SELECT pg_temp.same('Credit: a booked load counts before its bill exists', '180200', round(fn_customer_owes(900001))::text);
SELECT pg_temp.expect('Credit: booking above the limit refused', 'CR043', 'CALL sp_customer_book(900001, 1, 2, ''VACCINE'', 5000, 4000000)');
SELECT pg_temp.expect('Booking: no price for the same city', 'CR020', 'CALL sp_customer_book(900002, 1, 1, ''VACCINE'', 5000, 1)');
SELECT pg_temp.expect('Booking: no price for weight zero', 'CR020', 'CALL sp_customer_book(900002, 1, 2, ''VACCINE'', 0, 1)');
CALL sp_customer_book(900002, 1, 2, 'PHARMA', 5000, 3000000) \gset b_
SELECT set_config('t.b', :'b_p_shipment_id', true);

-- Planning a trip
SELECT pg_temp.expect('Trip: truck too warm refused', 'CR013', 'CALL sp_assign_trip(current_setting(''t.a'')::bigint, 900003, 900001, ''PK-T'', 40)');
SELECT pg_temp.expect('Trip: driver on leave refused', 'CR041', 'CALL sp_assign_trip(current_setting(''t.a'')::bigint, 900001, 900003, ''PK-T'', 40)');
CALL sp_assign_trip(:a_p_shipment_id, 900001, 900001, 'PK-T', 40) \gset x_
SELECT set_config('t.x', :'x_p_trip_id', true);
SELECT pg_temp.expect('Trip: same driver twice refused', 'CR041', 'CALL sp_assign_trip(current_setting(''t.b'')::bigint, 900002, 900001, ''PK-T'', 40)');
SELECT pg_temp.expect('Trip: same truck twice refused', 'CR041', 'CALL sp_assign_trip(current_setting(''t.b'')::bigint, 900001, 900002, ''PK-T'', 40)');
SELECT pg_temp.expect('Trip: same load twice refused', 'CR041', 'CALL sp_assign_trip(current_setting(''t.a'')::bigint, 900002, 900002, ''PK-T'', 40)');
SELECT pg_temp.expect('Workshop: a planned truck cannot leave service', 'CR046', 'CALL sp_take_out_of_service(900001, ''Yearly service'')');

-- The driver's check
SELECT pg_temp.expect('Start: refused before the truck check', 'CR041', 'CALL sp_start_trip(current_setting(''t.x'')::bigint, 900001)');
SELECT pg_temp.expect('Check: another driver refused', 'CR042', 'CALL sp_check_truck(current_setting(''t.x'')::bigint, 900002, true, true, true)');
CALL sp_check_truck(:x_p_trip_id, 900001, false, true, true, 'Compressor noise') \gset c_
SELECT pg_temp.same('Check: a failed truck goes to the workshop and the load back to the board', 'f MAINTENANCE CANCELLED BOOKED',
    (SELECT :'c_p_passed' || ' ' || r.health_status || ' ' || t.trip_status || ' ' || s.shipment_status FROM driver_trips t JOIN reefer_units r USING (reefer_id) JOIN shipments s USING (shipment_id) WHERE trip_id = :x_p_trip_id));
SELECT pg_temp.same('Check: the reason is in the audit trail', 'Failed the driver''s check: Compressor noise test.user', (SELECT note || ' ' || changed_by FROM status_audit_log WHERE entity = 'truck' AND entity_id = 900001 ORDER BY audit_id DESC LIMIT 1));
SELECT pg_temp.expect('Workshop: return needs the work done', 'CR046', 'CALL sp_return_to_service(900001, '' '', true)');
CALL sp_return_to_service(900001, 'New compressor belt', true);
SELECT pg_temp.same('Workshop: back in service with a new calibration', 'AVAILABLE ' || current_date, (SELECT health_status || ' ' || last_calibration_date FROM reefer_units WHERE reefer_id = 900001));
SELECT pg_temp.expect('Workshop: cannot return a truck twice', 'CR046', 'CALL sp_return_to_service(900001, ''Nothing'', true)');

-- On the road
CALL sp_assign_trip(:a_p_shipment_id, 900001, 900001, 'PK-T', 40) \gset y_
SELECT set_config('t.y', :'y_p_trip_id', true);
CALL sp_assign_trip(:b_p_shipment_id, 900002, 900002, 'PK-T', 40) \gset z_
SELECT set_config('t.z', :'z_p_trip_id', true);
CALL sp_check_truck(:y_p_trip_id, 900001, true, true, true) \g
CALL sp_start_trip(:y_p_trip_id, 900001);
SELECT pg_temp.same('Start: trip, shipment, truck and bill change together', 'DRIVING DISPATCHED IN_TRANSIT 180200.00',
    (SELECT t.trip_status || ' ' || s.shipment_status || ' ' || r.health_status || ' ' || m.billing_amount_pkr FROM driver_trips t JOIN shipments s USING (shipment_id) JOIN reefer_units r ON r.reefer_id = t.reefer_id JOIN cargo_manifests m USING (shipment_id) WHERE trip_id = :y_p_trip_id));
SELECT pg_temp.same('Credit: the bill replaces the booking, nothing counts twice', '180200', round(fn_customer_owes(900001))::text);
SELECT pg_temp.expect('Report: another driver refused', 'CR041', 'CALL sp_report_problem(current_setting(''t.y'')::bigint, 900002, ''COOLING'')');
SELECT pg_temp.expect('Report: cooling problem stored', 'OK', 'CALL sp_report_problem(current_setting(''t.y'')::bigint, 900001, ''COOLING'', ''Getting warm'')');
SELECT pg_temp.expect('Cancel: refused once the truck has left', 'CR041', 'CALL sp_cancel_trip(current_setting(''t.y'')::bigint, ''Too late'')');
CALL sp_rescue_with_truck(:a_p_shipment_id, 900002, 'Compressor fault');
SELECT pg_temp.same('Rescue: the driver continues with the spare truck', '900002 DRIVING', (SELECT reefer_id || ' ' || trip_status FROM driver_trips WHERE trip_id = :y_p_trip_id));
SELECT pg_temp.same('Rescue: the load that waited for that truck is planned again', 'CANCELLED BOOKED', (SELECT trip_status || ' ' || shipment_status FROM driver_trips JOIN shipments USING (shipment_id) WHERE trip_id = :z_p_trip_id));

-- Handing over
SELECT pg_temp.expect('Delivery: no signature refused', 'CR041', 'CALL sp_hand_over(current_setting(''t.y'')::bigint, 900001, ''Receiver'', 40, '''')');
SELECT pg_temp.expect('Delivery: a script instead of a signature refused', 'CR041', 'CALL sp_hand_over(current_setting(''t.y'')::bigint, 900001, ''Receiver'', 40, ''<script>alert(1)</script>'')');
SELECT pg_temp.expect('Delivery: more packages than loaded refused', 'CR041', 'CALL sp_hand_over(current_setting(''t.y'')::bigint, 900001, ''Receiver'', 41, ''M 1 1 L 20 20 L 30 5'')');
SELECT pg_temp.expect('Delivery: missing packages need a note', 'CR041', 'CALL sp_hand_over(current_setting(''t.y'')::bigint, 900001, ''Receiver'', 39, ''M 1 1 L 20 20 L 30 5'')');
SELECT pg_temp.expect('Claim: refused before delivery', 'CR045', 'CALL sp_submit_claim(current_setting(''t.a'')::bigint, 900001, 1000, ''Boxes were wet'')');
SELECT pg_temp.same('Delivery: a refused hand-over changed nothing', 'DISPATCHED', (SELECT shipment_status FROM shipments WHERE shipment_id = :a_p_shipment_id));
SELECT pg_temp.expect('Delivery: signed', 'OK', 'CALL sp_hand_over(current_setting(''t.y'')::bigint, 900001, ''Receiver'', 40, ''M 1 1 L 20 20 L 30 5'')');
SELECT pg_temp.same('Delivery: shipment, trip and truck are finished', 'DELIVERED FINISHED AVAILABLE',
    (SELECT s.shipment_status || ' ' || t.trip_status || ' ' || r.health_status FROM driver_trips t JOIN shipments s USING (shipment_id) JOIN reefer_units r ON r.reefer_id = t.reefer_id WHERE trip_id = :y_p_trip_id));

-- Claims and payments
SELECT pg_temp.expect('Claim: for another customer''s load refused', 'CR045', 'CALL sp_submit_claim(current_setting(''t.a'')::bigint, 900002, 1000, ''Boxes were wet'')');
SELECT pg_temp.expect('Claim: above the declared value refused', 'CR045', 'CALL sp_submit_claim(current_setting(''t.a'')::bigint, 900001, 4000001, ''Boxes were wet'')');
CALL sp_submit_claim(:a_p_shipment_id, 900001, 1000, 'Boxes were wet') \gset k_
SELECT set_config('t.k', :'k_p_claim_id', true);
SELECT pg_temp.expect('Claim: second one for the same load refused', 'CR045', 'CALL sp_submit_claim(current_setting(''t.a'')::bigint, 900001, 1000, ''Boxes were wet'')');
SELECT pg_temp.expect('Claim: answer needs a text', 'CR045', 'CALL sp_decide_claim(current_setting(''t.k'')::bigint, ''APPROVED'', '''')');
SELECT pg_temp.expect('Claim: approved', 'OK', 'CALL sp_decide_claim(current_setting(''t.k'')::bigint, ''APPROVED'', ''Photos confirm it'')');
SELECT pg_temp.expect('Claim: cannot be answered twice', 'CR045', 'CALL sp_decide_claim(current_setting(''t.k'')::bigint, ''REJECTED'', ''Changed our mind'')');
SELECT set_config('t.m', (SELECT manifest_id::text FROM cargo_manifests WHERE shipment_id = :a_p_shipment_id), true);
SELECT pg_temp.expect('Payment: recorded', 'OK', 'CALL sp_record_payment(current_setting(''t.m'')::bigint, ''BANK-77'')');
SELECT pg_temp.expect('Payment: a paid bill refused', 'CR047', 'CALL sp_record_payment(current_setting(''t.m'')::bigint, ''BANK-78'')');
SELECT pg_temp.same('Credit: free again after the payment', '0', round(fn_customer_owes(900001))::text);

-- Quality
SELECT pg_temp.expect('Decision: refused without a breach', 'CR044', 'CALL sp_decide_cargo(current_setting(''t.a'')::bigint, ''RELEASED'', ''Looks fine'', ''Nothing to do'')');
CALL sp_dispatch_shipment_and_manifest(:b_p_shipment_id, 900002, 'PK-T', 10);
INSERT INTO coldchain_telemetry_logs (reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct, latitude, longitude, packet_seq_no)
VALUES (900002, :b_p_shipment_id, 1, now(), now(), 14, 50, 25, 67, 1);
SELECT pg_temp.expect('Decision: needs a corrective action', 'CR044', 'CALL sp_decide_cargo(current_setting(''t.b'')::bigint, ''REJECTED'', ''Six degrees too warm'', '''')');
SELECT pg_temp.expect('Decision: cargo rejected', 'OK', 'CALL sp_decide_cargo(current_setting(''t.b'')::bigint, ''REJECTED'', ''Six degrees too warm'', ''Replace the door seal'')');
SELECT pg_temp.same('Decision: closes every alert of the shipment', '1 RESOLVED', (SELECT count(*) || ' ' || min(resolution_status) FROM compliance_breach_alerts WHERE shipment_id = :b_p_shipment_id));
SELECT pg_temp.expect('Decision: only one for each shipment', 'CR044', 'CALL sp_decide_cargo(current_setting(''t.b'')::bigint, ''RELEASED'', ''Second thoughts'', ''Nothing to do'')');

-- Privacy: the same queries, as two customers, as nobody and as staff
SET LOCAL ROLE crlp_portal;
SELECT set_config('crlp.customer_id', '900001', true);
SELECT count(*) || ' ' || min(customer_id) AS seen FROM shipments \gset one_
SELECT count(*) AS seen FROM shipments WHERE shipment_id = :b_p_shipment_id \gset other_
SELECT (SELECT count(*) FROM customers) || ' ' || (SELECT count(*) FROM cargo_manifests) || ' ' || (SELECT count(*) FROM proofs_of_delivery) || ' ' || (SELECT count(*) FROM claims) || ' '
    || (SELECT count(*) FROM compliance_breach_alerts) || ' ' || (SELECT count(*) FROM bill_payments) || ' ' || (SELECT count(*) FROM vw_bills) AS seen \gset related_
SELECT set_config('crlp.customer_id', '', true);
SELECT count(*) AS seen FROM shipments \gset nobody_
RESET ROLE;
SELECT pg_temp.same('Privacy: a customer asking for all shipments gets only their own', '1 900001', :'one_seen');
SELECT pg_temp.same('Privacy: another customer''s shipment does not exist for them', '0', :'other_seen');
SELECT pg_temp.same('Privacy: the same for customers, bills, proofs, claims, alerts, payments and the bill view', '1 1 1 1 0 1 1', :'related_seen');
SELECT pg_temp.same('Privacy: without a customer number there are no rows', '0', :'nobody_seen');
SELECT pg_temp.same('Privacy: the role can read no staff table and run no procedure', 'false false false false', concat_ws(' ', has_table_privilege('crlp_portal', 'app_users', 'SELECT')::text,
    has_table_privilege('crlp_portal', 'drivers', 'SELECT')::text, has_table_privilege('crlp_portal', 'shipments', 'UPDATE')::text, has_function_privilege('crlp_portal', 'sp_decide_claim(bigint, character varying, text)', 'EXECUTE')::text));
SET LOCAL ROLE crlp_api;
SELECT (count(*) > 100000)::text AS seen FROM shipments \gset staff_
RESET ROLE;
SELECT pg_temp.same('Privacy: staff still see every shipment', 'true', :'staff_seen');
\o

SELECT n, CASE WHEN passed THEN 'PASS' ELSE 'FAIL' END AS result, test, expected, left(actual, 90) AS actual FROM results ORDER BY n;
SELECT count(*) FILTER (WHERE passed) || ' of ' || count(*) || ' tests passed' AS summary FROM results;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM results WHERE NOT passed) THEN RAISE EXCEPTION 'Some tests failed.'; END IF;
END $$;
ROLLBACK;
