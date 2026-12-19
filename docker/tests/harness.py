"""Shared helpers for the course tests: logging, checks, psql, Docker and the lab database."""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from common import pg

ROOT = Path(__file__).resolve().parents[2]
LOGS = ROOT / "07_Evidence_Appendix" / "logs"


class Report:
    """Prints to the screen and to one evidence file, and counts passed and failed checks."""

    def __init__(self, name: str, title: str):
        LOGS.mkdir(parents=True, exist_ok=True)
        self.name = name
        self.file = open(LOGS / f"{name}.txt", "w", encoding="utf-8", newline="\n")
        self.passed = 0
        self.failed: list[str] = []
        self.metrics: dict = {}
        self(f"CRLP Group 9 (Seed 9) - {title}")
        self(f"Run at {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC")

    def __call__(self, text: object = "") -> None:
        print(text, flush=True)
        self.file.write(f"{text}\n")
        self.file.flush()

    def section(self, title: str) -> None:
        self(f"\n=== {title} ===")

    def check(self, name: str, ok: bool, detail: object = "") -> bool:
        self(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail != "" else ""))
        if ok:
            self.passed += 1
        else:
            self.failed.append(name)
        return bool(ok)

    def table(self, headers: list[str], rows: list[list]) -> None:
        cells = [[str(c) for c in row] for row in [headers, *rows]]
        widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
        for n, row in enumerate(cells):
            self("  " + " | ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(row, widths))))
            if n == 0:
                self("  " + "-+-".join("-" * w for w in widths))

    def close(self) -> bool:
        self(f"\n{self.passed} checks passed, {len(self.failed)} failed" + (f": {', '.join(self.failed)}" if self.failed else "."))
        self.file.close()
        if self.metrics:
            text = json.dumps(self.metrics, indent=2, default=str) + "\n"
            (LOGS / f"{self.name}.json").write_text(text, encoding="utf-8", newline="\n")
        return not self.failed


def psql(database: str, file: str, host: str = "core_db", *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PGPASSWORD": os.environ["POSTGRES_PASSWORD"], "PGTZ": "UTC"}
    return subprocess.run(
        ["psql", "-X", "-h", host, "-U", "postgres", "-d", database, "-v", "ON_ERROR_STOP=1", "-f", str(ROOT / file), *args],
        env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


def docker(*args: str, check: bool = True, timeout: float = 120) -> str:
    done = subprocess.run(["docker", *args], text=True, capture_output=True, timeout=timeout)
    if check and done.returncode:
        raise RuntimeError(f"docker {' '.join(args)}: {(done.stdout + done.stderr).strip()}")
    return (done.stdout + done.stderr).strip()


def make_lab() -> None:
    """Gives the tests a fresh copy of the seed data, so the live database stays untouched."""
    with pg("core_db", "postgres", autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS crlp_lab WITH (FORCE)")
        conn.execute("CREATE DATABASE crlp_lab TEMPLATE crlp_seed")


def drop_lab() -> None:
    with pg("core_db", "postgres", autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS crlp_lab WITH (FORCE)")


def lab(**options):
    return pg("core_db", "crlp_lab", **options)


def wait_until(test, timeout: float, what: str, every: float = 0.05) -> float:
    """Waits for test() to be true and returns the milliseconds it took."""
    start = time.perf_counter()
    while True:
        try:
            if test():
                return (time.perf_counter() - start) * 1000
        except Exception:
            if time.perf_counter() - start > timeout:
                raise
        if time.perf_counter() - start > timeout:
            raise TimeoutError(f"Timed out after {timeout:.0f}s waiting for {what}")
        time.sleep(every)


def summary(values: list[float]) -> dict:
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "min": round(ordered[0], 2),
        "median": round(statistics.median(ordered), 2),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 2),
        "max": round(ordered[-1], 2),
    }


def give_back_logs() -> None:
    """On Linux the container runs as root, so hand the logs to the owner of the project."""
    owner = ROOT.stat()
    for path in [LOGS, *LOGS.glob("*")]:
        try:
            os.chown(path, owner.st_uid, owner.st_gid)
        except OSError:
            pass
