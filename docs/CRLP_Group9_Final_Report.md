# ColdRoute Logistics Pakistan (CRLP): a distributed cold-chain freight system

**CSC 470 Advanced Databases, BSCS 7th, Bahria University, Lahore Campus. Group 9, data seed 9.**

| Member | Enrolment number |
|---|---|
| Usman Maqsood | 03-134232-110 |
| Umer Abdullah | 03-134232-109 |
| Muhammad Kaif | 03-134232-073 |

CRLP moves vaccines, medicine, dairy and fruit between Karachi, Lahore and Islamabad in refrigerated trucks. The problem is spoilage: most systems tell staff that cargo got too warm after it is already lost. Our system predicts it, shows which dock or spare truck can still be reached, and keeps the proof for auditors. Customers, drivers, staff and managers use it in one web app.

| Result | Measured |
|---|---|
| Warning before cargo leaves its safe range | 13 to 33 minutes ahead, in 800 of 800 simulated cooling failures, with 0 false warnings in 1,600 other trips |
| Reading received to alert stored | median 77 ms |
| Core database restored after a deletion by mistake | 12.3 s, nothing lost |
| Karachi hub lost, standby takes over | 14.6 s, 0 of 261 confirmed writes lost |

Every number comes from our own Docker runs on one laptop (4 processor cores for all containers). The output is saved in `07_Evidence_Appendix/logs`, under the file name given in each section. Running the tests again gives the same pass or fail results, but times change. Only the load test can fail on a slower or busier computer (7.2).

**Change since the proposal.** The proposal named SQL Server for the relational core. We use PostgreSQL 17 instead, so the whole system runs in containers on any computer and the core and the hubs share one SQL dialect. The case study, entities and operations are unchanged.

# Part 1: Case study, requirements and architecture

## 1.1 Case study and workload

Three sites produce and use the data: **Karachi** (port and cold storage), **Lahore** (dry port and distribution) and **Islamabad** (northern distribution). The peak is the 72 hours before Eid in the citrus and mango export season, with three times the normal traffic. The contended entity is the refrigerated dock slot. Wrong data is costly: a double-booked dock or a missed temperature breach spoils cargo worth millions of rupees.

| # | Operation | Type | Per second at peak | Target | Consistency needed | Data touched |
|---|---|---|---:|---:|---|---|
| OP1 | Reserve a cold dock slot | write | 120 | 80 ms | strong | 1 dock, 1 booking |
| OP2 | Dispatch a shipment with truck and bill | write | 90 | 100 ms | strong | 3 tables |
| OP3 | Receive sensor readings | write | 2,500 readings | 50 ms | eventual, each stored once | 10 to 50 readings |
| OP4 | Show free docks of a hub | read | 400 | 30 ms | may be 2 s old | about 50 docks |
| OP5 | Compliance record of a shipment | read | 80 | 150 ms | read your writes | about 300 readings |
| OP6 | Raise a breach alert | read and write | 45 | 200 ms | strong, audited | 1 reading, 1 alert |
| OP7 | Shipments from other hubs | distributed read | 30 | 500 ms | may be seconds old | 3 hubs |
| OP8 | Spoilage dashboard | analytics | 5 a minute | 3 s | may be 5 minutes old | 320,000 readings |

## 1.2 Requirements in conflict, by priority

1. **Consistency against availability.** Two hubs must never book the same dock slot, but a broken network must not stop a hub from working. Bookings are decided in one place (the core database), which refuses conflicts. Hub copies and sensor intake stay available and may be slightly old.
2. **Write speed against read speed.** Indexes make reports fast but slow down 2,500 readings a second. We keep few indexes on readings and store the report summary instead (3.6).
3. **Data location against copying.** Each region's data should stay close to its users and its regulator, but copies are needed to survive a failure. Data is split by hub, and each hub's data is copied to the others without making the user wait.

## 1.3 Choosing the distributed database

| Criterion | Weight | PostgreSQL with fragments and replication | CockroachDB | Cassandra |
|---|---:|---:|---:|---:|
| Consistency | 25% | 5 | 5 | 2 |
| Availability | 15% | 4 | 5 | 5 |
| Latency inside a hub | 15% | 5 | 3 | 5 |
| Scalability | 15% | 4 | 5 | 5 |
| Operational effort | 10% | 3 | 3 | 3 |
| Cost | 10% | 5 | 4 | 5 |
| Fit to bookings and reports | 10% | 5 | 4 | 2 |
| **Weighted score** | 100% | **4.50** | 4.30 | 3.75 |

Scores run from 1 to 5 and are our own judgement. **We chose PostgreSQL.** It gives transactions, foreign keys, logical and streaming replication, two-phase commit and cross-node queries in one free product. **What we give up:** CockroachDB moves data and elects a new leader by itself, while we route by hub, promote a standby with a script and had to write our own checks for replication (4.4, 7.3). **Rejected: Cassandra.** It scales writes best, but OP1 and OP2 need transactions over several rows and tables, and OP7 needs joins.

## 1.4 Data models

| Domain | Model and system | CAP and BASE |
|---|---|---|
| Docks, trucks, shipments, bookings, bills, alerts | relational, PostgreSQL core | CP, ACID. A conflict is refused |
| Copies of shipments, bookings and bills at each hub | relational, three PostgreSQL nodes | AP, BASE. Readable during a network cut, possibly old |
| Raw sensor packets | document, MongoDB | intake does not need the core; the copy in the core follows later (BASE) |
| Monthly summary for managers | materialized view, PostgreSQL core | eventual: refreshed every 5 minutes |

That is two database products. Keeping them in step costs one Python worker. It copies to the core only the first reading of a trip and those outside the limits (47 of 120 readings in the 7.1 scenario).

