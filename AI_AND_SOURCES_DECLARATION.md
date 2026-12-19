# AI Tools & External Sources Declaration (Deliverable #5)

**Course:** CSC 470 Advanced Databases — Bahria University, Lahore Campus  
**Group:** Group 9 (Seed `9`)  
**Case Study:** ColdRoute Logistics Pakistan (CRLP)

---

## 1. AI Tool Usage Declaration
We used **Google Gemini** (web assistant and agentic IDE assistant) as a brainstorming, code-scaffolding, and documentation-formatting aid under direct team supervision:
- **What AI Assisted With:**
  - Brainstorming domain trade-offs and structuring the 1-page Week 12 proposal and Markdown reports.
  - Generating boilerplate DDL/SQL scripts, the Python Seed-9 dataset generator, and multi-session test harnesses.
  - Helping diagnose environment-specific SQL/driver issues encountered during testing (e.g., `sqlcmd` `QUOTED_IDENTIFIER` behavior with filtered indexes, `DBCC UPDATEUSAGE` clearing `WITH ROWCOUNT` overrides, `O3` window-spool regression, and `psycopg` 3 loading signed `libpq.dll`).
- **What Our Team Verified & Executed Directly:**
  - Every SQL script, Python benchmark, multi-session concurrency/deadlock test, backup/restore run, 3-node PostgreSQL cluster experiment, and MongoDB query was executed live on our Windows machine (`.\SQLEXPRESS`, PostgreSQL 17.5, MongoDB 8.0.10).
  - Every timing table, logical read count, execution plan operator, deadlock error (`Msg 1205`), replication lag, and RPO/RTO figure reported in our submission comes directly from our own captured output files in `07_Evidence_Appendix\`.
  - All team members reviewed the schema, queries, theoretical proofs (3NF/BCNF, schedules/precedence graphs, WAL log, N/R/W, CAP/BASE), and can explain and run live commands during the individual viva.

---

## 2. External Sources & References
1. **Microsoft SQL Server Documentation:** T-SQL `SET STATISTICS IO/TIME/PROFILE`, Indexed Views (`WITH SCHEMABINDING`, `NOEXPAND`), Transaction Isolation Levels (`UPDLOCK`, `HOLDLOCK`, `READ COMMITTED` through `SERIALIZABLE`), Deadlock Detection (`Msg 1205`), and `BACKUP`/`RESTORE LOG ... WITH STOPAT` (https://learn.microsoft.com/en-us/sql/sql-server/).
2. **PostgreSQL 17 Official Documentation:** Logical Replication (`CREATE PUBLICATION`/`SUBSCRIPTION`), `postgres_fdw`, Two-Phase Commit (`PREPARE TRANSACTION`), and Streaming Replication & `pg_basebackup` / `pg_ctl promote` (https://www.postgresql.org/docs/17/).
3. **MongoDB 8.0 Manual:** Bulk `insertMany`, Aggregation Pipelines (`$match`, `$expr`, `$group`), and `2dsphere` Geospatial Indexes (`$nearSphere`) (https://www.mongodb.com/docs/manual/).
4. **Real-World Industry Architecture References (Case Study Inspiration):**
   - Turvo Logistics Engineering on Distributed SQL for multi-region freight coordination.
   - BlackBerry Radar Engineering on IoT fleet telemetry ingestion and messy/out-of-order cellular streams.
   - Kleppmann, M. *Designing Data-Intensive Applications* (CAP/BASE trade-offs, replication lag, write amplification, 2PC blocking).