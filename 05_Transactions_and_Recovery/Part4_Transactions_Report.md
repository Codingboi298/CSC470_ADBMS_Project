# Part 4: Transactions, Concurrency, Deadlocks & Recovery Report

**Project:** ColdRoute Logistics Pakistan (CRLP) — Group 9  
**Engine:** SQL Server 2025 Express (`.\SQLEXPRESS`, DB `CRLP_DB`, `FULL` Recovery Model)  
**Evidence Logs:** [part4_acid_output.txt](../07_Evidence_Appendix/timing_logs/part4_acid_output.txt), [part4_concurrency_output.txt](../07_Evidence_Appendix/timing_logs/part4_concurrency_output.txt), [part4_deadlock_output.txt](../07_Evidence_Appendix/timing_logs/part4_deadlock_output.txt), [part4_backup_restore_output.txt](../07_Evidence_Appendix/timing_logs/part4_backup_restore_output.txt)

---

## 4.1 ACID Properties & Savepoints ([acid_savepoints.sql](acid_savepoints.sql))

Verified live on `CRLP_DB` (`Reefer_ID = 37`):

| Scenario | Operations Executed | Error / Constraint Triggered | Outcome & Verification |
|---|---|---|---|
| **A (`COMMIT`)** | Inserted `CRLP-P4-ACID-OK` (`Shipment_ID = 110001`), reserved `Dock_ID = 1`, set `Reefer_ID = 37` to `IN_TRANSIT`, inserted `Cargo_Manifests` (`275,000.00 PKR`) | None | **PASS:** All 4 tables committed atomically (`DISPATCHED`, `IN_TRANSIT`, `CONFIRMED`, `275000.00`). |
| **B (`SAVEPOINT`)** | Inserted `CRLP-P4-SAVEPOINT` (`Shipment_ID = 110002`), reserved `Dock_ID = 1`, set `SAVE TRANSACTION sp_AfterDockReserve`, attempted invalid manifest (`Billing_Amount_PKR = -500.00`) | **Error 547** (`CK_CargoManifests_Amount`) | **PASS:** Rolled back **only** to `sp_AfterDockReserve`, preserved dock reservation (`CONFIRMED`), inserted valid manifest (`PK-P4-SAVE-OK`, `250000.00`), and committed. |
| **C (`ROLLBACK`)** | Inserted `CRLP-P4-ROLLBACK`, then attempted `Dock_Reservations` with `Slot_End_UTC < Slot_Start_UTC` | **Error 547** (`CK_DockRes_SlotTime`) | **PASS:** Full `ROLLBACK TRANSACTION` executed; `SELECT COUNT(*) ... WHERE Tracking_Number = 'CRLP-P4-ROLLBACK'` returned **`0`**. |

---

## 4.2 Schedules, Precedence Graphs, View Serializability, Strict 2PL & Recoverability

### 4 Transactions on Contended Entities (`D1` = Dock 1 Capacity/Slot, `R1` = Reefer 1 State, `S1` = Shipment 1 Fee/Status)
- **`T1` (Dispatch & Lock Dock/Reefer):** `r1(D1), w1(D1), r1(R1), w1(R1)` *(4 operations)*
- **`T2` (Re-route Dock & Update Shipment):** `r2(D1), w2(D1), w2(S1)` *(3 operations)*
- **`T3` (Telemetry Audit & Shipment Escalation):** `r3(R1), r3(S1), w3(S1)` *(3 operations)*
- **`T4` (Manifest Billing Settlement):** `r4(S1), w4(S1), r4(D1)` *(3 operations)*

### Schedule `S_A` (Conflict-Serializable, Strict 2PL, Recoverable & Cascadeless)
`S_A: r1(D1), r3(S1), w1(D1), r1(R1), w1(R1), c1, r3(R1), w3(S1), c3, r2(D1), w2(D1), w2(S1), c2, r4(S1), w4(S1), r4(D1), c4`

- **Conflict Precedence Graph Edges:**
  - On `D1`: `w1(D1) -> r2(D1), w2(D1)` (`T1 -> T2`); `w1(D1) -> r4(D1)` (`T1 -> T4`); `w2(D1) -> r4(D1)` (`T2 -> T4`)
  - On `R1`: `w1(R1) -> r3(R1)` (`T1 -> T3`)
  - On `S1`: `r3(S1), w3(S1) -> w2(S1)` (`T3 -> T2`); `w3(S1) -> r4(S1), w4(S1)` (`T3 -> T4`); `w2(S1) -> r4(S1), w4(S1)` (`T2 -> T4`)
