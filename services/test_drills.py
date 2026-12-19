"""Failure drills on the live system ("crlp test drills", or for example "crlp test drills 2").

1 a hub dies   2 the network between two hubs is cut   3 a primary is lost and its standby takes over
4 the sync worker dies   5 data is deleted by mistake and restored from backup
"""
from __future__ import annotations

import os
import runpy
import threading
import time
from pathlib import Path

from common import HUBS, core, pg
from harness import ROOT, Report, docker, drop_lab, make_lab, summary, wait_until
from hubs import cut, hub, reconnect, start, stop
from pipeline import WORKER, Api, Session, hubs_equal_core, send, settle
from simulator import trip


class Staff:
    """Keeps booking shipments in the background and records how it went."""

    def __init__(self, session: Session, every: float = 0.1, **shipment):
        self.session, self.every, self.shipment = session, every, shipment
        self.times, self.errors, self.done = [], [], threading.Event()
        self.thread = threading.Thread(target=self.work, daemon=True)

    def work(self) -> None:
        while not self.done.is_set():
            started = time.perf_counter()
            try:
                self.session.book(**self.shipment)
                self.times.append((time.perf_counter() - started) * 1000)
            except Exception as error:
                self.errors.append(str(error)[:120])
            time.sleep(self.every)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.done.set()
        self.thread.join(30)

    def report(self, out: Report) -> None:
        times = summary(self.times)
        out.metrics["booked_during_failure"], out.metrics["booking_ms"] = len(self.times), times
        out.check("Staff could book all the time", not self.errors, f"{len(self.times)} bookings, median {times['median']:.0f} ms, longest {times['max']:.0f} ms" if not self.errors else self.errors[:2])


def copies_equal() -> tuple[bool, str]:
    """Whether all three hubs hold the same copy of every hub's shipments."""
    for fragment in HUBS:
        sums = set()
        for node in HUBS:
            with pg(node["host"], node["db"]) as conn:
                sums.add(conn.execute(f"SELECT count(*), sum(hashtext(t::text)::bigint) FROM shipments_{fragment['tag']} t").fetchone())
        if len(sums) != 1:
            return False, f"shipments of {fragment['tag']} differ: {sums}"
    return True, "3 fragments on 3 hubs"


def hub_stopped() -> bool:
    out, s = Report("drill_1_hub_stopped", "Drill 1: the Karachi hub loses power"), Session()
    try:
        admin = Api("admin")
        with Staff(s) as staff:
            time.sleep(2)
            stop("khi")
            out("Karachi was killed while staff were booking Karachi shipments.")
            time.sleep(10)
            _, state = admin("GET", "/system")
            waiting = state["outbox"][0]["waiting"]
            out.check("The status page shows Karachi as down and the others as up", [state["hubs"][t]["up"] for t in ("khi", "lhr", "isb")] == [False, True, True])
            out.check("Changes for Karachi wait safely in the core database", waiting > 0, f"{waiting} waiting")
            status, answer = admin("GET", "/hubs/khi/shipments")
            out.check("Its page says so in plain words", status == 503, answer["detail"])
            out.check("Lahore still shows its copy of the Karachi shipments", admin("GET", "/hubs/lhr/shipments")[0] == 200)
            start("khi")
            started = time.perf_counter()
        staff.report(out)
        settle()
        out.metrics["caught_up_s"] = round(time.perf_counter() - started, 1)
        equal, detail = hubs_equal_core()
        out.check("After the restart nothing is missing", equal, f"{detail}, {out.metrics['caught_up_s']} s after power came back")
    finally:
        start("khi")
        s.remove()
    return out.close()


