"""Connection details shared by setup.py and verify.py."""
from __future__ import annotations

import os

import psycopg
from pymongo import MongoClient

HUBS = [
    {"tag": "khi", "hub_id": 1, "host": "pg_khi", "db": "crlp_khi"},
    {"tag": "lhr", "hub_id": 2, "host": "pg_lhr", "db": "crlp_lhr"},
    {"tag": "isb", "hub_id": 3, "host": "pg_isb", "db": "crlp_isb"},
]


def pg(host: str, db: str, **options) -> psycopg.Connection:
    return psycopg.connect(
        host=host,
        dbname=db,
        user="postgres",
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=10,
        options="-c timezone=UTC",
        **options,
    )


def core(**options) -> psycopg.Connection:
    return pg("core_db", "crlp_core", **options)


def mongo() -> MongoClient:
    return MongoClient(
        "mongo",
        username="crlp_admin",
        password=os.environ["MONGO_PASSWORD"],
        serverSelectionTimeoutMS=10_000,
    )
