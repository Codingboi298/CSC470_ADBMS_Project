"""Runs the tests: "crlp test" for all except the long ones, "crlp test 3" for one part, "crlp test drills 2" for one drill, "crlp test web lab" for one section."""
from __future__ import annotations

import runpy
import sys
import time
import traceback

from harness import ROOT, give_back_logs

PARTS = {
    "2": "02_Relational_SQL/run_part2.py",
    "3": "04_Indexing_and_Optimization/run_part3.py",
    "4": "05_Transactions_and_Recovery/run_part4.py",
    "5": "06_Distributed_and_NoSQL/run_part5.py",
    "6": "06_Distributed_and_NoSQL/run_part6.py",
    "7": "06_Distributed_and_NoSQL/run_part7.py",
    "api": "services/test_services.py",
    "spoilage": "services/test_spoilage.py",
    "story": "services/test_story.py",
    "drills": "services/test_drills.py",
    "load": "services/test_load.py",
    "web": "services/test_web.py",
}
BY_NAME_ONLY = ("drills", "load", "web")  # "web" needs its own image with a browser


def main() -> int:
    wanted = sys.argv[1:] or [part for part in PARTS if part not in BY_NAME_ONLY]
    options = []
    if wanted[0] in ("drills", "web"):
        wanted, options = wanted[:1], wanted[1:]
    if any(part not in PARTS for part in wanted):
        print(f"Choose from: {', '.join(PARTS)}")
        return 2
    results = {}
    for part in wanted:
        started = time.perf_counter()
        print(f"\n######## Part {part} ########")
        try:
            ok = runpy.run_path(str(ROOT / PARTS[part]), run_name="part")["main"](*options)
        except Exception:
            traceback.print_exc()
            ok = False
        results[part] = (ok, time.perf_counter() - started)
    give_back_logs()
    print("\n######## Summary ########")
    for part, (ok, seconds) in results.items():
        print(f"Part {part}: {'PASS' if ok else 'FAIL'} ({seconds:.0f}s)")
    print("Logs are in 07_Evidence_Appendix/logs.")
    return 0 if all(ok for ok, _ in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
