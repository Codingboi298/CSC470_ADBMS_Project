"""Part 4.2 and the log exercise of Part 4.5, worked out by code.

Schedules are written like r1(D1) w2(S1) c1. D1 is a dock, R1 a truck, S1 a shipment.
"""
from __future__ import annotations

import re
from itertools import permutations

TRANSACTIONS = {
    "T1": "dispatch: take the dock and the truck - r1(D1) w1(D1) r1(R1) w1(R1)",
    "T2": "move to another dock and update the shipment - r2(D1) w2(D1) w2(S1)",
    "T3": "compliance check that marks the shipment - r3(R1) r3(S1) w3(S1)",
    "T4": "settle the bill - r4(S1) w4(S1) r4(D1)",
}
SCHEDULE_A = "r1(D1) w1(D1) r1(R1) w1(R1) c1 r3(R1) r3(S1) w3(S1) c3 r2(D1) w2(D1) w2(S1) c2 r4(S1) w4(S1) r4(D1) c4"
# The same transactions, but T3 starts before T1 has finished
SCHEDULE_A2 = "r1(D1) r3(S1) w1(D1) r1(R1) w1(R1) c1 r3(R1) w3(S1) c3 r2(D1) w2(D1) w2(S1) c2 r4(S1) w4(S1) r4(D1) c4"
SCHEDULE_B = "r1(D1) r2(D1) w1(D1) w2(D1) r1(R1) w1(R1) c1 w2(S1) c2 r3(R1) r3(S1) w3(S1) c3 r4(S1) w4(S1) r4(D1) c4"


def parse(text: str) -> list[tuple[str, int, str]]:
    return [(a, int(t), x or "") for a, t, x in re.findall(r"([rwc])(\d)(?:\((\w+)\))?", text)]


def conflict_edges(ops) -> set[tuple[int, int, str]]:
    return {
        (t1, t2, x1)
        for i, (a1, t1, x1) in enumerate(ops)
        for a2, t2, x2 in ops[i + 1:]
        if t1 != t2 and x1 and x1 == x2 and "w" in (a1, a2)
    }


def serial_order(ops) -> list[int] | None:
    """An equivalent serial order from the precedence graph, or None if it has a cycle."""
    left = {t for _, t, _ in ops}
    edges = {(a, b) for a, b, _ in conflict_edges(ops)}
    order = []
    while left:
        free = sorted(t for t in left if not any(b == t and a in left for a, b in edges))
        if not free:
            return None
        order.append(free[0])
        left.remove(free[0])
    return order


def view(ops) -> tuple:
    """Who each read reads from (0 is the starting value), and who writes each item last."""
    last: dict[str, int] = {}
    count: dict[tuple, int] = {}
    reads = set()
    for a, t, x in ops:
        if a == "r":
            count[t, x] = count.get((t, x), 0) + 1
            reads.add((t, x, count[t, x], last.get(x, 0)))
        elif a == "w":
            last[x] = t
    return reads, last


def view_serial_order(ops) -> list[int] | None:
    by_transaction = {t: [op for op in ops if op[1] == t] for t in {t for _, t, _ in ops}}
    for order in permutations(sorted(by_transaction)):
        if view([op for t in order for op in by_transaction[t]]) == view(ops):
            return list(order)
    return None


def strict_2pl(ops) -> tuple[bool, str]:
    """Whether every operation gets its lock in time when all locks are held until commit."""
    shared: dict[str, set[int]] = {}
    exclusive: dict[str, int] = {}
    for a, t, x in ops:
        if a == "c":
            for holders in shared.values():
                holders.discard(t)
            exclusive = {item: owner for item, owner in exclusive.items() if owner != t}
            continue
        blockers = {exclusive[x]} - {t} if x in exclusive else set()
        if a == "w":
            blockers |= shared.get(x, set()) - {t}
        if blockers:
            return False, f"{a}{t}({x}) must wait for T{min(blockers)}"
        if a == "r":
            shared.setdefault(x, set()).add(t)
        else:
            exclusive[x] = t
    return True, "every lock is granted at once"


def recovery_class(ops) -> str:
    position = {t: i for i, (a, t, _) in enumerate(ops) if a == "c"}
    recoverable = cascadeless = strict = True
    writer: dict[str, int] = {}
    for i, (a, t, x) in enumerate(ops):
        other = writer.get(x)
        if a in "rw" and other not in (None, t):
            committed = position[other] < i
            strict &= committed
            if a == "r":
                cascadeless &= committed
                recoverable &= position[other] < position[t]
        if a == "w":
            writer[x] = t
    if not recoverable:
        return "not recoverable"
    return "recoverable" + (", cascadeless" if cascadeless else "") + (" and strict" if strict else ", not strict")


# The log of Part 4.5: six transactions, a checkpoint and a crash
START = {"dock_1_capacity": 25000, "shipment_1_fee": 320000, "truck_1_target": -18, "bill_1": 320000, "shipment_2_fee": 185000}
LOG = [
    ("start", "T1"), ("write", "T1", "dock_1_capacity", 25000, 26000), ("commit", "T1"),
    ("start", "T2"), ("start", "T3"), ("write", "T2", "shipment_1_fee", 320000, 335000),
    ("checkpoint", ("T2", "T3")),
    ("start", "T4"), ("write", "T3", "truck_1_target", -18, -20), ("commit", "T2"),
    ("write", "T4", "bill_1", 320000, 335000),
    ("start", "T5"), ("write", "T5", "shipment_2_fee", 185000, 190000), ("commit", "T4"),
    ("write", "T5", "shipment_2_fee", 190000, 185000), ("abort", "T5"),
    ("start", "T6"), ("write", "T6", "dock_1_capacity", 26000, 24000),
]


def recover(log=LOG, start=START) -> dict:
    """Crash after the last record: repeat history from the checkpoint, then undo the losers."""
    checkpoint = next(i for i, record in enumerate(log) if record[0] == "checkpoint")
    disk = dict(start)  # the checkpoint wrote everything before it to disk
    for record in log[:checkpoint]:
        if record[0] == "write":
            disk[record[2]] = record[4]
    active = set(log[checkpoint][1])
    committed, aborted = set(), set()
    for record in log[checkpoint:]:
        if record[0] == "start":
            active.add(record[1])
        elif record[0] == "commit":
            active.discard(record[1])
            committed.add(record[1])
        elif record[0] == "abort":
            active.discard(record[1])
            aborted.add(record[1])
        elif record[0] == "write":
            disk[record[2]] = record[4]
    for record in reversed(log):
        if record[0] == "write" and record[1] in active:
            disk[record[2]] = record[3]
    return {"redo": sorted(committed), "undo": sorted(active), "already_aborted": sorted(aborted), "values": disk}
