"""Hub connections and failure controls used by the distributed tests.

Test rows use ids from 900,000,000 and are removed again by heal().
"""
from __future__ import annotations

import time

from common import HUBS, pg
from harness import docker, wait_until

TEST_IDS = 900_000_000
BY_TAG = {hub["tag"]: hub for hub in HUBS}
PEERS = {tag: [other for other in BY_TAG if other != tag] for tag in BY_TAG}
STANDBY = "crlp-pg_khi_standby-1"

SHIPMENT = """
    INSERT INTO shipments_{tag} VALUES (%(id)s, 'TEST-' || %(id)s, 1, %(hub)s, %(dest)s, NULL, 'PHARMA', 2, 8, 1000, 900000, %(fee)s,
        '2031-01-01', 'BOOKED', 0, now(), NULL, NULL, %(version)s)
    ON CONFLICT (shipment_id) DO UPDATE SET freight_fee_pkr = excluded.freight_fee_pkr, source_version = excluded.source_version
"""


def hub(tag: str, **options):
    return pg(BY_TAG[tag]["host"], BY_TAG[tag]["db"], **options)


def standby(**options):
    return pg("pg_khi_standby", "crlp_khi", **options)


def container(tag: str) -> str:
    return f"crlp-pg_{tag}-1"


def write_shipment(conn, tag: str, shipment_id: int, fee: int = 100, version: int = 1, quorum: bool = False) -> float:
    """Writes one shipment in its own transaction and returns the milliseconds it took."""
    hub_id = BY_TAG[tag]["hub_id"]
    started = time.perf_counter()
    with conn.transaction():
        if quorum:
            conn.execute("SET LOCAL synchronous_commit = 'on'")
        conn.execute(SHIPMENT.format(tag=tag), {"id": shipment_id, "hub": hub_id, "dest": hub_id % 3 + 1, "fee": fee, "version": version})
    return (time.perf_counter() - started) * 1000


def fee_at(conn, tag: str, shipment_id: int) -> int | None:
    row = conn.execute(f"SELECT freight_fee_pkr::int FROM shipments_{tag} WHERE shipment_id = %s", (shipment_id,)).fetchone()
    return row[0] if row else None


def link(a: str, b: str) -> str:
    first, second = sorted((a, b), key=list(BY_TAG).index)
    return f"crlp_wan_{first}_{second}"


def cut(a: str, b: str) -> None:
    """Removes the private link between two hubs; both keep their other connections."""
    docker("network", "disconnect", link(a, b), container(b))


def reconnect(a: str, b: str) -> None:
    docker("network", "connect", "--alias", f"pg_{b}", link(a, b), container(b), check=False)


def stop(tag: str) -> None:
    """Pulls the plug: the server gets no chance to finish anything."""
    docker("kill", container(tag))


def start(tag: str) -> None:
    docker("start", container(tag))


def links_up(tag: str) -> bool:
    """Whether both other hubs are receiving this hub's changes."""
    with hub(tag) as conn:
        names = [f"sub_{peer}_from_{tag}" for peer in PEERS[tag]]
        return conn.execute(
            "SELECT count(*) FROM pg_stat_replication WHERE application_name = ANY(%s) AND state = 'streaming'", (names,)
        ).fetchone()[0] == 2


def standby_up() -> bool:
    """Whether the standby follows Karachi and can be read. It starts to follow a moment before it accepts readers."""
    with hub("khi") as conn:
        following = conn.execute("SELECT count(*) FROM pg_stat_replication WHERE application_name = 'walreceiver' AND state = 'streaming'").fetchone()[0] == 1
    return following and standby().close() is None


def heal() -> None:
    """Brings every node and link back and removes all test rows."""
    for tag in BY_TAG:
        start(tag)
    for a, b in (("khi", "lhr"), ("khi", "isb"), ("lhr", "isb")):
        members = docker("network", "inspect", link(a, b), "--format", "{{range .Containers}}{{.Name}} {{end}}")
        if container(b) not in members:
            reconnect(a, b)
    for tag in BY_TAG:
        wait_until(lambda: hub(tag).close() is None, 90, f"{tag} to start", 0.3)
    for tag in BY_TAG:
        wait_until(lambda: links_up(tag), 90, f"the links of {tag}", 0.3)
    for tag in BY_TAG:
        with hub(tag, autocommit=True) as conn:
            for (gid,) in conn.execute("SELECT gid FROM pg_prepared_xacts WHERE gid LIKE 'crlp-%%' AND database = current_database()").fetchall():
                conn.execute(f"ROLLBACK PREPARED '{gid}'")
            conn.execute(f"DELETE FROM cargo_manifests_{tag} WHERE shipment_id >= %s", (TEST_IDS,))
            conn.execute(f"DELETE FROM shipments_{tag} WHERE shipment_id >= %s", (TEST_IDS,))
            conn.execute(f"DELETE FROM dock_reservations_{tag} WHERE reservation_id >= %s", (TEST_IDS,))