## 1.5 Architecture

![Figure 1. The running system. Arrows show who writes to whom.](../01_Proposal_and_Architecture/Architecture_Diagrams/architecture.svg)

Every user works in the web app (7.1). Its pages are React files that the API serves itself, so it runs without internet and adds no server. A change and its message to the hubs are saved in one core transaction (the outbox table). The worker delivers each message and marks it. After a crash it simply tries again, because a hub ignores a version it already has.

# Part 2: Relational design and database programming

## 2.1 Schema and normal form

![Figure 2. The ten core tables with their row counts.](../01_Proposal_and_Architecture/Architecture_Diagrams/er_diagram.svg)

**1NF:** every column holds one value. Sensor details that differ by device go into one JSONB column that no rule depends on. **2NF:** the ten tables have single-column keys, so no partial dependency is possible. The price list of the web app has the key (origin, destination, cargo), and the road distance depends on the first two only. It is therefore split into `routes` and `rate_card`. **3NF and BCNF:** each determinant is a candidate key. Two splits were needed:

- `hubs` and `loading_docks` are separate, because `hub_id → city, province` would otherwise repeat for every dock.
- `dock_reservations` and `cargo_manifests` are separate, because a shipment has several bookings but at most one bill (`shipment_id → billing_amount_pkr`).

**Two controlled exceptions.** `dock_reservations.hub_id` repeats the hub of the dock so that bookings can be split by hub. The two-column foreign key `(dock_id, hub_id)` makes a wrong value impossible. `shipments.breach_count` repeats a count so that lists stay fast. The same trigger that writes the alert updates it. The limits copied into an alert are a historical fact, not a repetition.

## 2.2 Advanced queries

`02_advanced_queries.sql` has six queries. Output: `part2_queries.txt`.

| Query | Question | Technique |
|---|---|---|
| Q1 | Risk level of each hub and cargo type | joins, conditional counts, CASE |
| Q2 | Trucks with more alerts than the average of their own hub | correlated subquery |
| Q3 | Customers without a breach who spend more than average | NOT IN and scalar subqueries, not correlated |
| Q4 | Use and billing of each dock | five-table outer join, CASE bands |
| Q5 | Medicine with late readings but no alert | correlated EXISTS and NOT EXISTS |
| Q6 | Latest reading and state of every truck | LATERAL join, CASE |

## 2.3 Views, functions, procedures and triggers

The rules live in the database, so no program can go around them. The API's database user may call procedures but cannot change tables directly.

| Kind | Main ones |
|---|---|
| Views | `vw_hub_dock_availability`, `vw_coldchain_compliance_summary`, `vw_highvalue_atrisk_shipments`, `vw_value_at_risk`, `vw_bills` |
| Functions | `fn_calculate_coldchain_riskscore`, `fn_get_compatible_docks`, `fn_rescue_options`, `fn_quote` |
| Procedures | `sp_reserve_dock_slot`, `sp_dispatch_shipment_and_manifest`, `sp_deliver_shipment`, `sp_handle_alert`, `sp_rescue_with_truck`, `sp_customer_book`, `sp_hand_over` and 20 more |
| Row-level security | eleven tables show a customer only the rows of that customer |
| Triggers | a reading outside the limits creates an alert and marks the shipment; every booking is checked and audited; every status change must follow the `status_rules` table and is recorded with the user's name |

The test files hold 140 success and failure cases, and all pass (`part2_*_tests.txt`). Examples:

| Case | Result |
|---|---|
| Book a free dock, then the slot right after it | both accepted |
| Book an overlapping slot on the same dock | refused, CR004 |
| Book a dock with the wrong temperature zone | refused, CR003 |
| Dispatch with a truck that is too warm, or too small | refused, CR013 and CR014 |
| Dispatch with zero packages | constraint error; booking, truck and bill all stay unchanged |
| Reading outside the limits | one critical alert, shipment marked, risk score rises from 60 to 80 |
| Insert an overlapping booking directly, without the procedure | refused by the exclusion constraint |
| Book a load that costs more than the credit left | refused, CR043 |
| Read all shipments as a customer, without a WHERE clause | only the shipments of that customer |

An exclusion constraint is stronger than a unique index here: it refuses partly overlapping times as well as equal ones.

**Privacy between customers.** A forgotten `WHERE` in a program must not show one customer the cargo of another. For every customer request the API switches to the role `crlp_portal` and sets the customer number for that transaction. PostgreSQL then adds the filter itself. Without a number the role sees nothing.

**A payment is a row of its own.** The hubs hold copies of the bills, so `bill_payments` records the payment and the bill stays unchanged. `vw_bills` joins the two.

# Part 3: Indexing, query processing and optimization

## 3.1 Dataset

`generate_dataset.py` always gives the same data for seed 9: **657,574 rows**, with 320,000 in the largest table, and 50,000 MongoDB documents. The busiest 1% of trucks hold 40.00% of the readings. 6.52% of the readings are messy: 8,078 late, 6,302 duplicate and 6,485 out of order. The start-up check confirms these figures (`docker/setup_and_verify.txt`).

## 3.2 and 3.4 Five queries, before and after

Strategy A is never an index; strategy B is an index. Each cell is the median time and the number of 8 KB pages touched. Both strategies return the same rows as the original. Plans: `part3_optimization.txt`.

