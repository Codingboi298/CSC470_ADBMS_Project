-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 4.1: atomicity and consistency on the dispatch operation, with COMMIT,
-- SAVEPOINT and ROLLBACK. Run it in a copy of the database (crlp_lab).
-- ============================================================================
\set ON_ERROR_STOP off
\pset footer off
SET client_min_messages = warning;

SELECT min(reefer_id) AS truck FROM reefer_units
WHERE health_status = 'AVAILABLE' AND min_temp_capability_c <= -22 AND payload_capacity_kg >= 15000 \gset

\echo
\echo Case A: booking, dock, truck and bill are committed together
BEGIN;
INSERT INTO shipments (tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c, cargo_weight_kg, declared_value_pkr, freight_fee_pkr, sla_deadline_utc)
VALUES ('P4-COMMIT', 1, 1, 2, 'VACCINE', -22, -15, 10000, 3500000, 275000, '2031-01-12 18:00+00') RETURNING shipment_id AS ship_a \gset
CALL sp_reserve_dock_slot(1, :ship_a, '2031-01-10 08:00+00', '2031-01-10 10:00+00');
CALL sp_dispatch_shipment_and_manifest(:ship_a, :truck, 'PK-P4-A', 180);
COMMIT;
SELECT s.tracking_number, s.shipment_status, r.health_status AS truck, d.reservation_status AS dock, m.billing_amount_pkr
FROM shipments s JOIN reefer_units r USING (reefer_id) JOIN dock_reservations d USING (shipment_id) JOIN cargo_manifests m USING (shipment_id)
WHERE s.tracking_number = 'P4-COMMIT';

\echo
\echo Case B: a bad bill is undone to the savepoint, and the dock booking before it survives
BEGIN;
INSERT INTO shipments (tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c, cargo_weight_kg, declared_value_pkr, freight_fee_pkr, sla_deadline_utc)
VALUES ('P4-SAVEPOINT', 2, 1, 3, 'PHARMA', 2, 8, 8500, 1900000, 250000, '2031-01-12 20:00+00') RETURNING shipment_id AS ship_b \gset
CALL sp_reserve_dock_slot(1, :ship_b, '2031-01-10 12:00+00', '2031-01-10 14:00+00');
SAVEPOINT after_dock;
\echo The next statement breaks ck_cargo_manifests_amount on purpose:
INSERT INTO cargo_manifests (shipment_id, customs_code, total_packages, gross_weight_kg, billing_amount_pkr) VALUES (:ship_b, 'PK-P4-BAD', 90, 8500, -500);
ROLLBACK TO SAVEPOINT after_dock;
INSERT INTO cargo_manifests (shipment_id, customs_code, total_packages, gross_weight_kg, billing_amount_pkr) VALUES (:ship_b, 'PK-P4-GOOD', 90, 8500, 250000);
COMMIT;
SELECT s.tracking_number, d.reservation_status AS dock, m.customs_code, m.billing_amount_pkr
FROM shipments s JOIN dock_reservations d USING (shipment_id) JOIN cargo_manifests m USING (shipment_id)
WHERE s.tracking_number = 'P4-SAVEPOINT';

\echo
\echo Case C: a constraint violation in the last step rolls back the whole transaction
BEGIN;
INSERT INTO shipments (tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c, cargo_weight_kg, declared_value_pkr, freight_fee_pkr, sla_deadline_utc)
VALUES ('P4-ROLLBACK', 3, 2, 3, 'DAIRY_MEAT', 0, 4, 6000, 750000, 145000, '2031-01-12 22:00+00') RETURNING shipment_id AS ship_c \gset
UPDATE loading_docks SET max_capacity_kg = max_capacity_kg - 1 WHERE dock_id = 1;
\echo The next statement breaks ck_dock_res_slot_time on purpose:
INSERT INTO dock_reservations (dock_id, hub_id, shipment_id, slot_start_utc, slot_end_utc) VALUES (1, 1, :ship_c, '2031-01-10 18:00+00', '2031-01-10 16:00+00');
\echo PostgreSQL now refuses every statement until the transaction ends:
SELECT 1;
COMMIT;
\echo COMMIT was answered with ROLLBACK. Nothing is left:
SELECT count(*) AS shipments_left, (SELECT max_capacity_kg FROM loading_docks WHERE dock_id = 1) AS dock_1_capacity_kg
FROM shipments WHERE tracking_number = 'P4-ROLLBACK';
