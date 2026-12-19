# CRLP: a cold-chain freight system

CSC 470 Advanced Databases, Group 9, seed 9.

ColdRoute Logistics Pakistan (CRLP) moves vaccines, medicine, dairy and fruit between Karachi, Lahore and Islamabad. The system books docks and trucks, watches the temperature of every load, warns staff before cargo spoils, and keeps the proof for auditors. The report is [CRLP_Group9_Final_Report.pdf](CRLP_Group9_Final_Report.pdf).

**Built with:** PostgreSQL 17.5 (core database, three hubs, one standby), MongoDB 8.0.10, Python 3.14 (FastAPI), Docker Compose.

## Start it

You need [Docker](https://docs.docker.com/get-docker/) with Compose, about 8 GB of memory, and internet access for the first start.

Windows (PowerShell):

```powershell
.\crlp start
```

macOS or Linux:

```sh
./crlp.sh start
```

The first start builds the containers, then creates, loads and checks the data. It is ready when it says `ALL CHECKS PASSED` and `CRLP is ready`. Loading takes about 3 minutes on our laptop, plus the download time. Later starts keep the data.

Then open **http://localhost:8000/docs**. It lists everything the system can do and lets you try it.

1. Run `POST /login` with the user `dispatcher`. The password is `APP_PASSWORD` in the `.env` file, which the first start creates with random passwords.
2. Copy the `token` from the answer, press **Authorize** and paste it.

| User | May do |
|---|---|
| `dispatcher` | book, dispatch, deliver, order a rescue |
| `compliance` | handle alerts, read reports |
| `manager` | read reports |
| `admin` | everything |

## Commands

Write `./crlp.sh` instead of `.\crlp` on macOS and Linux.

| Command | What it does |
|---|---|
| `.\crlp start` | Starts everything and loads any missing data |
| `.\crlp stop` | Stops everything and keeps the data |
| `.\crlp status` | Shows each container and its health |
| `.\crlp verify` | Checks the data in every database |
| `.\crlp test [part]` | Runs the tests and saves their output |
| `.\crlp simulate NAME --shipment ID --truck ID` | Sends readings as that truck. Names: `normal`, `late`, `duplicate`, `door-open`, `cooling-failure`. `--help` shows more options |
| `.\crlp backup` | Backs up the core database and starts archiving its log |
| `.\crlp logs [name]` | Shows logs, for one service or all of them |
| `.\crlp reset` | Deletes all data and loads it again (asks first; `reset yes` skips the question) |

## Repeat our results

`.\crlp test` runs every test below except the last two rows, in about 12 minutes. `.\crlp test 5` runs one part. Results go to `07_Evidence_Appendix/logs` and **replace the files there**. Pass and fail results stay the same; times differ from computer to computer. Only `load` can fail on a slow or busy computer, because it asks for a speed.

| Part | What it shows | Code |
|---|---|---|
| `2` | six queries; 85 success and failure cases of the database rules | `02_Relational_SQL` |
| `3` | query plans before and after, statistics, index types, a rejected index | `04_Indexing_and_Optimization` |
| `4` | transactions, schedules, isolation levels, deadlock, restore to a point in time | `05_Transactions_and_Recovery` |
| `5` | fragments, quorum, joins over hubs, two-phase commit, network cut, failover | `06_Distributed_and_NoSQL` |
| `6` | MongoDB documents, queries and indexes | `06_Distributed_and_NoSQL` |
| `7` | one shipment through every system | `06_Distributed_and_NoSQL` |
| `api` | sign-in, competing users, crashes of the worker, a hub and the core | `services` |
| `spoilage` | warnings on 2,400 simulated trips, door openings, rescues | `services` |
| `story` | a vaccine load is booked, warned about, rescued and delivered | `services` |
| `drills` | five failures while staff are working | `services` |
| `load` | all operations together, up to the 3x peak | `services` |

Parts 2 to 4 use a temporary copy of the database. Parts 5, `api` and `drills` stop containers and cut networks, then repair them. To do that, the test container controls Docker on this computer; it exists only while a test runs.

## Databases

| Service | Holds | Port |
|---|---|---|
| `core_db` | everything; the system of record | 5440 |
| `pg_khi`, `pg_lhr`, `pg_isb` | shipments, bills and dock bookings of each hub, and copies of the others | 5441, 5442, 5443 |
| `pg_khi_standby` | live copy of the Karachi hub | 5444 |
| `mongo` | every sensor packet | 27018 |

They accept connections from this computer only. Ports can be changed in `.env`. To open a SQL prompt:

```powershell
docker compose exec core_db psql -U postgres crlp_core
```

## Folders

| Folder | Contents |
|---|---|
| `01_Proposal_and_Architecture` | proposal and diagrams |
| `02_Relational_SQL` | schema, queries, views, functions, procedures, triggers and their tests |
| `03_Data_Generator` | data generator for seed 9 |
| `04_…`, `05_…`, `06_…` | scripts for Parts 3 to 7 |
| `07_Evidence_Appendix` | saved output; start with [EVIDENCE_INDEX.md](07_Evidence_Appendix/EVIDENCE_INDEX.md) |
| `services` | API, sync worker, truck simulator, forecast and their tests |
| `docker`, `scripts`, `compose.yaml` | containers, set-up and the commands above |

To build the report PDF after changing the `.md` file, run `pip install -r requirements.txt` and `python build_report.py`.

## If something goes wrong

| Problem | What to do |
|---|---|
| "port is already allocated" | change that port in `.env`, then start again |
| "already has CRLP data, loaded from another folder" | copy that folder's `.env` here to keep the data, or run `.\crlp reset` to load it again |
| The first start stops half way | run `start` again; it loads only what is missing |
| A container is not healthy | `.\crlp logs NAME`, for example `.\crlp logs core_db` |
| A password in `.env` was changed later | the databases keep the old one; run `.\crlp reset`, which deletes the data |