| Query | Most expensive operators before | Before | A: no index | B: index | A and B |
|---|---|---:|---:|---:|---:|
| Q1 join: breached medicine from Karachi | full scan on shipments: 19 ms; hash join: 8 ms | 37.9 ms, 3,556 | partition by hub: 24.7 ms, 3,148 | 26.2 ms, 1,755 | 21.9 ms, 2,672 |
| Q2 aggregation: monthly summary | hash join: 384 ms; sort: 276 ms | 1,157 ms, 9,126 | materialized view: 0.16 ms, 2 | 435 ms, 1,922 | 0.16 ms, 2 |
| Q3 correlated subquery: worth more than average | full scan on shipments, 1,996 times: 24,202 ms; grouping, 1,996 times: 4,174 ms | 25,632 ms, 4,436,823 | average once per group: 79.3 ms, 4,534 | 28,951 ms, 4,417,276 | 48.1 ms, 5,192 |
| Q4 top 20 busiest trucks | grouping: 74 ms; full scan on readings: 62 ms | 189 ms, 9,168 | group before joining: 88.4 ms, 9,191 | 126 ms, 727 | 53.8 ms, 750 |
| Q5 range: one truck, 15 days | full scan on readings: 35 ms | 30.4 ms, 9,125 | plain time range: 40.4 ms, 9,125 | 4.1 ms, 2,412 | 0.44 ms, 343 |

- **Q3 gains most from a rewrite.** The original recalculates the same average 1,996 times. No index fixes that, so strategy B alone does not help.
- **Q5 needs both.** The rewrite alone changes nothing, because there is no index to use. The index alone helps less, because a function around the time column hides it.
- **Q2 trades freshness for speed.** The stored summary can be 5 minutes old, which OP8 allows.

## 3.3 How the optimizer worked

![Figure 3. Algebra trees of Q1 and Q5. σ is selection, π projection, ⋈ join, ⟕ left join, τ sort.](../01_Proposal_and_Architecture/Architecture_Diagrams/algebra_trees.svg)

**Q1.** *Heuristics:* the three conditions are pushed below the joins, so 441 of 110,000 shipments go on, and only the needed columns are kept. *Cost-based choices:* the smallest input, the filtered shipments, is joined first. Hash joins win because all 90,000 bills must be matched once and nothing is sorted. The access path is a full scan. With the partial index `ix_shipments_breached` it becomes an index scan.

**Q5.** *As written,* the condition converts every time value to a date, so the planner cannot use an index on time and reads all 320,000 rows. It also guesses 19 rows instead of 340, because it has no statistics for the converted value. *Rewritten* as a plain range, the condition matches the index `(reefer_id, recorded_at_utc)`: the estimate is 345 rows, and the index already gives the rows in time order.

**Old against fresh statistics** (`part3_statistics.txt`). We collected statistics at the end of October, then loaded November and December.

| Statistics | Estimated rows | Actual rows | Join chosen | Pages | Median time |
|---|---:|---:|---|---:|---:|
| old | 1 | 28,257 | nested loop | 93,896 | 130 ms |
| fresh (after ANALYZE) | 28,280 | 28,257 | hash join | 11,365 | 91 ms |

With old statistics the planner expected 1 row and looked up each shipment separately, 28,257 times. The wrong plan touches 8 times as many pages. Here the times are close because all pages were already in memory. With pages on disk, the difference would show in time as well.

## 3.5 B+ tree against hash

Seven B+ tree indexes serve six access patterns: breaches per hub and cargo, readings of a truck over time, readings since a date, alerts of a shipment, shipments of a customer and bookings of a shipment, and the shipment a truck carried at a given time. Height is estimated as 1 + ⌈log(leaves) / log(fan-out)⌉, with the fan-out taken from the entry size.

| Index | Entries | Fan-out | Leaf pages estimated / real | Height estimated / real | Size |
|---|---:|---:|---:|---:|---:|
| `pk_coldchain_telemetry_logs` | 320,000 | 479 | 875 / 875 | 3 / 3 | 6.9 MB |
| `ix_telemetry_reefer_time` | 320,000 | 301 | 2,238 / 2,286 | 3 / 3 | 18.0 MB |
| `ix_telemetry_time` | 320,000 | 407 | 1,532 / 1,577 | 3 / 3 | 12.4 MB |
| `uq_shipments_tracking` | 110,000 | 407 | 420 / 422 | 3 / 3 | 3.3 MB |

| Equality lookup | B+ tree | Hash index |
|---|---:|---:|
| Tracking number (unique) | 0.34 ms, 3.3 MB | 0.25 ms, 4.0 MB |
| Truck (many equal keys) | 0.51 ms, 2.2 MB | 0.51 ms, 12.6 MB |

| Find one truck's readings | Full scan | Hash partitioning, 8 parts | B+ tree |
|---|---:|---:|---:|
| Busy truck 5 | 47.2 ms, 1,580 pages | 4.4 ms, 1,103 pages | 1.0 ms, 31 pages |
| Quiet truck 2500 | 42.6 ms, 1,580 pages | 2.5 ms, 909 pages | 0.16 ms, 4 pages |

The hash index saves one page per lookup. It cannot do ranges or sorting, and with many equal keys it is larger. Hash partitions are uneven because of the busy trucks: the largest holds 1.78 times as many rows as the smallest. **We keep B+ trees**, because Q5 and the sync worker both need a truck and a time range.

## 3.6 A useful index that we reject

Two wide indexes would make the hub report fast. We inserted 25,000 readings with and without them (`part3_rejected_index.txt`).

| | Insert time | Log written | Index size | Report time |
|---|---:|---:|---:|---:|
| Without | 142 ms | 5.0 MB | 6.0 MB | 31.02 ms |
| With | 373 ms | 10.3 MB | 35.3 MB | 1.14 ms |

