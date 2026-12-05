"""Managed learner access tokens: a small registry file, so tokens can be issued, listed, revoked and rotated without restarting the server or keeping a plaintext token in the environment.

A token looks like `prt_<id>.<secret>`; only the id (an index, not a secret) and a salted HMAC-SHA256 hash (version 2; the per-record salt is the HMAC key, but it is NOT a secret: it sits in the same file as the hash, and the protection against guessing is the 256 random bits of the token itself; older PBKDF2 records still verify and are upgraded) of the whole token are stored, so the file never holds a usable token and a check costs one hash.
The token is shown once, when it is created. Every record names the learner (the same names PREREQAI_API_TOKENS uses, so the learner's data folder is the same), and may expire, be revoked or be rotated.
Changes are made under the portable cross-process lock and replace the file atomically; the server re-reads the file on each request, so a revocation applies to the next request in every worker, and the last-used time is
kept (at most once a minute per token) without ever failing a request. Nothing here logs, returns or raises with a token or its hash.
The file lives at PREREQAI_TOKEN_REGISTRY (default: a private `~/.prereqai/tokens.json`). Once it holds any record, authentication is on (fail closed: a registry that cannot be read refuses every /api/ request)."""
from typing import Any
import argparse
import copy
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

from backend.filelock import locked, replace_file
from backend.private_dir import private_dir

REGISTRY_ENV = "PREREQAI_TOKEN_REGISTRY"
PREFIX, ITERATIONS, LAST_USED_EVERY = "prt_", 150_000, 60.0
_clock = time.time  # wall-clock seconds (replaced in tests)


class RegistryError(Exception):
    """The registry cannot be read or the request is invalid; the message never holds a token."""


def path():
    configured = (os.environ.get(REGISTRY_ENV) or "").strip()
    return Path(configured) if configured else Path.home() / ".prereqai" / "tokens.json"


_cache: dict[str, Any] = {"key": None, "records": None}  # the parsed file, valid while the file's CONTENT (its SHA-256, with its path) is unchanged
_cache_lock = threading.Lock()


def _content_key(target, raw):
    """The cache identity of the registry: its path and the SHA-256 of its bytes. Inode numbers, sizes and modification times are NOT used: a replaced file can reuse an inode, keep its size and carry the same timestamp (coarse clocks, `os.utime`, copies that preserve times), so any of them can make a changed
    file look unchanged and keep a revoked token alive. A change of even one byte changes the digest, on every filesystem and operating system."""
    return (str(target), hashlib.sha256(raw).hexdigest())


def _stat_settled(target, settle=False):
    """Whether the registry exists. On Windows (for a read made under the lock, `settle`) a registry that "does not exist" is asked again for about 0.2 s: right after another writer's atomic replace the name can briefly be absent there."""
    for attempt in range(40 if settle and os.name == "nt" else 1):
        try:
            return os.stat(target)
        except FileNotFoundError:
            if attempt == (39 if settle and os.name == "nt" else 0):
                raise
            time.sleep(0.005)


def _load(fresh=False):
    """The records, [] when there is no registry yet (`fresh`: always parse the file, as every change made under the lock does, so it never builds on a cached copy); RegistryError when it exists but is unusable.
    The file's bytes are read on every call (it is a small file) and the parsed records are reused only when those bytes are identical to the cached ones, so a revocation by any process is seen on the next call, never a stale authorisation, and replacement can
    never leave one active. A cached list is copied, so callers may edit it freely. The cache is used on every operating system."""
    target = path()
    try:
        _stat_settled(target, settle=fresh)
        raw = target.read_bytes()
    except FileNotFoundError:
        return []
    except OSError as error:
        raise RegistryError(f"the token registry cannot be read ({type(error).__name__})") from None
    key = _content_key(target, raw)
    if not fresh:
        with _cache_lock:
            if _cache["key"] == key:
                return copy.deepcopy(_cache["records"])
    try:
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as error:
        raise RegistryError(f"the token registry cannot be read ({type(error).__name__})") from None
    records = data.get("tokens") if isinstance(data, dict) and data.get("format") == "prereqai-tokens" else None
    if not isinstance(records, list) or not all(isinstance(r, dict) and {"id", "name", "salt", "hash"} <= set(r) for r in records):
        raise RegistryError("the token registry is not in the expected format")
    with _cache_lock:
        _cache["key"], _cache["records"] = key, copy.deepcopy(records)
    return records


def _save(records):
    target = path()
    private_dir(target.parent)
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=".tokens-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump({"format": "prereqai-tokens", "version": 1, "tokens": records}, out, indent=1, sort_keys=True)
        os.chmod(name, 0o600)
        replace_file(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)


VERSION = 2


def _digest(token, salt, version=VERSION):
    """Version 2 (current): HMAC-SHA256 with the record's salt as the HMAC key (a salt, not a secret key: it is stored beside the hash). A token is 256 random bits, so a slow hash adds no protection against guessing and cost 23 ms per request. Version 1 (records without `v`): PBKDF2, kept so
    existing registries keep working; such a record is upgraded to version 2 after its next successful verification."""
    if version == 1:
        return hashlib.pbkdf2_hmac("sha256", token.encode("utf-8"), bytes.fromhex(salt), ITERATIONS).hex()
    return hmac.new(bytes.fromhex(salt), token.encode("utf-8"), hashlib.sha256).hexdigest()


def state():
    """'off' (no registry or no record), 'on', or 'broken' (present but unusable: nothing is served)."""
    try:
        return "on" if _load() else "off"
    except RegistryError:
        return "broken"


