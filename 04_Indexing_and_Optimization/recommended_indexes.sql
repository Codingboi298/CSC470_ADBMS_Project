-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 3.4 and 3.5: the indexes and materialized views kept in the live core
-- database after the experiments. All indexes here are B+ trees.
-- ============================================================================

-- Access pattern 1: open breaches per hub and cargo type (Q1, Q3).
-- Partial: holds only the breached shipments, about 2% of the table.
CREATE INDEX ix_shipments_breached ON shipments (origin_hub_id, cargo_category, declared_value_pkr DESC)
    INCLUDE (tracking_number, customer_id, reefer_id, breach_count)
    WHERE shipment_status = 'BREACHED';

-- Access pattern 2: history of one truck over a time range (Q5)
CREATE INDEX ix_telemetry_reefer_time ON coldchain_telemetry_logs (reefer_id, recorded_at_utc)
    INCLUDE (shipment_id, temp_c, humidity_pct, door_open);

-- Access pattern 3: all readings since a date (Q4)
CREATE INDEX ix_telemetry_time ON coldchain_telemetry_logs (recorded_at_utc, reefer_id) INCLUDE (temp_c);

-- Access pattern 4: alerts of one shipment (Q3 and the compliance record)
CREATE INDEX ix_alerts_shipment ON compliance_breach_alerts (shipment_id, severity);

-- Access pattern 5: shipments of one customer, and bookings of one shipment
CREATE INDEX ix_shipments_customer ON shipments (customer_id);
CREATE INDEX ix_dock_res_shipment ON dock_reservations (shipment_id);

-- Access pattern 6: which shipment a truck carried at a given time (sync worker)
CREATE INDEX ix_shipments_truck ON shipments (reefer_id, dispatched_at) WHERE dispatched_at IS NOT NULL;

-- Monthly sensor summary per hub (Q2). Refreshed on a schedule, so it can be a
-- few minutes old. The unique index allows a refresh without blocking readers.
CREATE MATERIALIZED VIEW mv_hub_monthly_telemetry AS
SELECT
    hub_id,
    date_trunc('month', recorded_at_utc, 'UTC') AS month_utc,
    count(*)                                    AS total_readings,
    round(avg(temp_c), 2)                       AS avg_temp_c,
    count(*) FILTER (WHERE door_open)           AS door_open_events,
    count(*) FILTER (WHERE is_duplicate_flag)   AS duplicate_packets
FROM coldchain_telemetry_logs
GROUP BY hub_id, date_trunc('month', recorded_at_utc, 'UTC');
CREATE UNIQUE INDEX uq_mv_hub_monthly ON mv_hub_monthly_telemetry (hub_id, month_utc);
