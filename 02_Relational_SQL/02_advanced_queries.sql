-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 2.2: six advanced queries on the core database
-- Run: docker compose exec -T core_db psql -U postgres crlp_core < 02_Relational_SQL/02_advanced_queries.sql
-- ============================================================================

\echo
\echo Q1: cold-chain risk tier per hub and cargo category (joins, GROUP BY, CASE)
SELECT
    h.hub_code,
    s.cargo_category,
    count(DISTINCT s.shipment_id)                        AS total_shipments,
    count(a.alert_id)                                    AS total_alerts,
    count(a.alert_id) FILTER (WHERE a.severity = 'CRITICAL') AS critical_alerts,
    CASE
        WHEN s.cargo_category IN ('VACCINE', 'PHARMA')
             AND count(a.alert_id) FILTER (WHERE a.severity = 'CRITICAL') > 0 THEN 'TIER_1_SEVERE'
        WHEN count(a.alert_id) > 0 THEN 'TIER_2_MODERATE'
        ELSE 'TIER_3_COMPLIANT'
    END                                                  AS risk_tier
FROM hubs h
JOIN shipments s ON s.origin_hub_id = h.hub_id
LEFT JOIN compliance_breach_alerts a ON a.shipment_id = s.shipment_id
GROUP BY h.hub_code, s.cargo_category
ORDER BY critical_alerts DESC, h.hub_code;

\echo
\echo Q2: trucks with more alerts than the average truck of their own hub (correlated subquery)
WITH unit_alerts AS (
    SELECT r.reefer_id, r.unit_code, r.unit_type, r.home_hub_id, count(a.alert_id) AS alerts
    FROM reefer_units r
    LEFT JOIN compliance_breach_alerts a ON a.reefer_id = r.reefer_id
    GROUP BY r.reefer_id
)
SELECT
    u.unit_code,
    u.unit_type,
    h.hub_code AS home_hub,
    u.alerts,
    (SELECT round(avg(p.alerts), 2) FROM unit_alerts p WHERE p.home_hub_id = u.home_hub_id) AS hub_average
FROM unit_alerts u
JOIN hubs h ON h.hub_id = u.home_hub_id
WHERE u.alerts > (SELECT avg(p.alerts) FROM unit_alerts p WHERE p.home_hub_id = u.home_hub_id)
ORDER BY u.alerts DESC, u.unit_code
LIMIT 15;

\echo
\echo Q3: customers with no breached shipment and above-average freight spend (non-correlated subqueries)
SELECT
    c.customer_id,
    c.company_name,
    c.customer_tier,
    count(*)               AS shipments,
    sum(s.freight_fee_pkr) AS freight_spend_pkr
FROM customers c
JOIN shipments s ON s.customer_id = c.customer_id
WHERE c.customer_id NOT IN (
    SELECT b.customer_id FROM shipments b WHERE b.shipment_status = 'BREACHED'
)
GROUP BY c.customer_id
HAVING sum(s.freight_fee_pkr) >= (
    SELECT avg(t.spend)
    FROM (SELECT sum(freight_fee_pkr) AS spend FROM shipments GROUP BY customer_id) t
)
ORDER BY freight_spend_pkr DESC
LIMIT 15;

\echo
\echo Q4: dock use and billing per dock (LEFT JOINs, conditional aggregation, CASE bands)
SELECT
    h.hub_code,
    d.dock_code,
    d.dock_status,
    count(r.reservation_id) AS bookings,
    count(*) FILTER (WHERE r.reservation_status IN ('CONFIRMED', 'CHECKED_IN')) AS active_bookings,
    coalesce(sum(m.billing_amount_pkr), 0) AS billed_pkr,
    CASE
        WHEN d.dock_status <> 'OPERATIONAL' THEN 'UNAVAILABLE'
        WHEN count(r.reservation_id) >= 2 * avg(count(r.reservation_id)) OVER () THEN 'HOT'
        WHEN count(r.reservation_id) > 0 THEN 'NORMAL'
        ELSE 'IDLE'
    END AS use_band
FROM hubs h
JOIN loading_docks d ON d.hub_id = h.hub_id
LEFT JOIN dock_reservations r ON r.dock_id = d.dock_id AND r.hub_id = d.hub_id
LEFT JOIN cargo_manifests m ON m.shipment_id = r.shipment_id
GROUP BY h.hub_code, d.dock_id
ORDER BY bookings DESC, d.dock_code
LIMIT 15;

\echo
\echo Q5: medicine shipments with late readings but no alert (correlated EXISTS and NOT EXISTS)
SELECT
    s.shipment_id,
    s.tracking_number,
    c.company_name,
    s.cargo_category,
    o.hub_code AS origin,
    d.hub_code AS destination
FROM shipments s
JOIN customers c ON c.customer_id = s.customer_id
JOIN hubs o ON o.hub_id = s.origin_hub_id
JOIN hubs d ON d.hub_id = s.dest_hub_id
WHERE s.cargo_category IN ('VACCINE', 'PHARMA')
  AND EXISTS (
      SELECT 1 FROM coldchain_telemetry_logs t
      WHERE t.shipment_id = s.shipment_id
        AND t.received_at_utc - t.recorded_at_utc > INTERVAL '120 seconds'
  )
  AND NOT EXISTS (
      SELECT 1 FROM compliance_breach_alerts a WHERE a.shipment_id = s.shipment_id
  )
ORDER BY s.shipment_id
LIMIT 15;

\echo
\echo Q6: latest reading and thermal state of every truck (LATERAL join, CASE), counted per state
WITH latest AS (
    SELECT
        r.reefer_id,
        CASE
            WHEN t.telemetry_id IS NULL THEN 'NO_TELEMETRY'
            WHEN s.shipment_id IS NULL THEN 'NO_CARGO'
            WHEN t.temp_c NOT BETWEEN s.req_min_temp_c AND s.req_max_temp_c THEN 'OUT_OF_RANGE'
            WHEN t.door_open THEN 'DOOR_OPEN'
            ELSE 'IN_RANGE'
        END AS thermal_state
    FROM reefer_units r
    LEFT JOIN LATERAL (
        SELECT l.telemetry_id, l.shipment_id, l.temp_c, l.door_open
        FROM (
            SELECT DISTINCT ON (reefer_id) *
            FROM coldchain_telemetry_logs
            ORDER BY reefer_id, recorded_at_utc DESC, telemetry_id DESC
        ) l
        WHERE l.reefer_id = r.reefer_id
    ) t ON TRUE
    LEFT JOIN shipments s ON s.shipment_id = t.shipment_id
)
SELECT thermal_state, count(*) AS trucks
FROM latest
GROUP BY thermal_state
ORDER BY trucks DESC;