- **Precedence Graph (Acyclic DAG):**

```mermaid
flowchart LR
    T1((T1)) --> T3((T3))
    T3 --> T2((T2))
    T2 --> T4((T4))
    T1 --> T2
    T1 --> T4
    T3 --> T4
```

- **Conflict Serializability:** Acyclic -> **Conflict-Serializable**, equivalent to serial order **`<T1, T3, T2, T4>`**.
- **Produced by Strict 2PL?** **Yes.** `T1` holds `X(D1), X(R1)` and `T3` holds `S(S1)` concurrently until `c1`; after `c1`, `T3` acquires `S(R1)` and upgrades `S(S1) -> X(S1)` until `c3`; `T2` holds `X(D1), X(S1)` until `c2`; `T4` holds `X(S1), S(D1)` until `c4`. All locks are held until commit.
- **Recoverable & Cascadeless?** **Yes (Strict, Cascadeless, Recoverable).** Every transaction reads only committed values (`T3` reads `R1` after `c1`, `T2` reads `D1` after `c1`, `T4` reads `S1` & `D1` after `c2` & `c3`).

### Schedule `S_B` (Non-Conflict-Serializable, Not View-Serializable, Not Strict 2PL)
`S_B: r1(D1), r2(D1), w1(D1), w2(D1), r1(R1), w1(R1), c1, w2(S1), c2, r3(R1), r3(S1), w3(S1), c3, r4(S1), w4(S1), r4(D1), c4`

- **Conflict Precedence Graph Cycle:** `r2(D1)` precedes `w1(D1)` (`T2 -> T1`) AND `r1(D1), w1(D1)` precede `w2(D1)` (`T1 -> T2`) -> **Cycle `T1 <-> T2`** -> **Not Conflict-Serializable**.
- **View Serializability Check:**
  - *Initial Reads:* Both `T1` and `T2` read initial `D1` (lost update).
  - *Final Writes:* `w2(D1)` is final write on `D1`; `w1(R1)` on `R1`; `w4(S1)` on `S1`.
  - In any serial schedule, either `T1` precedes `T2` (so `T2` reads `D1` from `T1`, violating initial read) or `T2` precedes `T1` (so `T1` reads `D1` from `T2` and `w1(D1)` becomes final write, violating both initial read and final write). Thus **`S_B` is NOT View-Serializable**.
- **Produced by Strict 2PL?** **No.** Both `T1` and `T2` acquire `S(D1)` and then attempt to upgrade to `X(D1)` while holding `S(D1)`, causing a lock-conversion deadlock before commit.
- **Recoverable & Cascadeless Classification:** **Recoverable and Cascadeless** (no transaction reads an uncommitted write—`T1`/`T2` read initial `D1`, `T3` reads after `c1`/`c2`, `T4` reads after `c2`/`c3`—even though `S_B` suffers a non-serializable lost update on `D1`).

---

## 4.3 Concurrency Anomalies & Isolation-Level Cost ([concurrency_isolation.sql](concurrency_isolation.sql))

All four concurrency anomalies were reproduced and prevented across live parallel `sqlcmd` sessions ([part4_concurrency_output.txt](../07_Evidence_Appendix/timing_logs/part4_concurrency_output.txt)):

| Anomaly | Reproduction Mode & Observed Result | Preventing Isolation / Lock & Observed Result |
|---|---|---|
| **Dirty Read** | `READ UNCOMMITTED` read uncommitted `999,999.00 PKR` before Session A rolled back. | `READ COMMITTED` blocked until rollback and read committed **`200,000.00 PKR`**. |
| **Non-Repeatable Read** | `READ COMMITTED` read `200,000.00` then **`225,000.00`** mid-transaction. | `REPEATABLE READ` held `S`-lock; read **`225,000.00`** then **`225,000.00`**. |
| **Phantom Read** | `REPEATABLE READ` counted `0` matching rows, then **`1`** after concurrent insert. | `SERIALIZABLE` held RangeS-S lock; counted **`0`** then **`0`**. |
| **Lost Update** | Two concurrent `READ COMMITTED` read-modify-writes (`+10,000` each from `200,000`) ended at **`210,000.00`** (`10k` lost). | `READ COMMITTED WITH (UPDLOCK)` serialized updates to **`220,000.00`**. |

