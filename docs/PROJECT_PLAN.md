# CRLP Project Plan

**Goal:** turn the CRLP database project into a working cold-chain logistics system that runs on any machine with Docker, through one web app, while meeting every requirement in the course brief.

**Rule:** a phase is finished only when every item in its "Done when" list has been run and passed. The next phase does not start before that.

---

## 1. The real-world problem

Vaccines, medicines and fresh produce spoil in transit because:

1. dock slots are double-booked, so cargo waits outside cold storage;
2. temperature problems are noticed after the cargo is already damaged;
3. when a truck fails, nobody knows which nearby cold dock or spare truck can save the load;
4. hubs lose sight of shipments when a site or network link fails.

The finished system must handle this story from start to end:

> A vaccine shipment is booked, given a cold dock and dispatched in a refrigerated truck. On the road its temperature starts rising. The system warns staff **before** the limit is crossed, recommends a dock or replacement truck that can take the load, records the decision, and produces a compliance record on delivery.

## 2. What was missing at the start

| Area | Current state |
|---|---|
| Portability | Paths fixed to one PC; Windows-only tools |
| Shipment life cycle | Booking and dispatch exist; there is no procedure for arrival, delivery or cancellation |
| Trucks | Set to `IN_TRANSIT` on dispatch and never released by the system |
| Alerts | Created by trigger; no procedure to acknowledge or resolve them |
| Duplicate readings | Detected only by a flag already present on the incoming reading, not by the system |
| Core database | Written for SQL Server, which needs licence acceptance and does not run natively on Apple Silicon |
| Data sync | A one-time test script moves one shipment; there is no continuous service |
| User interface | None |
| Course brief | Open gaps in 3.3, 5.2, 5.3, 5.5, screenshots and README |

## 3. Target design

Two database systems, within the brief's limit of three. PostgreSQL replaces SQL Server as the relational core, and also runs the three hub nodes. No message broker or cache is added.

```mermaid
flowchart LR
    UI["Web app"] --> API["API service"]
    SIM["Truck sensor simulator"] --> API
    API -->|"bookings, dispatch, alerts"| SQL["Core PostgreSQL: system of record"]
    API -->|"sensor readings"| MON["MongoDB: telemetry"]
    MON --> W["Sync worker"]
    W -->|"confirmed breaches"| SQL
    SQL -->|"outbox table"| W
    W -->|"hub data"| PG["Hub PostgreSQL: KHI, LHR, ISB + standby"]
    API -->|"hub and cross-hub views"| PG
```

| Choice | Decision | Reason |
|---|---|---|
| Packaging | Docker Compose | One command; only Docker is needed on the host |
| API | Python with FastAPI, plain SQL | The team already uses Python, and the SQL stays visible for the viva |
| Web app | React, built into static files | Live screens without needing Node on the host |
| Relational core | PostgreSQL 17 | Free, small, runs natively on Intel, AMD and ARM; same skills as the hub nodes |
| Core to hub sync | Outbox table written in the same transaction | No update is lost if a hub is offline |
| Map | Bundled with the app | Works without internet during the demo |

**What the PostgreSQL change affects**

- All T-SQL is converted: schema, queries, views, functions, procedures, triggers and experiments.
- All Part 2, 3 and 4 measurements must be taken again.
- **3.5 gets stronger:** PostgreSQL has real hash indexes to compare with B-trees.
- **Double-booking gets stronger:** an exclusion constraint blocks any overlapping dock slot, not only an identical start time.
- **4.3 changes:** PostgreSQL never allows dirty reads, so the test will show it preventing one. Lost update, non-repeatable read and phantom can still be demonstrated.
- **Reports use materialized views**, which are refreshed on a schedule. That makes them eventually consistent.
- The approved proposal names SQL Server, so the instructor should be told about the change.

**Limits:** plan for 8 GB RAM minimum. The first start needs internet to download images.

---

## Phase 1: Clean-up and safe baseline

- Put the project under Git, ignoring database files, binaries and generated data.
- Reduce the sources declaration to the short agreed statement, and remove other mentions from code and documents.
- Remove personal paths and usernames.
- Correct the known report errors: the two score totals (4.30 and 3.75), the "<1%" sync claim (2.46%), and indexed views described as eventually consistent.
- Rewrite report sections 2.2 and 2.3, which described queries, a view and a function that are not in the SQL files.

**Done when**
- [x] The original state is saved as the first commit.
- [x] A search finds no personal paths, and no mentions outside the declaration.
- [x] The corrected figures match in every document.

## Phase 2: Docker foundation

- Compose file with the core PostgreSQL database, three hub nodes, one standby and MongoDB, with health checks and memory limits.
- Convert the schema to PostgreSQL.
- Set-up container that creates the schemas, generates the Seed-9 data and loads it.
- Settings and passwords in an `.env` file, with a safe example file.
- Short start, stop, reset and test commands for Windows, macOS and Linux.

**Done when**
- [x] One command takes an empty machine state to a fully loaded system.
- [x] Row counts equal 657,574 relational rows and 50,000 documents.
- [x] Skew is about 40% and messy data at least 5%.
- [x] Restarting keeps the data; resetting rebuilds it.
- [x] Total set-up time is measured and under 30 minutes.

## Phase 3: Course tasks in Docker, with gaps closed

