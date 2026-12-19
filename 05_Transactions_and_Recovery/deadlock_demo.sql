-- ============================================================================
-- CRLP - Group 9 (Seed: 9)
-- Part 4.4: steps to show a real deadlock by hand in two windows.
-- run_part4.py runs the same steps automatically and saves the server's report.
--
-- Open two windows (A and B), each with:
--   docker compose exec core_db psql -U postgres crlp_core
-- ============================================================================

-- A1:  BEGIN; UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 1;
-- B2:  BEGIN; UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 2;
-- A3:  UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 2;   -- waits for B
-- B4:  UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 1;   -- deadlock
-- One window receives "ERROR: deadlock detected" (SQLSTATE 40P01) after one second.
-- End with ROLLBACK; in both windows, so the capacities are unchanged.
--
-- Who waits for whom, from a third window while A3 is waiting:
SELECT pid, pg_blocking_pids(pid) AS waits_for, wait_event_type, left(query, 70) AS query
FROM pg_stat_activity
WHERE cardinality(pg_blocking_pids(pid)) > 0;

-- The server's own report:
--   docker compose logs core_db | grep -A 8 "deadlock detected"        (macOS, Linux)
--   docker compose logs core_db | Select-String -Context 0,8 "deadlock detected"   (Windows)
--
-- Prevention: both windows update dock 1 first and dock 2 second. The second
-- window then waits and both commit. sp_reserve_dock_slot and
-- sp_dispatch_shipment_and_manifest follow the same idea: shipment, truck, dock.
