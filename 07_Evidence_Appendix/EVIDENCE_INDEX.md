# Evidence Appendix Index (Deliverable #4)

All execution plans, IO/timing benchmarks, deadlock captures, replication lag measurements, and backup/restore logs below were generated directly from live runs on this machine (`.\SQLEXPRESS`, 3-node PostgreSQL 17.5, and MongoDB 8.0.10) using Group 9's deterministic Seed-`9` dataset.

| File | Assignment Section | Evidence Contents |
|---|---|---|
| [part2_verification_output.txt](timing_logs/part2_verification_output.txt) | Part 2.1–2.3 | 10-table schema creation, PASS/FAIL tests for `sp_Reserve_Dock_Slot` (`50003`, `50004`), `sp_Dispatch_Shipment_And_Manifest` (`50012`, `50014`), triggers (`50020`, `CRITICAL` breach escalation), 3 views, 2 functions, 6 advanced queries. |
| [part3_dataset_load_log.txt](timing_logs/part3_dataset_load_log.txt) | Part 3.1 | `bcp.exe` bulk-load timings (`15.87s`), exact row counts (`657,574` total; `320,000` telemetry), `40.00%` top-1% skew, `6.52%` dirty telemetry breakdown. |
| [part3_baseline_plans.txt](execution_plans/part3_baseline_plans.txt) | Part 3.2–3.3 | Unindexed `STATISTICS IO, TIME, PROFILE` plans for `B1`–`B5` (`Clustered Index Scan`, `Hash Match`, `Sort`). |
| [part3_optimized_plans.txt](execution_plans/part3_optimized_plans.txt) | Part 3.4 | Optimized `STATISTICS IO, TIME, PROFILE` plans for `O1`–`O5` (`IX_*` seeks, `vw_Mat_Hub_Monthly_Telemetry`, `vw_Mat_HubCat_Shipment_Stats`, SARGable seek). |
| [part3_index_experiments.txt](execution_plans/part3_index_experiments.txt) | Part 3.3, 3.5, 3.6 | Stale vs. updated stats (`Nested Loops` `110,655` reads / `890 ms` -> `Hash Match` `19,697` reads / `210 ms`), `sys.dm_db_index_physical_stats` (`BTree_Height = 3`), 8-bucket hash partitioning (`242–243` reads vs `3–28` B+ Tree seeks), and rejected wide index write amplification (`212 ms` -> `631 ms`). |
| [part4_acid_output.txt](timing_logs/part4_acid_output.txt) | Part 4.1 | `COMMIT`, `SAVE TRANSACTION sp_AfterDockReserve` partial rollback (`Error 547`), and full `ROLLBACK` (`0` rows remaining). |
| [part4_concurrency_output.txt](timing_logs/part4_concurrency_output.txt) | Part 4.3 | Live multi-session reproduction + prevention of Dirty, Non-Repeatable, Phantom, Lost Update, and 4-session contention throughput (`73.65 tx/s` vs `4.97` / `11.63 tx/s`). |
| [part4_deadlock_output.txt](timing_logs/part4_deadlock_output.txt) | Part 4.4 | Live 2-session `Msg 1205` (`PID 74` victim) and canonical lock-ordering prevention (`0` deadlocks). |
| [part4_backup_restore_output.txt](timing_logs/part4_backup_restore_output.txt) | Part 4.5 | `FULL` backup (`646 ms`), `LOG` backup (`74 ms`), point-in-time `RESTORE ... WITH STOPAT` (`RTO = 1,477 ms`, `RPO = 0 s`, `Keep=1`, `Disaster=0`). |
| [part5_distributed_output.txt](timing_logs/part5_distributed_output.txt) | Part 5.1–5.6 | 3-node fragment counts, logical replication lag (`2.45 ms` / `3.02 ms`), `postgres_fdw` (`532.63 ms` -> `40.83 ms`), 2PC commit & abort, node stop/partition heal (`109.2 ms`), `pg_basebackup` failover (`199.1 ms`). |
| [part6_nosql_output.txt](timing_logs/part6_nosql_output.txt) | Part 6.1 | MongoDB 8.0.10 bulk load (`50,000` docs in `3.10 s`), CRUD verification, 2 aggregation pipelines (`49.74 ms`, `71.51 ms`), and `2dsphere` geospatial query (`9.36 ms`). |
| [part7_end_to_end_output.txt](timing_logs/part7_end_to_end_output.txt) | Part 7.1 | Live 3-system flow: SQL Server dispatch -> PostgreSQL `KHI->LHR` replication -> MongoDB telemetry ingest + sync worker -> SQL Server `trg_Telemetry_Breach_Audit` -> `vw_Mat_Hub_Monthly_Telemetry`. |
| [week12_proposal_preview.png](screenshots/week12_proposal_preview.png) | Deliverable #1 | High-DPI PNG render of the 1-page `Week12_Proposal.pdf`. |
| [report_architecture_diagram.png](screenshots/report_architecture_diagram.png) | Part 1.5 / 2.1 | Rendered Page 3 of `CRLP_Group9_Final_Report.pdf` containing **Figure 1.1** (Architecture) & **Figure 2.1** (10-table ER diagram). |
| [report_concurrency_graphs.png](screenshots/report_concurrency_graphs.png) | Part 4.2 / 4.4 | Rendered Page 7 of `CRLP_Group9_Final_Report.pdf` containing **Figure 4.1** (`S_A`/`S_B` Precedence Graphs & `Msg 1205` Wait-For Graph). |
| [report_e2e_pipeline.png](screenshots/report_e2e_pipeline.png) | Part 7.1 | Rendered Page 12 of `CRLP_Group9_Final_Report.pdf` containing **Figure 7.1** (Live 3-System End-to-End Trace). |
