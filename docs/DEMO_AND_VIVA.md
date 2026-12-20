# Demo script and viva preparation

Every member should run each command below at least once and be able to explain the answer without this page.

## Before the demo

1. Plug in the laptop, start Docker, and close other heavy programs.
2. Run `.\crlp start`, then `.\crlp verify`. It must end with `ALL CHECKS PASSED`.
3. Open http://localhost:8000 in **seven browser tabs**. In each tab press **Sign in**, choose one sample user and type the password (`APP_PASSWORD` in `.env`): `customer`, `hub`, `dispatcher`, `driver`, `compliance`, `executive`, `admin`. Each tab keeps its own user. The browser can hide the password, so nobody reads it from the projector.
4. Make the driver's window as narrow as a phone.
5. In the `admin` tab, under **System and demo**, check that the next trip is "The cooling fails" and the speed is "Normal". Press **Finish demo** if an older demo is open.
6. Open one PowerShell window in the project folder for minute 7.

## Ten-minute demo in the browser

| Minute | Tab | Do | Say |
|---|---|---|---|
| 0 to 1 | (no sign-in) | Show the home page and a price under **Quote** | Cargo spoils because people learn about it too late. We warn them in time, and the data must stay correct when things fail |
| 1 to 2 | `customer` | **Book a shipment**: vaccines, 5,000 kg, Karachi to Lahore, value 4,000,000. Press **Book this shipment** | One procedure checks price, temperature range and credit limit. This customer cannot read any other customer's rows, because PostgreSQL filters them |
| 2 to 3 | `hub` | Find the new load, press **Give a dock**, book the first one and **Check in** | Only docks that suit the cargo are offered |
| | `hub` | Scroll down to **Two users, same slot** and press **Let both book now** | Two real sessions ask for the same hour. The exclusion constraint lets exactly one through, every time |
| 3 to 4 | `dispatcher` | **Dispatch board**: press **Plan**, then **Assign truck and driver** | Only free trucks that hold the temperature and the weight are offered |
| | `driver` | Tick the three checks, press **All good** and **Start the trip** | The truck cannot leave before the check. The status rules are rows in a table, and a trigger enforces them |
| 4 to 6 | `dispatcher` | **Live operations**: wait about 20 seconds for the warning. Show the minutes left and press **Move the load** beside a spare truck | The cargo is still within its limits. The readings are in MongoDB, the worker sees the trend, and PostgreSQL ranks docks and trucks that can be reached |
| | `driver` | Open **3. Deliver**, enter a name, sign, and press **Confirm the delivery** | The delivery, the signature and the freed truck are one transaction |
| 6 to 7 | `customer` | Open the shipment, then **Open the certificate** | Every temperature, warning and decision on one page |
| | `executive` | **Company overview**: the load is listed as saved, with its value | The monthly figures come from a stored summary that is refreshed every 5 minutes |
| 7 to 8 | `admin` | Run `docker stop crlp-pg_lhr-1` in PowerShell and watch **System and demo**. Then run `docker start crlp-pg_lhr-1` | The hub is gone within seconds, the work goes on, its changes wait and are delivered when it returns |
| 8 to 10 | `admin` | **Database lab**: Part 3 **Measure both now**, then Part 4 **Deadlock** and its cure | An index and a rewrite, measured now. Two sessions wait for each other, and PostgreSQL ends one |

Afterwards press **Finish demo** in the `admin` tab. It closes all open demo shipments through the normal procedures.

**If there is time for a breach:** press **Start a trip now** in the `admin` tab, wait for "Paused at the warning", and press **Drive on, nobody acts**. The case appears in the `compliance` tab, where the cargo is released or rejected with a reason.

**If something goes wrong:** every page shows the message of the database. The trip waits at the warning until someone acts, so there is no hurry. If the browser cannot be used, `.\crlp test story` shows the same story in the terminal.

Running a test replaces its log in `07_Evidence_Appendix/logs`. To bring back the submitted logs, copy them from the ZIP again.

## Live commands

These show the same things without the web app. Open two PowerShell windows in the project folder, and run this in both:

```powershell
docker compose exec core_db psql -U postgres crlp_core
```

Commands marked A and B go into the two windows.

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

**Part 7: a truck whose cooling fails.** Use the demo above, or run `.\crlp test story`.

## Likely questions

**Part 1**

- *Why not Cassandra?* Booking a dock changes several tables and must refuse a conflict. Cassandra has no such transactions and no joins.
- *Is your system CP or AP?* Bookings are CP: one place decides. Hub copies and sensor intake are AP: they keep working and may be old.
- *Why PostgreSQL and not SQL Server, as in the proposal?* It runs in containers on any computer, and the core and hubs use the same SQL.

**Part 2**

- *Where is the schema denormalized?* `dock_reservations.hub_id`, protected by a two-column foreign key, and `shipments.breach_count`, kept by the alert trigger.
- *Why an exclusion constraint and not a unique index?* A unique index refuses only equal times. Two bookings from 8 to 10 and 9 to 11 are different but overlap.
- *How do you keep customers apart?* Row-level security. The API switches to a database role that sees only the rows of one customer, so a forgotten `WHERE` in our code shows nothing extra.
- *Why does a payment not change the bill?* The hubs hold copies of the bills. A payment is a row of its own, so the copies stay equal.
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
- *Can the web app break a rule?* No. It calls the same procedures as every other program, and its database user cannot change a table directly.
- *Is the web app simulated?* The pages and the data are real. The trucks, drivers and prices are made up. A demo truck drives in fast motion, and its sensor times are set back so that the trip ends now.
- *How does the status page know that a hub is down?* The API asks each database when the page refreshes. It has no access to Docker.
- *What is not finished?* Real sensors, and several computers: everything runs on one, so delays between cities are calculated.

**AI use**

- *What did you use AI for?* Answer truthfully, in line with `SOURCES_DECLARATION.md`, and show that you can explain and run the part you are asked about.

## Before you submit

- [x] Names and enrolment numbers are in `docs/CRLP_Group9_Final_Report.md`, and the PDF was built again with `python docs/build_report.py`.
- [ ] The instructor knows that PostgreSQL replaced SQL Server.
- [ ] Every member agrees that the declaration is accurate.
- [ ] Someone else started the project on a second computer, using only the README.
- [ ] The ZIP was made again after the last change: commit, then run the command below.

```powershell
git archive --format=zip -o CRLP_Group9_Submission.zip HEAD
```