### 4-Session Hot-Entity Contention Benchmark (`Shipments` IDs `1..5`, 100 Attempts per Mode)
| Isolation / Locking Mode | Elapsed Time | Committed | Deadlock Aborts (`Msg 1205`) | Effective Throughput |
|---|---:|---:|---:|---:|
| **`READ COMMITTED + UPDLOCK`** | **1,357.7 ms** | **100 / 100** | **0** | **73.65 tx/s** |
| `REPEATABLE READ` | 13,077.4 ms | 65 / 100 | 35 | 4.97 tx/s |
| `SERIALIZABLE` | 6,019.0 ms | 70 / 100 | 30 | 11.63 tx/s |

**Takeaway:** Upgrading from `READ COMMITTED + UPDLOCK` to `REPEATABLE READ` / `SERIALIZABLE` on hot entities collapsed throughput by **6.3x–14.8x** and caused **30%–35% transaction aborts** due to shared-to-exclusive lock-conversion deadlocks.

---

## 4.4 Deadlock Detection, Wait-For Graph & Prevention ([deadlock_demo.sql](deadlock_demo.sql))

### Real Deadlock Capture ([part4_deadlock_output.txt](../07_Evidence_Appendix/timing_logs/part4_deadlock_output.txt))
- **Session A** locked `Dock_ID = 1`, waited 2s, requested `Dock_ID = 2` -> **COMMITTED (Survivor)**.
- **Session B** locked `Dock_ID = 2`, waited 2s, requested `Dock_ID = 1` -> Aborted by SQL Server's Wait-For Graph detector:
  > `Session B: DEADLOCK VICTIM -> Msg 1205: Transaction (Process ID 74) was deadlocked on lock resources with another process and has been chosen as the deadlock victim. Rerun the transaction.`

```mermaid
flowchart LR
    SA["Session A (Locks Dock_ID = 1)"] -->|"Waits for X-Lock on Dock_ID = 2"| SB["Session B (PID 74 - VICTIM, Locks Dock_ID = 2)"]
    SB -->|"Waits for X-Lock on Dock_ID = 1"| SA
```

### Deadlock Prevention Comparison (`TS(T_A) = 10` Older, `TS(T_B) = 20` Younger)
1. **Canonical Lock Ordering (Implemented & Verified):** Both sessions acquire locks in ascending `Dock_ID` order (`Dock_ID = 1` then `Dock_ID = 2`). Both concurrent sessions committed cleanly with **0 deadlocks**.
2. **Wait-Die (Non-Preemptive — Older Waits, Younger Dies):**
   - If `T_A (TS=10)` holds `Dock_ID = 1` and `T_B (TS=20)` requests `Dock_ID = 1`: `T_B` is younger (`TS=20 > 10`) -> **`T_B` aborts (dies)** and restarts with its original timestamp `20`.
   - If `T_B (TS=20)` holds `Dock_ID = 2` and `T_A (TS=10)` requests `Dock_ID = 2`: `T_A` is older (`TS=10 < 20`) -> **`T_A` waits** until `T_B` finishes or aborts.
3. **Wound-Wait (Preemptive — Older Wounds Younger, Younger Waits):**
   - If `T_B (TS=20)` holds `Dock_ID = 2` and `T_A (TS=10)` requests `Dock_ID = 2`: `T_A` is older (`TS=10 < 20`) -> **`T_A` wounds (preempts/aborts) `T_B`**, takes `Dock_ID = 2`, and commits; `T_B` restarts with `TS=20`.
   - If `T_A (TS=10)` holds `Dock_ID = 1` and `T_B (TS=20)` requests `Dock_ID = 1`: `T_B` is younger -> **`T_B` waits**.

---

## 4.5 WAL Recovery Log & Measured Backup / Restore RPO & RTO

### Write-Ahead Logging (WAL) Crash Recovery Trace (6 CRLP Transactions)
Initial state before log: `Dock1_Cap = 25000`, `Ship1_Fee = 320000`, `Reefer1_Temp = -18`, `Manifest1_Amt = 320000`, `Ship2_Fee = 185000`.

