# Evidence index

Everything here was written by our own runs. The first lines of each log show when it ran. Parts 3 to 6, the forecast test and the drills were measured on 19 December, before the web app was added. We ran them again with it on 20 December and every check passed. In one run of the API test that day, the check "Hub copies can still be read" failed. It passed in every repeat and in 2,148 further requests during two outages of the core, so its cause is not known. Files in `logs` with the ending `.json` hold the same results as numbers.

## Logs

| Report section | File in `logs` | Shows |
|---|---|---|
| 2.2 | `part2_queries.txt` | results of the six queries |
| 2.3 | `part2_programming_tests.txt`, `part2_life_cycle_tests.txt`, `part2_spoilage_tests.txt`, `part2_portal_tests.txt` | 140 success and failure cases |
| 3.2 to 3.4 | `part3_optimization.txt` | all plans with EXPLAIN ANALYZE, before and after |
| 3.3 | `part3_statistics.txt` | old against fresh statistics |
| 3.5 | `part3_index_types.txt` | tree height and fan-out, hash index, hash partitions |
| 3.6 | `part3_rejected_index.txt` | write cost against read gain |
| 4.1 | `part4_acid.txt` | COMMIT, SAVEPOINT, ROLLBACK |
| 4.2 | `part4_schedules.txt` | both schedules, checked by program |
| 4.3 | `part4_concurrency.txt` | concurrency problems and the cost of each level |
| 4.4 | `part4_deadlock.txt` | wait-for graph and the server's own report |
| 4.5 | `part4_recovery.txt` | log exercise, backup and restore |
| 5.1 | `part5_fragments.txt` | completeness, disjointness, reconstruction |
| 5.2 | `part5_replication.txt` | delays and quorum |
| 5.3 | `part5_joins.txt` | three join strategies |
| 5.4 | `part5_2pc.txt` | two-phase commit with failures |
| 5.5 | `part5_partition.txt`, `drill_1_hub_stopped.txt`, `drill_2_network_cut.txt`, `drill_4_worker_stopped.txt` | failures and partitions |
| 5.6 | `part5_failover.txt`, `drill_3_primary_lost.txt` | standby takes over |
| 6.1 | `part6_mongodb.txt` | documents, queries and indexes |
| 7.1 | `part7_end_to_end.txt`, `spoilage.txt`, `story.txt`, `services.txt` | whole system, early warnings, rescue, crashes |
| 7.1 | `web_app.txt` | the web app in a real browser: story, same slot, breach, every role, errors, database lab, stopped hub and core |
| 7.2 | `load_runs/run_1.txt` to `run_3.txt` (`load.txt` is the last one), `load_runs/before_fix_run_*.txt`, `load_runs/api_comparison.txt`, `drill_5_database_restored.txt` | four load levels in three runs; three runs before the last change, two of which failed; the API with and without the web app; a copy of the core restored from backup |

## Other files

| File | Shows |
|---|---|
| `docker/setup_and_verify.txt` | a first start from nothing: data generated, loaded and checked (3.1) |
| `docker/three_clean_resets.txt` | end-to-end tests passed three times, each after deleting and rebuilding all data |
| `screenshots/drill_*.png` | each failure drill as it looked on the screen |
| `screenshots/web_*.png` | pages of the web app, taken during the browser test |
| `compliance_record_example.html` | the printable record of a rescued shipment |
| `rescued_shipment.svg` | Figure 5, taken from that record |