The indexes cost 9.3 µs for each inserted row and save 29.9 ms for each report. They pay off below 3,225 inserted rows per report. Our workload has 2,500 readings a second and 5 reports a minute, which is **30,000 rows per report**, so we reject them. The materialized view does the job: a refresh takes 280 ms and costs nothing on insert.

# Part 4: Transactions, concurrency, deadlocks and recovery

## 4.1 ACID on the most critical operation

Booking and dispatching one shipment changes four tables (`part4_acid.txt`).

| Case | What happens | Result |
|---|---|---|
| COMMIT | shipment, dock, truck and bill in one transaction | all four changes kept |
| SAVEPOINT | a bill of −500 rupees breaks a constraint; we roll back to the savepoint and write a correct bill | the dock booking before the savepoint and the good bill are kept |
| ROLLBACK | a slot that ends before it starts breaks a constraint in the last step | PostgreSQL refuses further statements, even COMMIT becomes ROLLBACK, and nothing is left |

## 4.2 Schedules

The items are D1 (a dock), R1 (a truck) and S1 (a shipment). `schedules.py` checks every claim below by program.

| Transaction | Operations |
|---|---|
| T1 dispatch | r(D1) w(D1) r(R1) w(R1) |
| T2 move to another dock | r(D1) w(D1) w(S1) |
| T3 compliance check | r(R1) r(S1) w(S1) |
| T4 settle the bill | r(S1) w(S1) r(D1) |

**Schedule A:** r1(D1) r3(S1) w1(D1) r1(R1) w1(R1) c1 r3(R1) w3(S1) c3 r2(D1) w2(D1) w2(S1) c2 r4(S1) w4(S1) r4(D1) c4

**Schedule B:** r1(D1) r2(D1) w1(D1) w2(D1) r1(R1) w1(R1) c1 w2(S1) c2 r3(R1) r3(S1) w3(S1) c3 r4(S1) w4(S1) r4(D1) c4

![Figure 4. Precedence graphs of both schedules, and the wait-for graph of the deadlock in 4.4.](../01_Proposal_and_Architecture/Architecture_Diagrams/schedules_and_deadlock.svg)

| | Schedule A (T1 and T3 overlap) | Schedule B |
|---|---|---|
| Conflict-serializable | yes: T1, T3, T2, T4 | no: cycle between T1 and T2 |
| View-serializable | yes | no. T1 and T2 both read the first D1, but in any serial order the second one reads the value written by the other |
| Strict 2PL can produce it | yes, every lock is free when asked for | no. Both hold a read lock on D1, so w1(D1) must wait for T2 and w2(D1) for T1: a deadlock |
| Recovery class | recoverable, cascadeless and strict | recoverable and cascadeless, because only committed values are read. Not strict: w2(D1) overwrites T1's uncommitted value |

## 4.3 Concurrency problems

Two sessions run at the same time (`part4_concurrency.txt`).

| Problem | Seen at | Prevented by |
|---|---|---|
| Dirty read | never in PostgreSQL. Even at READ UNCOMMITTED the other session read 200,000 and not the uncommitted 999,999, although the new version was already in the page | always prevented: readers see only committed versions (MVCC) |
| Non-repeatable read | READ COMMITTED: 200,000, then 225,000 | REPEATABLE READ: 200,000 both times |
| Phantom | READ COMMITTED: 0 rows, then 1 | REPEATABLE READ: 0 both times, because PostgreSQL reads from one snapshot. The SQL standard promises this only at SERIALIZABLE |
| Lost update | READ COMMITTED: 200,000 + 10,000 + 10,000 gave 210,000 | SELECT … FOR UPDATE: 220,000 |
| Write skew | REPEATABLE READ: two managers each closed a different dock, and none was left | SERIALIZABLE: the second manager is refused with 40001 |

**Cost on a hot item.** Four sessions added to five busy shipments, 400 additions in each round.

| Method | Commits per second | Aborted and repeated | Updates lost |
|---|---:|---:|---:|
| READ COMMITTED, no lock | 285 | 0 | 121 |
| READ COMMITTED + FOR UPDATE | 229 | 0 | 0 |
| REPEATABLE READ + retry | 214 | 222 | 0 |
| SERIALIZABLE + retry | 263 | 215 | 0 |

We use READ COMMITTED with a row lock for bookings. It loses nothing and never repeats work. The stronger levels are also correct, but about a third of their attempts were aborted.

## 4.4 Deadlock

Session A locked dock 1 then asked for dock 2, while session B did the opposite. After one second the server found the cycle (`part4_deadlock.txt`):

> ERROR: deadlock detected. Process 1 waits for ShareLock on transaction …; blocked by process 2. Process 2 waits for ShareLock on transaction …; blocked by process 1.

One session was aborted with 40P01 and the other committed. **Prevention by lock order:** when both take dock 1 first, 20 of 20 rounds had no deadlock. **Wait-die,** with A older (timestamp 10) and B younger (20): A wants B's dock and waits; B wants A's dock, dies, and succeeds on its second attempt with its old timestamp. Under **wound-wait,** A would abort B at once and take the dock.

We also met a deadlock that no single server can see: two hubs waited for each other while each confirmed the other's replicated write. Only the original writer now waits for the quorum, which removes the cycle.

## 4.5 Recovery

**Log exercise** (checked by program in `part4_recovery.txt`). Start values: dock 25,000, shipment 1 fee 320,000, truck target −18, bill 320,000, shipment 2 fee 185,000.

