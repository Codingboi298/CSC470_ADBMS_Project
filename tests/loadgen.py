"""One load-generating process. Reads its plan from standard input and prints its results.

Requests start at their planned moment whether or not earlier ones have finished, and the
time is counted from that moment. So waiting in a queue is part of the measured time.
"""
from __future__ import annotations

import http.client
import json
import queue
import sys
import threading
import time


def main() -> None:
    plan = json.load(sys.stdin)  # {"start": time.monotonic(), "threads": n, "requests": [[offset, name, method, path, body, headers], ...]}
    work: queue.Queue = queue.Queue()
    results, lock = [], threading.Lock()

    def sender() -> None:
        connection = http.client.HTTPConnection("api", 8000, timeout=30)
        while (item := work.get()) is not None:
            offset, name, method, path, body, headers = item
            try:
                connection.request(method, path, body, headers)
                answer = connection.getresponse()
                answer.read()
                status = answer.status
            except Exception as error:
                connection.close()
                status = type(error).__name__
            done = time.monotonic() - plan["start"]
            with lock:
                results.append((name, status, offset, done))

    threads = [threading.Thread(target=sender) for _ in range(plan["threads"])]
    for thread in threads:
        thread.start()
    for item in plan["requests"]:
        pause = plan["start"] + item[0] - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        work.put(item)
    for _ in threads:
        work.put(None)
    for thread in threads:
        thread.join()
    json.dump(results, sys.stdout)


if __name__ == "__main__":
    main()
