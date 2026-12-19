-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 5.1-5.4 Reference SQL: Fragmentation, Logical Replication, FDW & 2PC
-- (Executed automatically across the 3 live nodes by run_part5_distributed.py)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. HORIZONTAL FRAGMENTATION OF Shipments BY Origin_Hub_ID
--    Site 1 (KHI:5431): origin_hub_id = 1
--    Site 2 (LHR:5432): origin_hub_id = 2
--    Site 3 (ISB:5433): origin_hub_id = 3
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS shipments_khi (
    shipment_id         BIGINT PRIMARY KEY,
    tracking_number     VARCHAR(32) NOT NULL UNIQUE,
    customer_id         INT NOT NULL,
    origin_hub_id       INT NOT NULL CHECK (origin_hub_id = 1),
    dest_hub_id         INT NOT NULL,
    reefer_id           INT NULL,
    cargo_category      VARCHAR(20) NOT NULL,
    req_min_temp_c      NUMERIC(5,2) NOT NULL,
    req_max_temp_c      NUMERIC(5,2) NOT NULL,
    cargo_weight_kg     NUMERIC(10,2) NOT NULL,
    declared_value_pkr  NUMERIC(14,2) NOT NULL,
    freight_fee_pkr     NUMERIC(12,2) NOT NULL,
    sla_deadline_utc    TIMESTAMP NOT NULL,
    shipment_status     VARCHAR(20) NOT NULL,
    breach_count        INT NOT NULL,
    created_at          TIMESTAMP NOT NULL,
    dispatched_at       TIMESTAMP NULL,
    delivered_at        TIMESTAMP NULL
);

-- ----------------------------------------------------------------------------
-- 2. VERTICAL FRAGMENTATION OF Customers
--    customers_ops         -> replicated at all 3 hubs (fast local dispatch)
--    customers_billing_pii -> centralized at LHR-HUB (financial/NTN residency)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS customers_ops (
    customer_id     INT PRIMARY KEY,
    company_name    VARCHAR(120) NOT NULL,
    customer_tier   VARCHAR(20) NOT NULL,
    primary_hub_id  INT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers_billing_pii (
    customer_id       INT PRIMARY KEY,
    tax_ntn           VARCHAR(25) NOT NULL UNIQUE,
    credit_limit_pkr  NUMERIC(14,2) NOT NULL,
    contact_email     VARCHAR(120) NOT NULL,
    created_at        TIMESTAMP NOT NULL
);

-- ----------------------------------------------------------------------------
-- 3. DERIVED HORIZONTAL FRAGMENTATION OF Cargo_Manifests
--    Co-located with owning shipments_<hub> fragment via FK on shipment_id
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cargo_manifests_khi (
    manifest_id         BIGINT PRIMARY KEY,
    shipment_id         BIGINT NOT NULL UNIQUE REFERENCES shipments_khi(shipment_id),
    customs_code        VARCHAR(30) NOT NULL,
    total_packages      INT NOT NULL,
    gross_weight_kg     NUMERIC(10,2) NOT NULL,
    billing_amount_pkr  NUMERIC(12,2) NOT NULL,
    payment_status      VARCHAR(20) NOT NULL,
    issued_at           TIMESTAMP NOT NULL
);

-- ----------------------------------------------------------------------------
-- 4. LOGICAL REPLICATION (Node 1 Publisher -> Node 2 & Node 3 Subscribers)
-- ----------------------------------------------------------------------------
-- On Node 1 (KHI:5431):
-- CREATE PUBLICATION pub_khi_shipments FOR TABLE shipments_khi;
--
-- On Node 2 (LHR:5432) & Node 3 (ISB:5433):
-- CREATE TABLE shipments_khi (...); -- same PK schema without conflicting FK
-- CREATE SUBSCRIPTION sub_lhr_khi
--     CONNECTION 'host=127.0.0.1 port=5431 dbname=crlp_khi user=postgres'
--     PUBLICATION pub_khi_shipments WITH (copy_data = false);

-- ----------------------------------------------------------------------------
-- 5. 3-SITE DISTRIBUTED QUERY VIA postgres_fdw (Coordinator: Node 2 LHR:5432)
-- ----------------------------------------------------------------------------
-- CREATE EXTENSION IF NOT EXISTS postgres_fdw;
-- CREATE SERVER srv_khi FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host '127.0.0.1', port '5431', dbname 'crlp_khi');
-- CREATE SERVER srv_isb FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host '127.0.0.1', port '5433', dbname 'crlp_isb');
-- CREATE USER MAPPING FOR postgres SERVER srv_khi OPTIONS (user 'postgres');
-- CREATE USER MAPPING FOR postgres SERVER srv_isb OPTIONS (user 'postgres');

-- ----------------------------------------------------------------------------
-- 6. DISTRIBUTED TWO-PHASE COMMIT (2PC)
-- ----------------------------------------------------------------------------
-- Phase 1 (both KHI & LHR): BEGIN; INSERT ...; PREPARE TRANSACTION 'crlp_2pc_ok';
-- Inspect in-doubt state:  SELECT gid, prepared, owner, database FROM pg_prepared_xacts;
-- Phase 2 (commit):        COMMIT PREPARED 'crlp_2pc_ok';
-- Phase 2 (abort on fail): ROLLBACK PREPARED 'crlp_2pc_fail';