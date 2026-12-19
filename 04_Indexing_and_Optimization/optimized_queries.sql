-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 3.4: the same five questions after the non-index change (strategy A).
-- Strategy B is the index for each query in recommended_indexes.sql.
-- run_part3.py measures the baseline, A only, B only, and A with B.
-- ============================================================================

-- @query Q1  Partitioning: shipments split by origin hub, so only Karachi is read
SELECT s.shipment_id, s.tracking_number, c.company_name, r.unit_code, s.cargo_category,
       s.declared_value_pkr, m.billing_amount_pkr, s.breach_count
FROM shipments_by_hub s
JOIN customers c ON c.customer_id = s.customer_id
JOIN cargo_manifests m ON m.shipment_id = s.shipment_id
LEFT JOIN reefer_units r ON r.reefer_id = s.reefer_id
WHERE s.origin_hub_id = 1
  AND s.cargo_category IN ('VACCINE', 'PHARMA')
  AND s.shipment_status = 'BREACHED'
ORDER BY s.declared_value_pkr DESC;

-- @query Q2  Materialized view: the summary is stored instead of recalculated
SELECT h.hub_id, h.hub_code, m.month_utc, m.total_readings, m.avg_temp_c, m.door_open_events, m.duplicate_packets
FROM mv_hub_monthly_telemetry m
JOIN hubs h ON h.hub_id = m.hub_id
ORDER BY h.hub_id, m.month_utc;

-- @query Q3  Rewrite: the averages are calculated once, not once per shipment
WITH category_average AS (
    SELECT origin_hub_id, cargo_category, avg(declared_value_pkr) AS average_pkr
    FROM shipments
    GROUP BY origin_hub_id, cargo_category
)
SELECT s.shipment_id, s.tracking_number, s.origin_hub_id, s.cargo_category, s.declared_value_pkr
FROM shipments s
JOIN category_average g USING (origin_hub_id, cargo_category)
WHERE s.shipment_status = 'BREACHED'
  AND s.declared_value_pkr > g.average_pkr
  AND EXISTS (
      SELECT 1 FROM compliance_breach_alerts a
      WHERE a.shipment_id = s.shipment_id AND a.severity = 'CRITICAL'
  )
ORDER BY s.declared_value_pkr DESC;

-- @query Q4  Rewrite: readings are grouped first, and only 20 rows reach the joins
WITH busiest AS (
    SELECT reefer_id, count(*) AS readings, round(avg(temp_c), 2) AS avg_temp_c
    FROM coldchain_telemetry_logs
    WHERE recorded_at_utc >= '2026-10-01T00:00:00Z'
    GROUP BY reefer_id
    ORDER BY readings DESC, reefer_id
    LIMIT 20
)
SELECT r.reefer_id, r.unit_code, h.hub_code, b.readings, b.avg_temp_c
FROM busiest b
JOIN reefer_units r ON r.reefer_id = b.reefer_id
JOIN hubs h ON h.hub_id = r.home_hub_id
ORDER BY b.readings DESC, r.reefer_id;

-- @query Q5  Rewrite: a plain time range that an index can use
SELECT t.telemetry_id, t.shipment_id, t.recorded_at_utc, t.temp_c, t.humidity_pct, t.door_open
FROM coldchain_telemetry_logs t
WHERE t.reefer_id = 5
  AND t.recorded_at_utc >= '2026-10-01T00:00:00Z'
  AND t.recorded_at_utc <  '2026-10-16T00:00:00Z'
ORDER BY t.recorded_at_utc, t.telemetry_id;
