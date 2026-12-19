# AI & Sources Declaration (Deliverable #5)

**Course:** CSC 470 Advanced Databases — Bahria University, Lahore Campus  
**Group:** Group 9 (Seed `9`)  
**Case Study:** ColdRoute Logistics Pakistan (CRLP)

---

## 1. Declaration
AI tools were partially used for understanding concepts and for development support. The measured results in this submission come from our own runs, and the captured output is in `07_Evidence_Appendix`.

---

## 2. External Sources & References
1. **Microsoft SQL Server Documentation:** T-SQL `SET STATISTICS IO/TIME/PROFILE`, Indexed Views (`WITH SCHEMABINDING`, `NOEXPAND`), Transaction Isolation Levels (`UPDLOCK`, `HOLDLOCK`, `READ COMMITTED` through `SERIALIZABLE`), Deadlock Detection (`Msg 1205`), and `BACKUP`/`RESTORE LOG ... WITH STOPAT` (https://learn.microsoft.com/en-us/sql/sql-server/).
2. **PostgreSQL 17 Official Documentation:** Logical Replication (`CREATE PUBLICATION`/`SUBSCRIPTION`), `postgres_fdw`, Two-Phase Commit (`PREPARE TRANSACTION`), and Streaming Replication & `pg_basebackup` / `pg_ctl promote` (https://www.postgresql.org/docs/17/).
3. **MongoDB 8.0 Manual:** Bulk `insertMany`, Aggregation Pipelines (`$match`, `$expr`, `$group`), and `2dsphere` Geospatial Indexes (`$nearSphere`) (https://www.mongodb.com/docs/manual/).
4. **Real-World Industry Architecture References (Case Study Inspiration):**
   - Turvo Logistics Engineering on Distributed SQL for multi-region freight coordination.
   - BlackBerry Radar Engineering on IoT fleet telemetry ingestion and messy/out-of-order cellular streams.
   - Kleppmann, M. *Designing Data-Intensive Applications* (CAP/BASE trade-offs, replication lag, write amplification, 2PC blocking).