- Convert the queries, views, functions, procedures, triggers and experiments to PostgreSQL.
- Port the tests for Parts 2 to 7 so they run in containers.
- **3.3:** draw relational algebra trees for two queries.
- **4.4:** capture the full deadlock report.
- **4.5:** point-in-time recovery from a base backup and archived log files.
- **5.2:** implement real quorum writes for dock reservations (N=3, W=2).
- **5.3:** run all three join strategies, including a true ship-whole.
- **5.5:** cut the actual container network between two sites.
- **3.6:** measure the refresh cost of the materialized view, since it is recommended in place of the rejected wide indexes.
- Update the report text and diagrams from SQL Server to PostgreSQL.
- **1.5:** make the architecture diagrams match reality. They show every hub replicating to every other hub, but only Karachi publishes today.

**Done when**
- [x] Every Part 2 to 7 test passes from one command.
- [x] New logs are saved for every test.
- [x] Each numbered task in the brief has a matching script and log.

## Phase 4: Complete the business logic

- Procedures for shipment creation, dock check-in, delivery, cancellation, and alert acknowledgement and resolution.
- Release the truck and dock when a shipment ends.
- Reject invalid status changes, such as delivering a shipment that was never dispatched.
- Detect duplicate readings by truck, time and packet number.
- Add the outbox table, user roles, and an audit record for every status change.

**Done when**
- [x] A shipment can go from booking to delivery, and to cancellation, using procedures only.
- [x] Each procedure has passing success and failure tests.
- [x] Sending the same reading twice creates one record and at most one alert.

## Phase 5: API and live data pipeline

- API for shipments, docks, trucks, telemetry, alerts, reports and system health, with login and roles.
- Truck simulator with normal, late, duplicate, door-open and cooling-failure behaviour.
- Continuous worker: MongoDB to the core database for breaches, and the core outbox to the hub nodes.

**Done when**
- [x] A simulated breach appears as an alert in the core database with no manual step, and the delay is measured.
- [x] Stopping the worker or a hub and restarting it loses and duplicates nothing.
- [x] API tests pass, including two users competing for the same dock slot.

## Phase 6: Web app

The first list of eight staff screens was replaced by 21 pages, one set for each kind of user.

| User | Pages |
|---|---|
| Everyone | Home, quote, track |
| Customer | My shipments, book, live shipment, invoices and claims |
| Driver (phone) | My trip and truck check, on the road, deliver with signature |
| Dispatcher | Dispatch board, live operations with warnings and rescue options |
| Hub staff | Gate and docks, with "Two users, same slot" |
| Quality officer | Breach cases |
| Fleet manager | Trucks |
| Finance | Bills, payments, credit and claims |
| Hub manager | Hub performance |
| Executive | Company overview, routes and top customers |
| IT administrator | System status and demo controls, database lab |

This needed twelve more tables (drivers, trips, truck checks, deliveries, claims, payments and others), six more roles, and row-level security, so that PostgreSQL itself keeps the customers apart.

**Done when**
- [x] The full shipment story can be completed using only the browser.
- [x] Every screen shows live database data, with no placeholder values.
- [x] Errors, such as a taken slot, are shown in plain language.
- [x] Screens work on a laptop and a phone.
- [x] The same slot is booked by two users at once: exactly one booking, every time.
- [x] A stopped hub appears on the status page within 10 seconds.
- [x] Browser tests cover the story, every role and the main errors.

## Phase 7: Preventing spoilage

- **Early warning:** use the temperature trend to estimate minutes until the limit is crossed.
- **Fewer false alarms:** separate a brief door opening from a sustained rise.
- **Rescue options:** rank compatible free docks and spare trucks by temperature range, capacity and distance.
- **Compliance record:** printable temperature history and actions for each shipment.
- **Value at risk:** PKR value of cargo under alert and of cargo saved by early action.

These are clear, explainable rules, so the team can defend them in the viva.

**Done when**
- [x] In a simulated cooling failure, the warning appears before the breach, and the lead time is measured.
- [x] A normal door opening raises no critical alert.
- [x] Every recommended dock or truck passes the same checks as a real booking.

## Phase 8: Full system testing

- Automated end-to-end test of the whole shipment story.
- Load test at normal and 3x peak, reporting the rates actually reached.
- Failure drills: hub stopped, network cut, primary lost, worker stopped, database restored.
- Installation on a second computer that has never had the project.

**Done when**
- [x] The end-to-end test passes three times in a row from a clean reset.
- [x] Each failure drill has a log and a real screenshot.
- [ ] A teammate sets it up using only the README in under 30 minutes.

## Phase 9: Report, submission and viva

- Replace all report figures with results from the Docker runs.
- Add the team names and enrolment numbers; keep the report within 18 pages.
- Build a small submission ZIP without binaries or database files.
- Prepare a demo script and viva questions covering every part for each member.

**Done when**
- [x] Every number in the report traces to a saved log.
- [x] Every deliverable in the brief is ticked off.
- [x] The ZIP is extracted and run successfully.
- [ ] Each member has practised the live commands.

---

## If time runs short

1. **Required by the brief:** Phases 1, 2, 3 and 9.
2. **Makes it a real working system:** Phases 4, 5 and 6.
3. **Makes it stand out:** Phase 7. Keep early warning and rescue options first.

Phase 8 is never skipped; it shrinks to cover whatever has been built.

## Progress

| Phase | Status |
|---|---|
| 1. Clean-up and baseline | Done |
| 2. Docker foundation | Done |
| 3. Course tasks in Docker | Done |
| 4. Business logic | Done |
| 5. API and pipeline | Done |
| 6. Web app | Done |
| 7. Preventing spoilage | Done |
| 8. Full testing | Done, except the installation by a teammate on a second computer |
| 9. Report and viva | Done, except names and enrolment numbers, and practice by each member |
