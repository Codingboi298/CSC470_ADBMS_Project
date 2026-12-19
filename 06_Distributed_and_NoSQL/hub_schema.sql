-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 5.1: schema of one hub node. The setup container runs the "shared" part
-- once per node, the "copied" part three times (the node's own fragment and the
-- copies it receives from the other two hubs), and the "own" part once.
-- It replaces :hub_tag (khi, lhr, isb) and :hub_id (1, 2, 3).
-- ============================================================================

-- @part shared

-- Reference data, copied to every hub
CREATE TABLE hubs (
    hub_id       INTEGER        PRIMARY KEY,
    hub_code     VARCHAR(16)    NOT NULL UNIQUE,
    hub_name     VARCHAR(100)   NOT NULL,
    city         VARCHAR(50)    NOT NULL,
    province     VARCHAR(50)    NOT NULL,
    region_zone  VARCHAR(20)    NOT NULL,
    created_at   TIMESTAMPTZ(3) NOT NULL
);

-- Vertical fragment of customers: operational columns, copied to every hub.
-- Billing columns live only in customers_billing_pii at Lahore.
CREATE TABLE customers_ops (
    customer_id     INTEGER      PRIMARY KEY,
    company_name    VARCHAR(120) NOT NULL,
    customer_tier   VARCHAR(20)  NOT NULL,
    primary_hub_id  INTEGER      NOT NULL
);

-- @part copied
-- Horizontal fragment of shipments: origin_hub_id = :hub_id
CREATE TABLE shipments_:hub_tag (
    shipment_id         BIGINT         PRIMARY KEY,
    tracking_number     VARCHAR(32)    NOT NULL UNIQUE,
    customer_id         INTEGER        NOT NULL,
    origin_hub_id       INTEGER        NOT NULL CHECK (origin_hub_id = :hub_id),
    dest_hub_id         INTEGER        NOT NULL,
    reefer_id           INTEGER        NULL,
    cargo_category      VARCHAR(20)    NOT NULL,
    req_min_temp_c      NUMERIC(5,2)   NOT NULL,
    req_max_temp_c      NUMERIC(5,2)   NOT NULL,
    cargo_weight_kg     NUMERIC(10,2)  NOT NULL,
    declared_value_pkr  NUMERIC(14,2)  NOT NULL,
    freight_fee_pkr     NUMERIC(12,2)  NOT NULL,
    sla_deadline_utc    TIMESTAMPTZ(3) NOT NULL,
    shipment_status     VARCHAR(20)    NOT NULL,
    breach_count        INTEGER        NOT NULL,
    created_at          TIMESTAMPTZ(3) NOT NULL,
    dispatched_at       TIMESTAMPTZ(3) NULL,
    delivered_at        TIMESTAMPTZ(3) NULL,
    source_version      BIGINT         NOT NULL DEFAULT 0  -- last core event applied; newest wins
);

-- Horizontal fragment of dock_reservations: hub_id = :hub_id.
-- A shipment from another hub can use a dock here, so shipment_id has no foreign key.
CREATE TABLE dock_reservations_:hub_tag (
    reservation_id      BIGINT         PRIMARY KEY,
    dock_id             INTEGER        NOT NULL,
    hub_id              INTEGER        NOT NULL CHECK (hub_id = :hub_id),
    shipment_id         BIGINT         NOT NULL,
    slot_start_utc      TIMESTAMPTZ(3) NOT NULL,
    slot_end_utc        TIMESTAMPTZ(3) NOT NULL,
    reservation_status  VARCHAR(20)    NOT NULL,
    reserved_at         TIMESTAMPTZ(3) NOT NULL,
    source_version      BIGINT         NOT NULL DEFAULT 0,
    CHECK (slot_end_utc > slot_start_utc)
);

-- @part own
-- Derived fragment of cargo_manifests: stored with its shipment
CREATE TABLE cargo_manifests_:hub_tag (
    manifest_id         BIGINT         PRIMARY KEY,
    shipment_id         BIGINT         NOT NULL UNIQUE REFERENCES shipments_:hub_tag (shipment_id),
    customs_code        VARCHAR(30)    NOT NULL,
    total_packages      INTEGER        NOT NULL,
    gross_weight_kg     NUMERIC(10,2)  NOT NULL,
    billing_amount_pkr  NUMERIC(12,2)  NOT NULL,
    payment_status      VARCHAR(20)    NOT NULL,
    issued_at           TIMESTAMPTZ(3) NOT NULL
);
