-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 3.2: five baseline queries, run with primary-key and unique indexes only.
-- run_part3.py reads the queries by their @query name.
-- ============================================================================

-- @query Q1  Join: breached medicine shipments from Karachi
SELECT s.shipment_id, s.tracking_number, c.company_name, r.unit_code, s.cargo_category,
       s.declared_value_pkr, m.billing_amount_pkr, s.breach_count
FROM shipments s
JOIN customers c ON c.customer_id = s.customer_id
JOIN cargo_manifests m ON m.shipment_id = s.shipment_id
LEFT JOIN reefer_units r ON r.reefer_id = s.reefer_id
WHERE s.origin_hub_id = 1
  AND s.cargo_category IN ('VACCINE', 'PHARMA')
  AND s.shipment_status = 'BREACHED'
ORDER BY s.declared_value_pkr DESC;

-- @query Q2  Aggregation: monthly sensor summary per hub over 320,000 readings
SELECT h.hub_id, h.hub_code, date_trunc('month', t.recorded_at_utc, 'UTC') AS month_utc,
       count(*) AS total_readings, round(avg(t.temp_c), 2) AS avg_temp_c,
       count(*) FILTER (WHERE t.door_open) AS door_open_events,
       count(*) FILTER (WHERE t.is_duplicate_flag) AS duplicate_packets
FROM coldchain_telemetry_logs t
JOIN hubs h ON h.hub_id = t.hub_id
GROUP BY h.hub_id, h.hub_code, date_trunc('month', t.recorded_at_utc, 'UTC')
ORDER BY h.hub_id, month_utc;

-- @query Q3  Correlated subquery: critical shipments worth more than their hub and cargo average
SELECT s.shipment_id, s.tracking_number, s.origin_hub_id, s.cargo_category, s.declared_value_pkr
FROM shipments s
WHERE s.shipment_status = 'BREACHED'
  AND s.declared_value_pkr > (
      SELECT avg(p.declared_value_pkr) FROM shipments p
      WHERE p.origin_hub_id = s.origin_hub_id AND p.cargo_category = s.cargo_category
  )
  AND EXISTS (
      SELECT 1 FROM compliance_breach_alerts a
      WHERE a.shipment_id = s.shipment_id AND a.severity = 'CRITICAL'
  )
ORDER BY s.declared_value_pkr DESC;

-- @query Q4  Top-N: the 20 busiest trucks since 1 October 2026
SELECT r.reefer_id, r.unit_code, h.hub_code, count(*) AS readings, round(avg(t.temp_c), 2) AS avg_temp_c
FROM coldchain_telemetry_logs t
JOIN reefer_units r ON r.reefer_id = t.reefer_id
JOIN hubs h ON h.hub_id = r.home_hub_id
WHERE t.recorded_at_utc >= '2026-10-01T00:00:00Z'
GROUP BY r.reefer_id, r.unit_code, h.hub_code
ORDER BY readings DESC, r.reefer_id
LIMIT 20;

-- @query Q5  Range: readings of truck 5 from 1 to 15 October 2026
SELECT t.telemetry_id, t.shipment_id, t.recorded_at_utc, t.temp_c, t.humidity_pct, t.door_open
FROM coldchain_telemetry_logs t
WHERE t.reefer_id = 5
  AND (t.recorded_at_utc AT TIME ZONE 'UTC')::date BETWEEN '2026-10-01' AND '2026-10-15'
ORDER BY t.recorded_at_utc, t.telemetry_id;
