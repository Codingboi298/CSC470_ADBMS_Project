"""Password hashes for app_users: salted scrypt from the Python standard library."""
import hashlib
import hmac
import secrets

COST = {"n": 2**14, "r": 8, "p": 1}


def make_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, **COST).hex()}"


def matches(password: str, stored: str) -> bool:
    salt, expected = stored.split("$")
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **COST).hex()
    return hmac.compare_digest(actual, expected)
