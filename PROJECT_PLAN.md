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

## 2. What is missing today

| Area | Current state |
|---|---|
| Portability | Paths fixed to one PC; Windows-only tools |
| Shipment life cycle | Booking and dispatch exist; there is no procedure for arrival, delivery or cancellation |
| Trucks | Set to `IN_TRANSIT` on dispatch and never released by the system |
| Alerts | Created by trigger; no procedure to acknowledge or resolve them |
| Duplicate readings | Detected only by a flag already present on the incoming reading, not by the system |
| Data sync | A one-time test script moves one shipment; there is no continuous service |
| User interface | None |
| Course brief | Open gaps in 3.3, 5.2, 5.3, 5.5, screenshots and README |

## 3. Target design

Three database systems, which is the maximum the brief allows. No message broker or cache is added.

```mermaid
flowchart LR
    UI["Web app"] --> API["API service"]
    SIM["Truck sensor simulator"] --> API
    API -->|"bookings, dispatch, alerts"| SQL["SQL Server: system of record"]
    API -->|"sensor readings"| MON["MongoDB: telemetry"]
    MON --> W["Sync worker"]
    W -->|"confirmed breaches"| SQL
    SQL -->|"outbox table"| W
    W -->|"hub data"| PG["PostgreSQL: KHI, LHR, ISB + standby"]
    API -->|"hub and cross-hub views"| PG
```

| Choice | Decision | Reason |
|---|---|---|
| Packaging | Docker Compose | One command; only Docker is needed on the host |
| API | Python with FastAPI, plain SQL | The team already uses Python, and the SQL stays visible for the viva |
| Web app | React, built into static files | Live screens without needing Node on the host |
| SQL Server to PostgreSQL sync | Outbox table written in the same transaction | No update is lost if a hub is offline |
| Map | Bundled with the app | Works without internet during the demo |

**Limits:** the SQL Server image is built for Intel/AMD processors, so Apple Silicon Macs need emulation. Plan for 8 GB RAM minimum, 16 GB recommended. The first start needs internet to download images.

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

- Compose file with SQL Server, three PostgreSQL nodes, one standby and MongoDB, with health checks and memory limits.
- Set-up container that creates the schemas, generates the Seed-9 data and loads it.
- Settings and passwords in an `.env` file, with a safe example file.
- Short start, stop, reset and test commands for Windows, macOS and Linux.

**Done when**
- [ ] One command takes an empty machine state to a fully loaded system.
- [ ] Row counts equal 657,574 relational rows and 50,000 documents.
- [ ] Skew is about 40% and messy data at least 5%.
- [ ] Restarting keeps the data; resetting rebuilds it.
- [ ] Total set-up time is measured and under 30 minutes.

## Phase 3: Course tasks in Docker, with gaps closed

- Port the tests for Parts 2 to 7 so they run in containers.
- **3.3:** draw relational algebra trees for two queries.
- **4.4:** capture the full deadlock report.
- **5.2:** add dock reservations to the hub nodes and implement real quorum writes (N=3, W=2).
- **5.3:** run all three join strategies, including a true ship-whole.
- **5.5:** cut the actual container network between two sites.
- **3.6:** measure the insert cost of the indexed view, since it is recommended in place of the rejected wide indexes.
- **1.5:** make the architecture diagrams match reality. They show every hub replicating to every other hub, but only Karachi publishes today.

**Done when**
- [ ] Every Part 2 to 7 test passes from one command.
- [ ] New logs are saved for every test.
- [ ] Each numbered task in the brief has a matching script and log.

## Phase 4: Complete the business logic

- Procedures for shipment creation, dock check-in, delivery, cancellation, and alert acknowledgement and resolution.
- Release the truck and dock when a shipment ends.
- Reject invalid status changes, such as delivering a shipment that was never dispatched.
- Detect duplicate readings by truck, time and packet number.
- Add the outbox table, user roles, and an audit record for every status change.

**Done when**
- [ ] A shipment can go from booking to delivery, and to cancellation, using procedures only.
- [ ] Each procedure has passing success and failure tests.
- [ ] Sending the same reading twice creates one record and at most one alert.

## Phase 5: API and live data pipeline

- API for shipments, docks, trucks, telemetry, alerts, reports and system health, with login and roles.
- Truck simulator with normal, late, duplicate, door-open and cooling-failure behaviour.
- Continuous worker: MongoDB to SQL Server for breaches, and SQL Server outbox to the PostgreSQL hubs.

**Done when**
- [ ] A simulated breach appears as a SQL Server alert with no manual step, and the delay is measured.
- [ ] Stopping the worker or a hub and restarting it loses and duplicates nothing.
- [ ] API tests pass, including two users competing for the same dock slot.

## Phase 6: Web app

| Screen | User | Purpose |
|---|---|---|
| Control tower | Operations | Live map, active shipments, open alerts |
| Shipments | Dispatcher | Book, assign dock, dispatch, deliver |
| Docks | Dispatcher | Slot calendar per hub, with conflicts blocked |
| Shipment detail | All staff | Temperature chart, timeline, risk score |
| Alerts | Compliance officer | Acknowledge, act, resolve |
| Reports | Manager | Breach rates, dock use, delivery performance |
| System status | Admin | Database and hub health, replication delay |
| Tracking | Customer | Shipment status by tracking number |

**Done when**
- [ ] The full shipment story can be completed using only the browser.
- [ ] Every screen shows live database data, with no placeholder values.
- [ ] Errors, such as a taken slot, are shown in plain language.
- [ ] Screens work on a laptop and a phone.

## Phase 7: Preventing spoilage

- **Early warning:** use the temperature trend to estimate minutes until the limit is crossed.
- **Fewer false alarms:** separate a brief door opening from a sustained rise.
- **Rescue options:** rank compatible free docks and spare trucks by temperature range, capacity and distance.
- **Compliance record:** printable temperature history and actions for each shipment.
- **Value at risk:** PKR value of cargo under alert and of cargo saved by early action.

These are clear, explainable rules, so the team can defend them in the viva.

**Done when**
- [ ] In a simulated cooling failure, the warning appears before the breach, and the lead time is measured.
- [ ] A normal door opening raises no critical alert.
- [ ] Every recommended dock or truck passes the same checks as a real booking.

## Phase 8: Full system testing

- Automated end-to-end test of the whole shipment story.
- Load test at normal and 3x peak, reporting the rates actually reached.
- Failure drills: hub stopped, network cut, primary lost, worker stopped, database restored.
- Installation on a second computer that has never had the project.

**Done when**
- [ ] The end-to-end test passes three times in a row from a clean reset.
- [ ] Each failure drill has a log and a real screenshot.
- [ ] A teammate sets it up using only the README in under 30 minutes.

## Phase 9: Report, submission and viva

- Replace all report figures with results from the Docker runs.
- Add the web app, team names and enrolment numbers; keep the report within 18 pages.
- Build a small submission ZIP without binaries or database files.
- Prepare a demo script and viva questions covering every part for each member.

**Done when**
- [ ] Every number in the report traces to a saved log.
- [ ] Every deliverable in the brief is ticked off.
- [ ] The ZIP is extracted and run successfully.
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
| 2. Docker foundation | Not started |
| 3. Course tasks in Docker | Not started |
| 4. Business logic | Not started |
| 5. API and pipeline | Not started |
| 6. Web app | Not started |
| 7. Preventing spoilage | Not started |
| 8. Full testing | Not started |
| 9. Report and viva | Not started |
