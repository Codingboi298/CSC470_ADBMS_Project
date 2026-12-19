# CSC 470 Advanced Databases — Group 9 Project (CRLP)

**Case Study:** ColdRoute Logistics Pakistan (CRLP) — Distributed Smart Freight & Cold-Chain Fleet Logistics  
**Group / Random Seed:** Group `9` (`SEED = 9`)  
**Stack:** SQL Server 2025 Express (`.\SQLEXPRESS`), Portable Distributed PostgreSQL 17.5 (3 Nodes: `5431–5433`), Portable MongoDB 8.0.10 (`27017`), Python 3.14

---

## Directory Structure

```text
D:\CSC470_ADBMS_Project\
├── README.md                        # This <30-min reproduction guide
├── CRLP_Group9_Final_Report.md      # Consolidated <=18-page final report
├── AI_AND_SOURCES_DECLARATION.md    # Deliverable #5: AI & sources declaration
├── 01_Proposal_and_Architecture\    # Week 12 proposal, Part 1 report, ER & architecture diagrams
├── 02_Relational_SQL\               # 3NF schema, 6 advanced queries, views/procs/funcs/triggers
├── 03_Data_Generator\               # Seed-9 generator (657,574 rows) + bcp bulk loader
├── 04_Indexing_and_Optimization\    # Baseline vs optimized plans, stats & write-amp experiments
├── 05_Transactions_and_Recovery\    # ACID savepoints, isolation anomalies, deadlock, PITR backup/restore
├── 06_Distributed_and_NoSQL\        # Docker Compose, 3-node PG suite, MongoDB suite, E2E integration
├── 07_Evidence_Appendix\            # Real execution plans, timing logs & Part 7 report
└── tools\                           # Portable PostgreSQL 17.5 & MongoDB 8.0.10 binaries
```

---

## Step-by-Step Reproduction Guide (< 30 Minutes Total)

### Prerequisites
- Windows 10/11 with **SQL Server (`.\SQLEXPRESS`)**, `sqlcmd`, and `bcp` on `PATH`.
- **Python 3.14+** (`C:\Users\Neon_\AppData\Local\Python\bin\python.exe`) with `psycopg` and `pymongo`.
- Portable PostgreSQL 17.5 & MongoDB 8.0.10 under `D:\CSC470_ADBMS_Project\tools\` (installed automatically by `setup_portable_stack.ps1`, or run `docker compose up -d` inside `06_Distributed_and_NoSQL\`).

### Execution Order (Measured Runtime ≈ 8–10 Minutes)

1. **Optional Tool Setup (~2–5 min if `tools\` not yet present):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File D:\CSC470_ADBMS_Project\06_Distributed_and_NoSQL\setup_portable_stack.ps1
   ```
2. **Part 2 — Schema, Programmability Tests & 6 Advanced Queries (~5 s):**
   ```powershell
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\02_Relational_SQL\01_schema_3nf.sql
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\02_Relational_SQL\03_views_procs_triggers.sql
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\02_Relational_SQL\02_advanced_queries.sql
   ```
3. **Part 3.1 — Generate Seed-9 Dataset (657,574 Rows + 50k JSONL) & Bulk Load (~31 s):**
   ```powershell
   C:\Users\Neon_\AppData\Local\Python\bin\python.exe D:\CSC470_ADBMS_Project\03_Data_Generator\generate_dataset.py
   powershell -ExecutionPolicy Bypass -File D:\CSC470_ADBMS_Project\03_Data_Generator\load_to_sqlserver.ps1
   ```
4. **Part 3.2–3.6 — Baseline Queries, Optimization & Index/Stats Experiments (~20 s):**
   ```powershell
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\04_Indexing_and_Optimization\baseline_queries.sql > D:\CSC470_ADBMS_Project\07_Evidence_Appendix\execution_plans\part3_baseline_plans.txt
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\04_Indexing_and_Optimization\optimized_queries.sql > D:\CSC470_ADBMS_Project\07_Evidence_Appendix\execution_plans\part3_optimized_plans.txt
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\04_Indexing_and_Optimization\index_experiments.sql > D:\CSC470_ADBMS_Project\07_Evidence_Appendix\execution_plans\part3_index_experiments.txt
   ```
5. **Part 4 — ACID, Concurrency, Deadlock & Backup/Restore (~70 s):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File D:\CSC470_ADBMS_Project\05_Transactions_and_Recovery\run_part4_live_tests.ps1
   sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\05_Transactions_and_Recovery\backup_restore.sql > D:\CSC470_ADBMS_Project\07_Evidence_Appendix\timing_logs\part4_backup_restore_output.txt
   ```
6. **Part 5 & Part 6 — 3-Node Distributed PostgreSQL & MongoDB (~5.5 min):**
   ```powershell
   C:\Users\Neon_\AppData\Local\Python\bin\python.exe D:\CSC470_ADBMS_Project\06_Distributed_and_NoSQL\run_part5_distributed.py
   C:\Users\Neon_\AppData\Local\Python\bin\python.exe D:\CSC470_ADBMS_Project\06_Distributed_and_NoSQL\nosql_telemetry.py
   ```
7. **Part 7 — Live Cross-System End-to-End Integration (~41 s):**
   ```powershell
   C:\Users\Neon_\AppData\Local\Python\bin\python.exe D:\CSC470_ADBMS_Project\06_Distributed_and_NoSQL\run_part7_end_to_end.py
   ```