def _status(record, now):
    if record.get("revoked"):
        return "revoked"
    return "expired" if record.get("expires") is not None and now >= record["expires"] else "active"


def create(name, expires_days=None):
    """Issues a token for the learner `name`; returns (token, id). The token is not stored."""
    from backend.principal import NAME

    if not NAME.fullmatch(name or ""):
        raise RegistryError("the name must be 1-64 letters, digits, - or _")
    if expires_days is not None and not (isinstance(expires_days, (int, float)) and not isinstance(expires_days, bool) and 0 < expires_days <= 3650):
        raise RegistryError("the expiry must be a number of days between 0 and 3650")
    identifier, token, salt = secrets.token_hex(6), None, secrets.token_hex(16)
    token = f"{PREFIX}{identifier}.{secrets.token_urlsafe(32)}"
    now = _clock()
    record = {"id": identifier, "name": name, "v": VERSION, "salt": salt, "hash": _digest(token, salt), "created": now, "expires": None if expires_days is None else now + expires_days * 86400, "last_used": None, "revoked": None}
    with locked(path()):
        records = _load(fresh=True)
        records.append(record)
        _save(records)
    return token, identifier


def listing():
    """The records without their salts and hashes, each with a status."""
    now = _clock()
    return [{"id": r["id"], "name": r["name"], "status": _status(r, now), "created": r.get("created"), "expires": r.get("expires"), "last_used": r.get("last_used")} for r in _load()]


def revoke(identifier):
    with locked(path()):
        records = _load(fresh=True)
        found = next((r for r in records if r["id"] == identifier), None)
        if found is None:
            raise RegistryError(f"no token has the id {identifier}")
        if not found.get("revoked"):
            found["revoked"] = _clock()
            _save(records)
    return found["name"]


def rotate(identifier, expires_days=None):
    """Revokes the token and issues a new one for the same learner; returns (new token, new id)."""
    with locked(path()):
        records = _load(fresh=True)
        old = next((r for r in records if r["id"] == identifier), None)
        if old is None:
            raise RegistryError(f"no token has the id {identifier}")
        name = old["name"]
    token, new_id = create(name, expires_days)
    revoke(identifier)
    return token, new_id


_DUMMY = {"salt": "00" * 16}


def verify(token):
    """The learner name when `token` is a live registry token, else None. A hash is computed whether or not the id is known, so the time does not say which was wrong."""
    if not isinstance(token, str) or not token.startswith(PREFIX) or "." not in token:
        return None
    identifier = token[len(PREFIX):].partition(".")[0]
    try:
        records = _load()
    except RegistryError:
        return None
    record = next((r for r in records if r["id"] == identifier), None)
    version = (record or {}).get("v", 1)
    # An unknown id is hashed with the scheme the slowest record still uses: while any legacy PBKDF2 record remains, an unknown id costs the same work as a legacy one, so the response time does not say which ids exist and are legacy.
    dummy_version = 1 if any(r.get("v", 1) == 1 for r in records) else VERSION
    expected = _digest(token, (record or _DUMMY)["salt"], dummy_version if record is None else version)
    if record is None or not hmac.compare_digest(expected, record["hash"]) or _status(record, _clock()) != "active":
        return None
    if version != VERSION:
        _upgrade(identifier, token)
    last = record.get("last_used")
    if last is None or _clock() - last >= LAST_USED_EVERY:  # the cached record already says the use was recorded recently: no lock, no write, no parse
        _touch(identifier)
    return record["name"]


def _upgrade(identifier, token):
    """Re-hashes a legacy record with the current scheme, under the lock; it never fails a request (the old hash keeps working)."""
    try:
        with locked(path(), timeout=0.5):
            records = _load(fresh=True)
            for record in records:
                if record["id"] == identifier and record.get("v", 1) == 1 and hmac.compare_digest(_digest(token, record["salt"], 1), record["hash"]):
                    record.update({"v": VERSION, "salt": secrets.token_hex(16)})
                    record["hash"] = _digest(token, record["salt"])
                    _save(records)
    except Exception:  # noqa: BLE001
        pass


def _touch(identifier):
    now = _clock()
    try:
        with locked(path(), timeout=0.5):
            records = _load(fresh=True)
            for record in records:
                if record["id"] == identifier and (record.get("last_used") is None or now - record["last_used"] >= LAST_USED_EVERY):
                    record["last_used"] = now
                    _save(records)
    except Exception:  # noqa: BLE001  recording a use must never refuse a valid request
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m backend.token_registry tokens", description="Manage learner access tokens (the token is shown once, on create and rotate).")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("create", "rotate"):
        p = sub.add_parser(action)
        p.add_argument("name" if action == "create" else "id", help="the learner name" if action == "create" else "the token id")
        p.add_argument("--expires-days", type=float, default=None)
    sub.add_parser("list")
    sub.add_parser("revoke").add_argument("id")
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv[1:] if argv[:1] == ["tokens"] else argv)
    try:
        if args.action == "list":
            for row in listing():
                print(json.dumps(row, sort_keys=True))
        elif args.action == "revoke":
            print(f"revoked {args.id} (learner {revoke(args.id)})")
        else:
            token, identifier = create(args.name, args.expires_days) if args.action == "create" else rotate(args.id, args.expires_days)
            print(f"id: {identifier}\ntoken: {token}\nStore this token now; it cannot be shown again.")
    except RegistryError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