| # | Record | # | Record | # | Record |
|---:|---|---:|---|---:|---|
| 1 | T1 start | 7 | **checkpoint** (active: T2, T3) | 13 | T5 ship2 185,000 → 190,000 |
| 2 | T1 dock 25,000 → 26,000 | 8 | T4 start | 14 | T4 commit |
| 3 | T1 commit | 9 | T3 truck −18 → −20 | 15 | T5 ship2 190,000 → 185,000 (undo) |
| 4 | T2 start | 10 | T2 commit | 16 | T5 abort |
| 5 | T3 start | 11 | T4 bill 320,000 → 335,000 | 17 | T6 start |
| 6 | T2 ship1 320,000 → 335,000 | 12 | T5 start | 18 | T6 dock 26,000 → 24,000, **crash** |

**Redo {T2, T4}. Undo {T3, T6}.** T1 was safe before the checkpoint, and T5 was already rolled back. Final values: dock 26,000, shipment 1 fee 335,000, truck −18, bill 335,000, shipment 2 fee 185,000. If the write-ahead rule is broken, two things go wrong. If T6's page reaches the disk before its log record, nobody can undo it, and atomicity is lost. If T2 is confirmed before its log record is on disk, the fee change disappears in the crash, and durability is lost.

**Real restore.** We took a full backup with continuous log archiving, deleted all 90,002 bills by mistake, and restored a second server to the last good moment.

| | Target | Measured |
|---|---|---|
| Recovery time (RTO) | 2 minutes | 12.3 s |
| Data lost (RPO) | 5 minutes | nothing for a mistake like this. If the whole computer is lost, up to the last archived log file, at most 5 minutes |
| Full backup | none | 9.8 s |

# Part 5: Distributed design and query processing

## 5.1 Fragments and where they live

| Table | Fragmentation | Placement and reason |
|---|---|---|
| `shipments` | horizontal, by origin hub | at the origin hub, which creates and changes them |
| `dock_reservations` | horizontal, by hub of the dock | at the hub where the dock is |
| `cargo_manifests` | derived from `shipments` | with its shipment, so the usual join is local |
| `customers` | vertical: names and tiers; tax, credit and contact data | names at every hub; billing data only at Lahore, the finance office |

| Rows | Karachi | Lahore | Islamabad | Total |
|---|---:|---:|---:|---:|
| `shipments` | 45,807 | 41,999 | 22,194 | 110,000 |
| `cargo_manifests` | 37,582 | 34,373 | 18,045 | 90,000 |
| `dock_reservations` | 41,518 | 41,485 | 21,047 | 104,050 |

**Complete:** every key of the original is in a fragment. **Disjoint:** no key is in two. **Reconstruction:** the union of the horizontal fragments, and the join of the vertical ones, equal the original rows. All were checked on the real data (`part5_fragments.txt`). A query for Karachi reads only the Karachi fragment.

## 5.2 Replication and quorum

| Data | Method | N, W, R | Why |
|---|---|---|---|
| Bookings and dispatch (core) | one primary | one place decides | no double booking is possible |
| Hub fragments | logical replication between all three hubs, waiting for one other copy | 3, 2, 2 | R + W = 4 > 3: a read of two copies always meets the newest write |
| Karachi hub as a whole | streaming copy to a standby, asynchronous | 2, 1, 1 | quick takeover without slowing writes |
| Sensor packets | one MongoDB node, safe to send again | 1, 1, 1 | trucks repeat unconfirmed packets |

| Time from a Karachi write until it is visible (100 writes) | Median | 95% |
|---|---:|---:|
| Lahore | 5.7 ms | 9.1 ms |
| Islamabad | 5.2 ms | 9.0 ms |
| Karachi standby | 5.9 ms | 12.3 ms |

A local commit takes 5.5 ms and a quorum commit 14.8 ms (medians). Reading one copy gave an old value in 9 of 300 reads; reading two copies gave 0. With one hub down, quorum writes continued. All nodes share one computer, so real cities would add their network delay (`part5_replication.txt`).

## 5.3 A query over three hubs

Lahore asks: *what are the bills of all shipments that used a Lahore dock in October 2025?* **Decomposition:** bookings joined with bills, filtered by hub and month. **Localization:** only Lahore's booking fragment matters, but the bills are at all three hubs. The query becomes three joins whose results are combined.

| Strategy | Sent to Lahore or to the other hubs | Rows | Bytes | Measured here | With a 100 Mbps, 45 ms line |
|---|---|---:|---:|---:|---:|
| Ship whole | all bills of the other hubs | 55,627 | 4,484,763 | 269 ms | 673 ms |
| Semijoin | Lahore's shipment numbers out, matching bills back | 935 | 12,005 | 64 ms | 155 ms |
| Fragment and replicate | Lahore's bookings out, joined there, results back | 935 | 42,860 | 56 ms | 149 ms |

The last column is the measured time plus steps × 45 ms plus bytes ÷ 100 Mbps. **We choose the semijoin.** It sends 374 times fewer bytes than shipping whole tables. All three gave the same 310 bills (`part5_joins.txt`). PostgreSQL's foreign data wrapper also pushed a whole filtered join to Karachi by itself.

## 5.4 Committing across hubs

We ran two-phase commit between Karachi and Lahore with `PREPARE TRANSACTION` (`part5_2pc.txt`).

| Case | Outcome |
|---|---|
| Both vote yes | both store the change (86 ms) |
| Lahore votes no | neither stores it |
| Lahore loses power after voting yes | the prepared change survives and keeps its locks. Karachi already shows it and Lahore does not, until recovery reads the coordinator's log and commits |
| The coordinator dies before deciding | both hubs are blocked. With no decision in its log, the restarted coordinator aborts both |

