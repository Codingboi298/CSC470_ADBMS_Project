"""The key of the truck sensors, and calls to the demo service (demo.py) that plays them."""
from __future__ import annotations

import hmac
import json
import os
import urllib.error
import urllib.request
from typing import Annotated

from fastapi import Header, HTTPException

DEMO = os.environ.get("DEMO_URL", "http://demo:8001")


def from_device(x_device_key: Annotated[str, Header()] = "") -> None:
    if not hmac.compare_digest(x_device_key, os.environ["DEVICE_KEY"]):
        raise HTTPException(401, "Unknown device.")


def demo(method: str, path: str, body: dict | None = None, timeout: float = 20):
    request = urllib.request.Request(DEMO + path, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-Device-Key": os.environ["DEVICE_KEY"]}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.loads(answer.read() or b"null")
    except urllib.error.HTTPError as error:
        text = error.read()
        detail = json.loads(text)["detail"] if text.startswith(b'{"detail"') else "The demo service could not do this."
        raise HTTPException(error.code, detail) from None
    except OSError:
        raise HTTPException(503, "The demo service is not available. The rest of the system works without it.") from None


def trip_started(shipment_id: int) -> None:
    """Best effort: a trip counts as started whether or not somebody plays its sensor."""
    try:
        demo("POST", "/runs/auto", {"shipment_id": shipment_id}, timeout=5)
    except HTTPException as error:
        print(f"Demo trucks: {error.detail}", flush=True)
