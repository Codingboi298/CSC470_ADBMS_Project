-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 5.2 and 5.3: links between the hub nodes, created by the setup container.
-- It fills in the names in braces and runs each part on the node named there.
-- ============================================================================

-- @part publisher   (on every hub)
-- Publishes the hub's own shipments and dock bookings to the other two hubs
GRANT SELECT ON ALL TABLES IN SCHEMA public TO replicator, crlp_api, crlp_worker;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO crlp_api, crlp_worker;
GRANT INSERT, UPDATE ON shipments_{own}, dock_reservations_{own}, cargo_manifests_{own} TO crlp_worker;
-- Lets the worker wake a stalled link (services/worker.py, watch_links)
GRANT EXECUTE ON FUNCTION pg_reload_conf() TO crlp_worker;
CREATE PUBLICATION pub_{own} FOR TABLE shipments_{own}, dock_reservations_{own};

-- All three fragments together, readable at any hub. Other hubs' rows may be
-- a few milliseconds old, or older while a link is down.
CREATE VIEW shipments_all AS
    SELECT * FROM shipments_khi UNION ALL SELECT * FROM shipments_lhr UNION ALL SELECT * FROM shipments_isb;
CREATE VIEW dock_reservations_all AS
    SELECT * FROM dock_reservations_khi UNION ALL SELECT * FROM dock_reservations_lhr UNION ALL SELECT * FROM dock_reservations_isb;

-- @part subscriber   (on every hub, once for each of the other two)
-- 'local' stores received changes on this node's disk before confirming them. With 'on'
-- the receiving hub would also wait for its own quorum, and after a partition two hubs
-- could wait for each other for ever.
CREATE SUBSCRIPTION sub_{own}_from_{peer}
    CONNECTION 'host=pg_{peer} dbname=crlp_{peer} user=replicator password={password} connect_timeout=3 keepalives_idle=3 keepalives_interval=1 keepalives_count=3'
    PUBLICATION pub_{peer}
    WITH (copy_data = true, synchronous_commit = 'local');

-- @part quorum   (on every hub, after the subscriptions exist)
-- N = 3 copies, W = 2: a transaction that sets synchronous_commit = 'on' waits
-- until this node and at least one of the other two have stored it on disk.
-- Other transactions stay local and fast.
ALTER SYSTEM SET synchronous_standby_names = 'ANY 1 (sub_{peer1}_from_{own}, sub_{peer2}_from_{own})';
ALTER SYSTEM SET synchronous_commit = 'local';

-- @part coordinator   (on Lahore, once for each of the other two)
-- Lets Lahore query the manifests and shipments stored at the other hubs
CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE SERVER srv_{peer} FOREIGN DATA WRAPPER postgres_fdw
    OPTIONS (host 'pg_{peer}', dbname 'crlp_{peer}', connect_timeout '3', use_remote_estimate 'true', fetch_size '5000');
CREATE USER MAPPING FOR postgres SERVER srv_{peer} OPTIONS (user 'replicator', password '{password}');
CREATE SCHEMA remote_{peer};
IMPORT FOREIGN SCHEMA public LIMIT TO (shipments_{peer}, cargo_manifests_{peer}) FROM SERVER srv_{peer} INTO remote_{peer};