| Method | If the coordinator fails | Fit for us |
|---|---|---|
| Two-phase commit | participants wait, holding locks | only for a rare change that two hubs must make together |
| Consensus (Raft) | a majority elects a new leader | good, but needs another product such as CockroachDB |
| Quorum | any two of three copies are enough | used for copies of the hub data |
| **Saga with an outbox (our daily method)** | the message waits in the core and is sent again | no locks between cities. Hubs lag for a moment, and a wrong step is undone by a new one |

## 5.5 Failure and partition tests

| Test | What kept working | What went wrong | Repair |
|---|---|---|---|
| Islamabad killed and the Karachi–Lahore link cut, local commits | both sides accepted their own writes | Lahore showed the old fee of 1,000 while Karachi had 2,000 | both directions equal 1.7 s after the link came back |
| The same, with quorum commits | reads | the write waited, because only 1 of 3 copies could be reached | it completed by itself after 9.6 s; nothing was lost |
| Karachi hub killed while staff were booking | 162 bookings, median 17 ms | Karachi's page said it could not be reached | nothing missing 2.1 s after it came back |
| Network of one hub cut | 77 bookings, median 18 ms | that hub's copy was old | healed in 3.2 s |
| Sync worker stopped | sensor intake and bookings | alerts waited | alert 0.6 s after the restart |

This is the choice we made in 1.2. Hub copies stay available and may be old (AP, BASE), while bookings are decided in one place and refuse conflicts (CP). Without a partition we also prefer fast local answers over waiting for copies.

## 5.6 Failover

We killed the Karachi node while it was taking writes. The failure was detected after 12.0 s, and the promoted standby accepted its first write after **14.6 s** (target 30 s). **0 of 261 confirmed writes were lost.** The copy is asynchronous: in two of our other runs one confirmed write was lost. `pg_rewind` then brought the old primary back in 10.1 s (`part5_failover.txt`, `drill_3_primary_lost.txt`). In one of many runs the rewind failed, because the promoted standby had already deleted the log file from just before the failover. The hubs now keep 256 MB of old log, and the test forces this case every time.

# Part 6: NoSQL and deployment

## 6.1 Sensor packets in MongoDB

A packet with its measurements, position and device details is one document. **Embed or reference:** we embed these parts, because they are written and read together. We refer to the truck and shipment by number, because they change on their own. Creating, reading, updating and deleting work, and the unique key refuses a packet sent twice (`part6_mongodb.txt`).

| Query | Median without and with index | Documents read |
|---|---|---|
| Medicine breaches from Karachi (aggregation) | 47 ms → 18 ms | 50,000 → 9,035 |
| Largest temperature rises of a truck (window) | 35 ms → 6 ms | 50,000 → 270 |
| Doors opened within 25 km of Karachi (location) | 50 ms; impossible without a location index | 15,191 |

Both indexes help. The first query gains less, because it still has to fetch 18% of all documents.

**Where the relational model is better:** booking a dock must check the dock, shipment, temperature zone and time overlap, and change several tables together. PostgreSQL does this with foreign keys, an exclusion constraint and one transaction. MongoDB would leave most of these checks to our program.

| Model | Where it would fit in CRLP | Our decision |
|---|---|---|
| Relational | docks, shipments, bookings, bills | used |
| Document | sensor packets, which differ by device | used |
| Key-value | the latest state of each truck | not needed: the databases answer in milliseconds |
| Column-family | many years of readings | later, if readings outgrow one MongoDB cluster |
| Graph | tracing a bad batch through trucks and docks | joins are enough for our short chains |

## 6.2 Where to deploy

| | Own servers | Cloud virtual machines | Managed databases | Distributed SQL service |
|---|---|---|---|---|
| Growing for the peak | buy for the peak, idle for the rest of the year | larger machines in minutes, we move the data | larger size in minutes, short restart | add nodes, data moves by itself |
| Availability | our own standby, power and network | our own standby, in two buildings | standby and failover included | survives a lost node by itself |
| Cost | high at the start, cheapest over years of steady use | medium | higher per hour, less staff time | highest for our small data |
| Effort | everything | databases, backups, updates | schema, queries, access | few servers, but the SQL rules must change |
| Data stays in Pakistan | yes | no AWS region there | no AWS region there | no |

**We recommend managed databases:** Amazon RDS for PostgreSQL in the UAE region, MongoDB Atlas, and containers for our Python programs. A small company cannot watch standbys and backups day and night, and that is what the service sells. We keep our SQL, so moving back to our own servers stays possible. CockroachDB has no exclusion constraint for booking slots, so our most important rule would need new code.

**Size and cost.** The load test shows the processor time that each part uses (7.2). At the 3x peak that adds up to about 3.1 cores for the API, 2.0 for the core, 1.3 for MongoDB and 0.8 for the worker. We plan to use about half of what we rent.

| Part | Normal month (730 h) | Cost | Extra for a 72 h peak | Cost |
|---|---|---:|---|---:|
| Core | db.m6g.large, two buildings | $282 | db.m6g.xlarge | $28 |
| Three hubs | db.t4g.medium | $166 | none | $0 |
| API and worker | 4 containers, 4 cores, 7 GB | $147 | 6 more cores, 12 GB | $22 |
| MongoDB, three copies | Atlas M30 | $394 | M40 | $36 |
| Disk | 100 GB core, 3 × 50 GB hubs | $49 | none | $0 |
| **Total** | | **$1,038** | | **$86** |

This is an estimate from list prices, not a quote. Atlas does not state the region of its price. Tax, network traffic, load balancer, extra backup space and Atlas disk are not included. We have not run the system on these services.

# Part 7: Integration, what-if analysis and defense

## 7.1 One shipment through every system

`part7_end_to_end.txt` follows one vaccine shipment through the API. The whole scenario took 11 s, checks included.

