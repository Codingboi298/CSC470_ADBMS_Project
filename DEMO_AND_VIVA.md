# Demo script and viva preparation

Every member should run each command below at least once and be able to explain the answer without this page.

## Before the demo

1. Plug in the laptop and start Docker.
2. Run `.\crlp start`, then `.\crlp verify`. It must end with `ALL CHECKS PASSED`.
3. Open http://localhost:8000/docs and two PowerShell windows in the project folder. In both windows run:

```powershell
docker compose exec core_db psql -U postgres crlp_core
```

## Ten-minute demo

| Minute | Show | Say |
|---|---|---|
| 0 to 1 | Figure 1 of the report | Cargo spoils because staff learn about it too late. We warn them in time, and the databases must stay correct when things fail |
| 1 to 2 | `.\crlp status` and `.\crlp verify` | Three hubs, a standby, the core and MongoDB are running; the data matches the brief |
| 2 to 5 | `.\crlp test story` | One vaccine load: booked, warned, moved to a spare truck, delivered, and the record for the auditor |
| 5 to 6 | the overlapping booking below | The database itself refuses a double booking, whoever asks |
| 6 to 7 | the deadlock below | Two sessions wait for each other, and PostgreSQL ends one |
| 7 to 9 | `.\crlp test drills 3` | Karachi dies under load, and its standby takes over |
| 9 to 10 | the load table in 7.2 of the report | What one laptop carries, what breaks first, and what we would pay for |

Running a test replaces its log in `07_Evidence_Appendix/logs`. To bring back the submitted logs, copy them from the ZIP again.

## Live commands

Commands marked A and B go into the two SQL windows.

**Part 2: the database refuses a double booking.** The second booking overlaps the first and fails with "already booked for part of that time". `\gset` keeps the new shipment number for the next lines. Nothing is kept.

```sql
BEGIN;
CALL sp_create_shipment(1, 1, 2, 'PHARMA', 2, 8, 500, 2000000, 180000, now() + interval '3 days') \gset
CALL sp_reserve_dock_slot(1, :p_shipment_id, '2030-01-01 08:00+00', '2030-01-01 10:00+00');
CALL sp_reserve_dock_slot(1, :p_shipment_id, '2030-01-01 09:00+00', '2030-01-01 11:00+00');
ROLLBACK;
```

**Part 3: the same question written in two ways.** The first hides the time column in a function, so the index finds only the truck: 3,709 readings are fetched and 3,689 thrown away. The second fetches only the 20 it needs.

```sql
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM coldchain_telemetry_logs WHERE reefer_id = 5 AND (recorded_at_utc AT TIME ZONE 'UTC')::date = '2026-10-05';
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM coldchain_telemetry_logs WHERE reefer_id = 5 AND recorded_at_utc >= '2026-10-05 00:00+00' AND recorded_at_utc < '2026-10-06 00:00+00';
```

**Part 4: deadlock.** Run the four lines in order. After about one second one window reports `deadlock detected`. End with `ROLLBACK;` in both.

```sql
BEGIN; UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 1;   -- A
BEGIN; UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 2;   -- B
UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 2;          -- A
UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = 1;          -- B
```

The isolation problems are written step by step in `05_Transactions_and_Recovery/concurrency_isolation.sql`.

**Part 5: fragments and replication.** The first command shows the fragments that Lahore holds. The second shows who copies from Karachi.

```powershell
docker compose exec pg_lhr psql -U postgres crlp_lhr -c "SELECT (SELECT count(*) FROM shipments_lhr) AS own, (SELECT count(*) FROM shipments_khi) AS copy_of_karachi, (SELECT count(*) FROM shipments_isb) AS copy_of_islamabad"
```

```powershell
docker compose exec pg_khi psql -U postgres crlp_khi -c "SELECT application_name, state, sync_state, replay_lag FROM pg_stat_replication"
```

**Part 6: MongoDB.** Run `.\crlp test 6`.

**Part 7: a truck whose cooling fails.** Book and dispatch a medicine shipment in the API page, then run this with its numbers and watch `GET /warnings` and `GET /alerts`:

