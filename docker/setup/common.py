"""Connection details shared by the set-up, the services and the tests."""
from __future__ import annotations

import os

import psycopg
from pymongo import MongoClient

HUBS = [
    {"tag": "khi", "hub_id": 1, "host": "pg_khi", "db": "crlp_khi"},
    {"tag": "lhr", "hub_id": 2, "host": "pg_lhr", "db": "crlp_lhr"},
    {"tag": "isb", "hub_id": 3, "host": "pg_isb", "db": "crlp_isb"},
]
PASSWORDS = {
    "postgres": "POSTGRES_PASSWORD",
    "crlp_api": "API_DB_PASSWORD",
    "crlp_worker": "WORKER_DB_PASSWORD",
    "crlp_admin": "MONGO_PASSWORD",
    "crlp_app": "MONGO_APP_PASSWORD",
    "crlp_demo": "DEMO_DB_PASSWORD",  # the Database lab, in PostgreSQL and in MongoDB
}


def pg_settings(host: str, db: str, user: str = "postgres") -> dict:
    return {
        "host": host,
        "dbname": db,
        "user": user,
        "password": os.environ[PASSWORDS[user]],
        "connect_timeout": 10,
        "options": "-c timezone=UTC",
        # Notice a server that vanished without saying goodbye
        "keepalives_idle": 5,
        "keepalives_interval": 2,
        "keepalives_count": 3,
    }


def pg(host: str, db: str, user: str = "postgres", **options) -> psycopg.Connection:
    return psycopg.connect(**{**pg_settings(host, db, user), **options})


def core(**options) -> psycopg.Connection:
    return pg("core_db", "crlp_core", **options)


def mongo(user: str = "crlp_admin") -> MongoClient:
    return MongoClient(
        "mongo",
        username=user,
        password=os.environ[PASSWORDS[user]],
        authSource={"crlp_admin": "admin", "crlp_demo": "crlp_demo"}.get(user, "crlp_telemetry"),
        serverSelectionTimeoutMS=10_000,
        tz_aware=True,
    )