| Step | Where | Result |
|---|---|---|
| Staff book, reserve a dock and dispatch | API, core | one transaction each, risk score 60 |
| The hubs learn about it | outbox, worker, Karachi, Lahore | confirmed by two hubs 0.1 s after the booking, at the slowest |
| The truck reports while its cooling fails | API, MongoDB | all 120 packets stored once |
| The breach is found | worker, trigger | one critical alert, risk score 80; the core keeps 47 of the 120 readings |
| Compliance officer acts, cargo is delivered | API, core | every change recorded with the user's name |
| Final check | all | every row in the three hubs equals the core |

**Preventing spoilage.** An alert after the limit is too late for the cargo, so we added three things.

1. **Early warning.** The worker fits a line through the last 5, 7 and 10 minutes of each truck's temperature. If it would cross a limit within 45 minutes, staff get a warning. Short door openings are recognised and raise no alarm.
2. **Rescue options.** For a truck in trouble, `fn_rescue_options` lists free docks and spare trucks that suit the cargo, with the travel time, and says which are in time. Staff choose one, and the normal booking rules still apply.
3. **Compliance record.** One printable page per shipment with its chart, warnings, decisions and full history.

| 200 simulated trips per cargo | Cooling failures warned in time | Lead time, shortest / median / longest | False alarms in 400 other trips |
|---|---:|---:|---:|
| Medicine | 200 of 200 | 22 / 25 / 28 min | 0 |
| Vaccine | 200 of 200 | 27 / 30 / 33 min | 0 |
| Dairy and meat | 200 of 200 | 13 / 15 / 18 min | 0 |
| Citrus and mango | 200 of 200 | 22 / 25 / 28 min | 0 |

We tuned the rules on one set of simulated trips and measured them on another (`spoilage.txt`). Real trucks will be less regular. In the rescue test, a vaccine load worth 4.8 million rupees was warned about in minute 44, moved to a spare truck 23 minutes away and delivered without a breach. Without the move it would have passed −15 °C in minute 74.

![Figure 5. Temperature of the rescued shipment, from its compliance record. The dashed lines are the limits.](../07_Evidence_Appendix/rescued_shipment.svg)

### The web app

One web app serves ten kinds of users with 21 pages. Each role sees only its own pages, and the API checks the role again on every request. The pages decide nothing themselves: they call the procedures of Part 2 and show the database's own message when it refuses something.

| User | Pages | Database feature that it shows |
|---|---|---|
| Visitor | home, quote, track | price function; only harmless columns are public |
| Customer | shipments, book, live shipment, invoices and claims | row-level security, credit check, two databases on one page |
| Driver, on a phone | my trip, on the road, deliver | status rules, one transaction for the delivery and its signature |
| Dispatcher | dispatch board, live operations | matching trucks, early warning, rescue options |
| Hub staff | gate and docks | exclusion constraint: two users, same slot |
| Quality, fleet, finance | breach cases, trucks, bills | triggers, audit trail, credit |
| Hub manager, executive | hub performance, overview, routes | views, materialized view, fragments |
| IT administrator | system status, database lab | replication delay, plans, isolation levels, deadlock |

<figure class="two"><img src="../07_Evidence_Appendix/screenshots/web_warning.png" alt=""><img src="../07_Evidence_Appendix/screenshots/web_driver_warning.png" alt=""><figcaption>Figure 6. The same warning on the dispatcher's laptop and on the driver's phone. The cargo is still within its limits.</figcaption></figure>

`web_app.txt` is a test in a real browser. All 67 checks pass: the whole story from booking to the value saved, five rounds of two users on one slot with exactly one booking each, every role on a laptop and on a phone, errors in plain words, and the lab. In the story the warning appeared 15 s after the truck left, before the limit was reached. A stopped hub was shown as down after 4.4 s.

**Safe by design.** The database lab runs only fixed experiments, and those that write use a small database of their own. The web app has no access to Docker and does not know the password of the database owner.

## 7.2 What if

### Load rises to the 3x peak

We ran all eight operations together at four levels, 30 s each. The load generator and every database share one laptop with 4 cores. Times include waiting in the queue.

| Operation | Target | 1/10 of peak: 82 of 82 requests/s | Half a normal day: 137 of 137 requests/s | Normal day: 273 of 273 requests/s | 3x peak: 277 of 820 requests/s |
|---|---:|---:|---:|---:|---:|
| OP1 reserve dock | 80 ms | 32 ms | 33 ms | **325 ms** | **56.1 s** |
| OP2 dispatch | 100 ms | 38 ms | 39 ms | **322 ms** | **56.2 s** |
| OP3 readings x25 | 50 ms | 11 ms | 13 ms | **194 ms** | **55.9 s** |
| OP4 free docks | 30 ms | 14 ms | 14 ms | **286 ms** | **55.9 s** |
| OP5 compliance record | 150 ms | 47 ms | 36 ms | **454 ms** | **56.4 s** |
| OP6 breach alert | 200 ms | 101 ms | 101 ms | 194 ms | **2.0 s** |
| OP7 cross-hub list | 500 ms | 35 ms | 32 ms | **291 ms** | **56.2 s** |
| OP8 dashboard | 3.0 s | 5 ms | 6 ms | 62 ms | **42.2 s** |

Each value is the time that 95% of requests stayed under, as the middle of 3 runs (`logs/load_runs`). Bold means that the target was missed in at least one run.

**One laptop is fast enough for a tenth of the peak and for half of a normal day, in all 3 runs.** **A normal day is at its limit:** it reached 272 to 273 of the 273 requests a second, but too slowly. At the 3x peak it does a third of the work and requests wait up to a minute. In every run no request failed, no dock was booked twice and every accepted reading was stored.

