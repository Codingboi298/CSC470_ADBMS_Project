"""Runs the course tests: "crlp test" for all of them, or "crlp test 3" for one part."""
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
}


def main() -> int:
    wanted = sys.argv[1:] or list(PARTS)
    if any(part not in PARTS for part in wanted):
        print(f"Choose from: {', '.join(PARTS)}")
        return 2
    results = {}
    for part in wanted:
        started = time.perf_counter()
        print(f"\n######## Part {part} ########")
        try:
            ok = runpy.run_path(str(ROOT / PARTS[part]), run_name="part")["main"]()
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