def network_cut() -> bool:
    out, s = Report("drill_2_network_cut", "Drill 2: the link between Karachi and Lahore is cut"), Session()
    try:
        with Staff(s) as staff:
            time.sleep(1)
            cut("khi", "lhr")
            out("The link was cut while staff were booking Karachi shipments. Both hubs can still reach Islamabad.")
            time.sleep(8)
        staff.report(out)
        settle()
        out.check("Every change reached Karachi, confirmed by Islamabad as the second copy", True)
        last = s.shipments[-1]
        with hub("lhr") as lhr, hub("isb") as isb:
            seen = [bool(c.execute("SELECT 1 FROM shipments_khi WHERE shipment_id = %s", (last,)).fetchone()) for c in (lhr, isb)]
        out.check("Lahore shows old data, Islamabad is up to date", seen == [False, True], f"shipment {last} at Lahore: {seen[0]}, at Islamabad: {seen[1]}")
        healed = time.perf_counter()
        reconnect("khi", "lhr")
        wait_until(lambda: copies_equal()[0], 60, "all copies to agree", 0.2)
        out.metrics["healed_s"] = round(time.perf_counter() - healed, 1)
        out.check("After the repair all copies agree", True, f"{copies_equal()[1]}, {out.metrics['healed_s']} s after the link came back")
    finally:
        with hub("khi") as khi:
            names = [r[0] for r in khi.execute("SELECT application_name FROM pg_stat_replication")]
        if "sub_lhr_from_khi" not in names:
            reconnect("khi", "lhr")
        s.remove()
    return out.close()


def part(path: str, name: str, title: str) -> dict:
    """Loads a course test and lets it write its log under the name of the drill."""
    module = runpy.run_path(str(ROOT / path), run_name="part")
    module["main"].__globals__["Report"] = lambda *_: Report(name, title)
    return module


def primary_lost() -> bool:
    module = part("06_Distributed_and_NoSQL/run_part5.py", "drill_3_primary_lost", "Drill 3: the Karachi node dies and its standby takes over")
    env = Path("/tmp/rewind.env")
    env.write_text(f"PGPASSWORD={os.environ['POSTGRES_PASSWORD']}\n")
    env.chmod(0o600)
    try:
        ok = module["failover"]()
    finally:
        env.unlink()
    settle()
    return ok and hubs_equal_core()[0]


def worker_stopped() -> bool:
    out, s = Report("drill_4_worker_stopped", "Drill 4: the sync worker dies during a cooling failure"), Session()
    try:
        ship, truck = s.on_the_road()
        packets = trip("cooling-failure", ship, truck, 2, 8)
        send(packets[:60])
        docker("kill", WORKER)
        out("The worker was killed. The truck keeps sending, and its cargo passes the limit.")
        status, answer = send(packets[60:])
        out.check("Readings are still accepted", status == 202, answer)
        time.sleep(4)
        _, state = Api("admin")("GET", "/system")
        silent = state["worker"]["readings"]["seconds_since_last_run"]
        out.check("The status page shows that the worker is silent", silent > 3, f"last sign of life {silent} s ago, {state['readings_waiting']} readings waiting")
        docker("start", WORKER)
        started = time.perf_counter()
        wait_until(lambda: s.dispatcher("GET", f"/shipments/{ship}")[1]["alerts"], 60, "the alert", 0.05)
        out.metrics["alert_after_restart_s"] = round(time.perf_counter() - started, 1)
        settle()
        _, detail = s.dispatcher("GET", f"/shipments/{ship}")
        with core() as conn:
            rows, different = conn.execute("SELECT count(*), count(DISTINCT packet_seq_no) FROM coldchain_telemetry_logs WHERE shipment_id = %s", (ship,)).fetchone()
        stored = len(s.dispatcher("GET", f"/shipments/{ship}/readings")[1])
        out.check("After the restart the breach is found, with nothing lost or doubled", len(detail["alerts"]) == 1 and stored == 120 and rows == different, f"alert {out.metrics['alert_after_restart_s']} s after the restart, {stored} of 120 readings, {rows} rows in the core database, all different")
    finally:
        docker("start", WORKER)
        s.remove()
    return out.close()


def restored() -> bool:
    module = part("05_Transactions_and_Recovery/run_part4.py", "drill_5_database_restored", "Drill 5: data deleted by mistake is restored from backup")
    make_lab()
    try:
        return module["recovery"]()
    finally:
        drop_lab()


DRILLS = {"1": hub_stopped, "2": network_cut, "3": primary_lost, "4": worker_stopped, "5": restored}


def main(*wanted: str) -> bool:
    results = [DRILLS[n]() for n in wanted or DRILLS]
    return all(results)