**What breaks first: processor time.** The containers used 1.6 of 4 cores at half of a normal day, 3.0 on a normal day and 3.5 at the peak, while the laptop's other programs needed some too. The API uses the most (1.3 cores), then the core database (0.7). **Cheapest fix:** run more API containers on another computer, because they keep no data. In the plan of 6.2 the whole peak costs $86 more for 72 hours. We have not measured this on a larger computer.

**What the test taught us.** In four earlier runs the API had only 512 MB of memory. The requests waiting at the peak filled it, the results were uneven, and two of the four runs fell below 90% of the normal rate. It now has 1 GB. After we added the web app, two of three runs again fell below 90% (`before_fix_run_*.txt`). Both API versions, run in turn, were slow on the laptop at that time (`api_comparison.txt`), and the new one used 3 to 15% more processor time. Certificates now hold their database connection for a shorter time, but these runs varied too much to prove that this helped. A real service should also refuse requests early instead of letting them wait a minute; ours does not do that yet.

### A site fails during the peak

**A hub fails.** Bookings go on, because the core decides them: staff made 162 bookings while Karachi was dead. Karachi's own pages return when its standby takes over, after 14.6 s. We lost 0 of 261 confirmed writes. In two other runs one write was missing. The core still has every row.

**The core fails.** This is our weakest point. Bookings stop, and staff see a clear message. Sensor packets are still accepted, hub copies can still be read, and breaches are found when the core returns (`services.txt`). Restoring a copy of the core from its backup took 9.7 s, plus the time to notice. If its disk is lost, up to 5 minutes of changes are gone. The first thing to buy is a standby for the core, which the plan in 6.2 includes.

**MongoDB fails.** Here it is a single node without a backup. Raw packets could be lost, but the breaches are already in the core. The plan in 6.2 has three copies.

### The budget is cut by 30%

From the $1,038 a month of 6.2 we would cut:

| Cut | Saved a month | Risk |
|---|---:|---|
| MongoDB from M30 to M20 | $248 | slower sensor intake; rent the larger size for the 72 h peak |
| API and worker from 4 to 2.5 cores | $53 | less reserve; a sudden rush makes staff wait |
| Half the disk space | $24 | old readings must move to cheap file storage |
| **Total** | **$326 (31%)** | |

**We would not cut** the core's standby or its backups. Every booking depends on them, and one lost vaccine load costs more than years of that saving.

### A regulator requires one region's data to stay there

Say Karachi's data must stay in Sindh. The fragments already follow the region, so no table changes. Four things do:

- Lahore and Islamabad stop copying Karachi's fragment. The second and third copies move to two nodes inside Sindh, so the quorum still works. National questions then use the join pushed down to Karachi (5.3), which returns totals or only the needed rows.
- The core database holds every region's rows today. Karachi's part, its sensor documents and its backups must move to a server in Sindh, and OP7 and OP8 must ask that server.
- Billing data of Karachi's customers moves from Lahore to Karachi.
- The cloud plan in 6.2 is not allowed for this data, because AWS has no region in Pakistan. This region needs a local data centre.

The price is fewer places to survive a disaster, and slower national reports.

## 7.3 Assumptions, limits and lessons

| Assumption | Evidence or risk |
|---|---|
| A warming truck keeps warming at a similar rate | holds for our simulated failures. The estimated time left was wrong by −10.9 to +20.4 minutes at the warning. Real sensor data is needed to confirm it |
| Each packet has a truck, time and sequence number | every duplicate was refused. Two devices with the same truck number would break it |
| Cities are 45 ms apart on a 100 Mbps line | assumed for 5.3, not measured. A slower line favours the semijoin more |
| Trucks drive at 60 km/h on roads 1.3 times the straight line | used for rescue times. Traffic or closed roads make an option late |
| The busiest 1% of trucks keep 40% of the readings | true in our seed data. If it changes, hash partitions become more even, but our indexes still work |

**Limits.** All sites run on one computer, so the delays between cities are calculated, not measured. Trucks are simulated. Drivers, prices and the demo users are sample data, marked as such in the SQL file. A demo truck drives in fast motion, so its sensor times are set back to make the trip end now. In the web app a customer's bill is a list entry, not a tax invoice, and payments are typed in by finance, not received from a bank.

**Lessons learned**

- A correct index does not repair a wrong query. Q3 needed a rewrite, and Q5 needed both.
- An index that still has to fetch a fifth of the data helps little (6.1). In one earlier run it was even slower, so we measure more than once.
- Synchronous replication in both directions can deadlock across servers, where no server sees it.
- Saving a message in the same transaction as the change made crashes harmless. We killed the worker five times in one stream and lost nothing.
- Repeat the failure tests. Three faults appeared only in some runs: a hub link that stayed down for three minutes, an API that refused staff for seconds after the core was back (now 0.2 to 2.6 s), and a rewind without its log file (5.6). Each is fixed and has a test or a watcher. A fourth is open: once, a hub copy could not be read while the core was down. It did not happen again in 2,148 requests during two outages, and the API now records the reason.
- Our first forecast gave false warnings for dairy, whose range is narrow. Testing on fresh trips showed it, and checking three time windows fixed it.

# AI and sources declaration

AI tools were partially used for understanding concepts and for development support. The measured results come from our own runs, and their output is in `07_Evidence_Appendix`.

Sources: PostgreSQL 17 documentation; MongoDB 8.0 manual; M. Kleppmann, *Designing Data-Intensive Applications*; prices from the AWS price list (18 December 2026) and the MongoDB Atlas price page. Links are in `SOURCES_DECLARATION.md`.
