"""What every part of the API shares: database connections, sign-in, roles and error messages."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from contextlib import contextmanager
from typing import Annotated

import orjson
import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel
from pymongo.errors import PyMongoError

from common import HUBS, mongo, pg_settings

TOKEN_HOURS = 12
SECRET = os.environ["TOKEN_SECRET"].encode()


def connect_again(lost: ConnectionPool) -> None:
    """Keeps a pool trying every second during an outage.

    By itself it doubles its wait after every failure, so staff would still be refused long
    after the database is back.
    """
    if not lost.closed:
        lost.resize(lost.min_size, lost.max_size)


RETRY = {"reconnect_timeout": 1, "reconnect_failed": connect_again, "open": False, "check": ConnectionPool.check_connection}  # check drops connections that died with a restarted database
pool = ConnectionPool(kwargs={**pg_settings("core_db", "crlp_core", "crlp_api"), "row_factory": dict_row}, min_size=2, max_size=15, timeout=5, **RETRY)
hub_pools = {hub["tag"]: ConnectionPool(kwargs={**pg_settings(hub["host"], hub["db"], "crlp_api"), "row_factory": dict_row, "connect_timeout": 3}, min_size=1, max_size=5, timeout=3, **RETRY) for hub in HUBS}
client = mongo("crlp_app")
readings = client["crlp_telemetry"]["sensor_logs"]


# ---------------------------------------------------------------- sign-in and roles
class User(BaseModel):
    username: str
    role: str
    customer_id: int | None = None
    driver_id: int | None = None
    hub_id: int | None = None


def sign(text: str) -> str:
    return hmac.new(SECRET, text.encode(), hashlib.sha256).hexdigest()


def make_token(user: User) -> str:
    body = base64.urlsafe_b64encode(json.dumps({**user.model_dump(), "until": time.time() + TOKEN_HOURS * 3600}).encode()).decode()
    return f"{body}.{sign(body)}"


def signed_in(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]) -> User:
    body, _, signature = credentials.credentials.partition(".") if credentials else ("", "", "")
    if not body or not hmac.compare_digest(signature, sign(body)):
        raise HTTPException(401, "Please sign in.")
    claims = json.loads(base64.urlsafe_b64decode(body))
    if claims["until"] < time.time():
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    return User(**claims)


def allow(*roles: str):
    """Administrators may do everything."""
    def check(user: Annotated[User, Depends(signed_in)]) -> User:
        if user.role != "ADMIN" and user.role not in roles:
            raise HTTPException(403, "Your role does not allow this.")
        return user
    return Depends(check)


SignedIn = Annotated[User, Depends(signed_in)]
# Customers and drivers are not staff: they only reach their own pages
AnyUser = Annotated[User, allow("DISPATCHER", "COMPLIANCE", "MANAGER", "HUB", "FLEET", "FINANCE", "EXECUTIVE")]
Dispatcher = Annotated[User, allow("DISPATCHER")]
DockPlanner = Annotated[User, allow("DISPATCHER", "HUB")]
AlertHandler = Annotated[User, allow("COMPLIANCE", "DISPATCHER")]
Manager = Annotated[User, allow("MANAGER", "COMPLIANCE")]
Admin = Annotated[User, allow("MANAGER")]
ItAdmin = Annotated[User, allow()]
Quality = Annotated[User, allow("COMPLIANCE")]
Fleet = Annotated[User, allow("FLEET")]
Finance = Annotated[User, allow("FINANCE")]
HubManager = Annotated[User, allow("MANAGER")]
Executive = Annotated[User, allow("EXECUTIVE")]


def only(role: str, field: str):
    """Not even an administrator is a customer or a driver: these pages need the number behind the user."""
    def check(user: Annotated[User, Depends(signed_in)]) -> User:
        if user.role != role or getattr(user, field) is None:
            raise HTTPException(403, "Your role does not allow this.")
        return user
    return Depends(check)


Customer = Annotated[User, only("CUSTOMER", "customer_id")]
Driver = Annotated[User, only("DRIVER", "driver_id")]


# ------------------------------------------------------------- database and errors
@contextmanager
def database(user: User | None = None):
    """One transaction, recorded under the signed-in user's name."""
    with pool.connection() as conn:
        if user:
            conn.execute("SELECT set_config('crlp.user', %s, true)", (user.username,))
        yield conn


@contextmanager
def portal(user: User):
    """One transaction as a customer. The database itself hides every row of other customers."""
    with pool.connection() as conn:
        conn.execute("SELECT set_config('crlp.user', %s, true), set_config('crlp.customer_id', %s, true)", (user.username, str(user.customer_id)))
        conn.execute("SET LOCAL ROLE crlp_portal")
        yield conn


def database_error(_: Request, error: psycopg.Error):
    state = error.sqlstate or ""
    if state.startswith("CR"):  # a business rule said no
        status = 422 if state in ("CR001", "CR020") else 409
        return JSONResponse({"detail": error.diag.message_primary, "code": state}, status)
    if state in ("40001", "40P01", "55P03"):
        return JSONResponse({"detail": "Someone else changed this at the same moment. Please try again.", "code": state}, 409)
    if state.startswith("23") or state.startswith("22"):
        return JSONResponse({"detail": "The database refused these values.", "code": state}, 422)
    print(f"Database error: {error!r}", flush=True)
    return JSONResponse({"detail": "The main database is not available. Please try again shortly."}, 503)


def pool_error(_: Request, __: PoolTimeout):
    return JSONResponse({"detail": "The main database is not available. Please try again shortly."}, 503)


def mongo_error(_: Request, error: PyMongoError):
    print(f"MongoDB error: {error!r}", flush=True)
    return JSONResponse({"detail": "Sensor storage is not available. Please try again shortly."}, 503)


def answer_errors(app: FastAPI) -> None:
    app.add_exception_handler(psycopg.Error, database_error)
    app.add_exception_handler(PoolTimeout, pool_error)
    app.add_exception_handler(PyMongoError, mongo_error)


def rows_as_json(rows: list[dict]) -> Response:
    """Long lists go out directly. The general conversion checks every value and takes most of the request's time."""
    return Response(orjson.dumps(rows, default=float), media_type="application/json")


def one_or_404(row, what: str):
    if row is None:
        raise HTTPException(404, f"{what} was not found.")
    return row
