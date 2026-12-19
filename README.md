# CSC 470 Advanced Databases: Group 9 Project (CRLP)

**Case study:** ColdRoute Logistics Pakistan (CRLP), a cold-chain freight company with hubs in Karachi, Lahore and Islamabad  
**Group and random seed:** 9  
**Stack:** PostgreSQL 17.5 (core database, three hub nodes, one standby), MongoDB 8.0.10, Python 3.14, Docker Compose

## Quick start

The only requirement is [Docker](https://docs.docker.com/get-docker/) with Compose, about 8 GB of RAM, and internet access for the first start.

Windows (PowerShell):

```powershell
.\crlp start
```

macOS or Linux:

```sh
./crlp.sh start
```

The first start downloads the images, creates the databases, generates the Seed-9 data, loads it and checks it. It is ready when the last lines say `ALL CHECKS PASSED` and `CRLP is ready`. Later starts keep the data.

| Command | What it does |
|---|---|
| `start` | Starts everything and loads any missing data |
| `stop` | Stops everything and keeps the data |
| `status` | Shows each container and its health |
| `verify` | Checks the data in every database |
| `test [part]` | Runs the course tests, or one part (2 to 7), and saves the logs |
| `backup` | Backs up the core database and starts archiving its log |
| `logs [name]` | Shows logs, for one service or all of them |
| `reset` | Deletes all data and loads it again (asks first; `reset yes` skips the question) |

## Databases

| Service | Holds | Port on this computer |
|---|---|---|
| `core_db` | All 10 tables, 657,574 rows; the system of record | 5440 |
| `pg_khi` | Shipments, manifests and dock bookings of Karachi | 5441 |
| `pg_lhr` | The same for Lahore, plus customer billing details | 5442 |
| `pg_isb` | The same for Islamabad | 5443 |
| `pg_khi_standby` | Live read-only copy of `pg_khi` | 5444 |
| `mongo` | 50,000 sensor documents | 27018 |

The first start creates `.env` with random passwords. Ports can be changed there. The databases accept connections from this computer only.

To open a SQL prompt on the core database:

```powershell
docker compose exec core_db psql -U postgres crlp_core
```

## Folders

| Folder | Contents |
|---|---|
| `01_Proposal_and_Architecture` | Proposal, Part 1 report and diagrams |
| `02_Relational_SQL` | Schema, queries, views, functions, procedures and triggers |
| `03_Data_Generator` | Seed-9 data generator |
| `04_Indexing_and_Optimization` | Query plans and index experiments |
| `05_Transactions_and_Recovery` | Transactions, isolation, deadlock and recovery |
| `06_Distributed_and_NoSQL` | Hub schema, distributed tests and MongoDB |
| `07_Evidence_Appendix` | Captured output |
| `docker`, `scripts` | Container set-up and the commands above |

## Course tests

`test` runs every experiment of Parts 2 to 7 and saves the output in `07_Evidence_Appendix/logs`. It takes about 8 minutes. `test 5` runs one part.

| Part | Runner | What it shows |
|---|---|---|
| 2 | `02_Relational_SQL/run_part2.py` | Six queries, and 28 success and failure cases for procedures and triggers |
| 3 | `04_Indexing_and_Optimization/run_part3.py` | Query plans before and after, statistics, index types, and a rejected index |
| 4 | `05_Transactions_and_Recovery/run_part4.py` | Transactions, isolation levels, deadlock and a point-in-time restore |
| 5 | `06_Distributed_and_NoSQL/run_part5.py` | Fragments, quorum, joins across hubs, two-phase commit, partition and failover |
| 6 | `06_Distributed_and_NoSQL/run_part6.py` | MongoDB documents, queries and indexes |
| 7 | `06_Distributed_and_NoSQL/run_part7.py` | One shipment through every system |

Parts 2 to 4 use a temporary copy of the database. Part 5 kills containers and cuts networks, then repairs them. To do that, the test container controls Docker on this computer, and it only exists while a test runs.