```powershell
.\crlp simulate cooling-failure --shipment SHIPMENT_ID --truck TRUCK_ID
```

## Likely questions

**Part 1**

- *Why not Cassandra?* Booking a dock changes several tables and must refuse a conflict. Cassandra has no such transactions and no joins.
- *Is your system CP or AP?* Bookings are CP: one place decides. Hub copies and sensor intake are AP: they keep working and may be old.
- *Why PostgreSQL and not SQL Server, as in the proposal?* It runs in containers on any computer, and the core and hubs use the same SQL.

**Part 2**

- *Where is the schema denormalized?* `dock_reservations.hub_id`, protected by a two-column foreign key, and `shipments.breach_count`, kept by the alert trigger.
- *Why an exclusion constraint and not a unique index?* A unique index refuses only equal times. Two bookings from 8 to 10 and 9 to 11 are different but overlap.
- *Why a trigger for alerts?* Whatever program stores a bad reading, the alert is written in the same transaction.

**Part 3**

- *Why did the index alone not help Q3?* The average was recalculated for each shipment. Only a rewrite removes that work.
- *What makes a predicate usable by an index?* The column must stand alone. A function around it hides it.
- *How did you estimate the height of the tree?* Entry size gives entries per page, that gives the number of leaf pages, and the fan-out gives the levels above: 3 in total.
- *Why reject an index that makes the report faster?* It costs time on each of 30,000 inserted readings per report and saves less than that.

**Part 4**

- *Why is schedule B not serializable?* T1 must come before T2 and T2 before T1, so the graph has a cycle. It is a lost update.
- *Why can you not show a dirty read?* PostgreSQL keeps several versions of a row and shows only committed ones, even at READ UNCOMMITTED.
- *What does SERIALIZABLE prevent that REPEATABLE READ does not?* Write skew: both managers close a different dock after checking that one stays open.
- *What are redo and undo in your log?* Redo T2 and T4, which committed after the checkpoint. Undo T3 and T6, which did not commit.
- *How does the restore know where to stop?* It starts from the backup, replays the archived log and stops at the time we choose.

**Part 5**

- *Why does R + W > N matter?* With 2 + 2 > 3, every read set shares at least one copy with every write set, so it meets the newest version.
- *Why is the semijoin best?* It sends only shipment numbers out and only matching bills back.
- *What happens if the coordinator dies in two-phase commit?* Nodes that voted yes keep their locks and wait. That is why we use an outbox for daily work.
- *Can the failover lose data?* Yes, the last moments, because the standby copies asynchronously. The core still has those rows.
- *How does the old Karachi server come back?* `pg_rewind` removes what the two servers no longer share, and then one follows the other. It needs the log from before the split, so `wal_keep_size` is set.
- *What happened when you cut the network?* Both sides kept working and Lahore read an old value. After the repair they were equal again.

**Part 6**

- *Why MongoDB for readings?* A packet is written and read as one document, and devices send different details.
- *When is the relational model better?* For bookings: several checks and changes must succeed together.

**Part 7**

- *How does the early warning work?* It fits a line through the last 5, 7 and 10 minutes and warns if the line reaches a limit within 45 minutes.
- *How do you know that it works?* We tuned it on one set of simulated trips and tested it on another. Real trucks still have to confirm it.
- *What breaks first at three times the load?* Processor time. See the table in 7.2 and be ready to explain it.
- *What is not finished?* The screens for staff, and everything runs on one computer, so delays between cities are calculated.

**AI use**

- *What did you use AI for?* Answer truthfully, in line with `SOURCES_DECLARATION.md`, and show that you can explain and run the part you are asked about.

## Before you submit

- [ ] Names and enrolment numbers are in `CRLP_Group9_Final_Report.md`, and the PDF was built again with `python build_report.py`.
- [ ] The instructor knows that PostgreSQL replaced SQL Server.
- [ ] Every member agrees that the declaration is accurate.
- [ ] Someone else started the project on a second computer, using only the README.
- [ ] The ZIP was made again after the last change: commit, then run the command below.

```powershell
git archive --format=zip -o CRLP_Group9_Submission.zip HEAD
```