| LSN | Log Record | Description |
|---:|---|---|
| 1 | `<T1, START>` | Begin dock capacity adjustment |
| 2 | `<T1, Dock1_Cap, 25000, 26000>` | Update `Dock1_Cap` |
| 3 | `<T1, COMMIT>` | `T1` committed before checkpoint |
| 4 | `<T2, START>` | Begin shipment 1 fee adjustment |
| 5 | `<T3, START>` | Begin reefer calibration offset |
| 6 | `<T2, Ship1_Fee, 320000, 335000>` | Update `Ship1_Fee` |
| 7 | `<CKPT {T2, T3}>` | Checkpoint flushes dirty pages of `T1` |
| 8 | `<T4, START>` | Begin manifest billing update |
| 9 | `<T3, Reefer1_Temp, -18, -20>` | Update `Reefer1_Temp` |
| 10 | `<T2, COMMIT>` | `T2` commits after checkpoint |
| 11 | `<T4, Manifest1_Amt, 320000, 335000>` | Update `Manifest1_Amt` |
| 12 | `<T5, START>` | Begin shipment 2 update |
| 13 | `<T5, Ship2_Fee, 185000, 190000>` | Update `Ship2_Fee` |
| 14 | `<T4, COMMIT>` | `T4` commits |
| 15 | `<T5, ABORT>` (CLR `<T5, Ship2_Fee, 185000>`) | `T5` rolled back cleanly before crash |
| 16 | `<T6, START>` | Begin uncompleted dock adjustment |
| 17 | `<T6, Dock1_Cap, 26000, 24000>` | Uncommitted write on `Dock1_Cap` |
| — | **SYSTEM CRASH** | Power loss before `T3` or `T6` commit |

- **Transaction Sets:**
  - *Before-Checkpoint Committed (ignored in REDO if checkpoint flushed):* `{T1}`
  - **REDO Set** (active at/after `<CKPT>` and committed before crash): **`{T2, T4}`**
  - **UNDO Set** (uncommitted at crash): **`{T3, T6}`** *(note `T5` already aborted via CLR)*
- **Recovered Final Values (UNDO backward from LSN 17->1, then REDO forward from `<CKPT>`):**
  - `Dock1_Cap = 26000` (`T6` undone -> `26000`; `T1` committed before checkpoint)
  - `Ship1_Fee = 335000` (`T2` redone)
  - `Reefer1_Temp = -18` (`T3` undone)
  - `Manifest1_Amt = 335000` (`T4` redone)
  - `Ship2_Fee = 185000` (`T5` aborted)
- **What Happens if the WAL Rule Is Violated:**
  1. *Flushing a dirty page (`T6`) to disk BEFORE its undo log record reaches stable WAL:* On crash, recovery cannot undo `T6`, permanently leaving uncommitted `Dock1_Cap = 24000` on disk (**Atomicity violated**).
  2. *Acknowledging `COMMIT` (`T2`) BEFORE its redo log record is flushed to disk:* On crash before the dirty page flushes, `T2`'s committed `Ship1_Fee = 335000` is lost permanently (**Durability violated**).

### Live Measured Backup & Point-in-Time Restore ([backup_restore.sql](backup_restore.sql))
Executed on `CRLP_DB` (`FULL` recovery model) in [part4_backup_restore_output.txt](../07_Evidence_Appendix/timing_logs/part4_backup_restore_output.txt):

| Operation / Metric | Measured Result | Stated SLA Target | Status |
|---|---|---|---|
| **FULL Database Backup** (`30,378` pages) | **646 ms** (`0.546s` @ `434.659 MB/s`) | <= 15 min | **PASS** |
| **Transaction Log Backup** (`9` pages) | **74 ms** (`0.005s` @ `14.062 MB/s`) | <= 5 min | **PASS** |
| **Point-in-Time Restore (`RTO`)** (`FULL + LOG STOPAT`) | **1,477 ms (`1.48 s`)** (`0.707s` FULL + `0.006s` LOG) | **RTO <= 120 s** | **PASS (81x better)** |
| **Point-in-Time Recovery (`RPO`)** | **`RPO = 0 s`** (`Keep_Marker_Found = 1`, `Disaster_Marker_Found = 0`) | **RPO <= 5 min** | **PASS** |
| **Restored Integrity Check** (`CRLP_DB_Restored`) | `Shipments = 110,001`, `Telemetry = 320,000` | Exact match | **PASS** |