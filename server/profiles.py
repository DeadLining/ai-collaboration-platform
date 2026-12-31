"""One SSH credential per account. Projects reference only their creator."""

import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization as fmt
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from fastapi import HTTPException

from . import gerrit
from .store import ident, lock, now, one, query, transaction


def endpoint():
    return os.getenv("GERRIT_ENDPOINT", "")


def fixture():
    return os.getenv("GERRIT_MODE") == "fixture" and not endpoint()


def keybox():
    path = Path(os.getenv("COLLAB_KEY_FILE", ".local/profile.key"))
    if not path.is_file() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise HTTPException(503, "KEY_STORAGE")
    return Fernet(path.read_bytes())


def public(key):
    return (
        key.public_key()
        .public_bytes(fmt.Encoding.OpenSSH, fmt.PublicFormat.OpenSSH)
        .decode()
    )


def generate(uid, body):
    if (
        not re.fullmatch(
            "[A-Za-z0-9_][A-Za-z0-9._-]{0,63}", str(body.get("account", ""))
        )
        or not endpoint()
    ):
        raise HTTPException(400, "GERRIT_CONFIG")
    if not isinstance(body.get("account"), str):
        raise HTTPException(400, "INVALID_INPUT")
    if body.get("private_key"):
        try:
            key = fmt.load_ssh_private_key(
                body["private_key"].strip().encode(), password=None
            )
            if not isinstance(key, (ed25519.Ed25519PrivateKey, rsa.RSAPrivateKey)):
                raise ValueError
        except (TypeError, ValueError, AttributeError, UnsupportedAlgorithm):
            raise HTTPException(400, "KEY_FORMAT") from None
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    raw = key.private_bytes(
        fmt.Encoding.PEM, fmt.PrivateFormat.OpenSSH, fmt.NoEncryption()
    )
    return dict(
        uid=uid,
        endpoint=endpoint(),
        account=body["account"],
        key_type="dedicated",
        public_key=public(key),
        secret=keybox().encrypt(raw).decode(),
        generation=ident(),
        tested=None,
    )


def save(c, profile):
    uid = profile["uid"]
    lock(c, "profile:" + uid)
    # Recheck existing bindings on connection changes, never reuse an old verification.
    query(
        c,
        "update bindings set verified=null,head=null where pid in (select id from projects where creator=:u)",
        u=uid,
    )
    query(c, "delete from connections where uid=:u", u=uid)
    if profile.get("generation"):
        query(
            c,
            "insert into connections values(:uid,:account,:endpoint,:key_type,:public_key,:secret,:generation,:tested)",
            **profile,
        )


def load(c, uid):
    return one(c, "select * from connections where uid=:u", u=uid)


def visible(c, uid):
    row = load(c, uid)
    if not row:
        return {"endpoint": endpoint(), "configured": False}
    return dict(
        configured=True,
        **{
            k: row[k]
            for k in ("account", "endpoint", "key_type", "public_key", "tested")
        },
    )


def owner(c, project):
    if fixture():
        return None
    user = project["creator"]
    if not one(
        c, "select uid from members where uid=:u and pid=:p", u=user, p=project["id"]
    ):
        raise HTTPException(403, "OWNER_UNAVAILABLE")
    profile = load(c, user)
    if not profile or not profile["tested"] or profile["endpoint"] != endpoint():
        raise HTTPException(409, "PROFILE_REQUIRED")
    return profile


def local_key():
    return Path(os.getenv("GERRIT_LOCAL_KEY") or "~/.ssh/id_rsa").expanduser().resolve()


def local_public_key():
    try:
        return " ".join(Path(str(local_key()) + ".pub").read_text().split()[:2])
    except OSError:
        raise HTTPException(409, "KEY_CHANGED") from None


@contextmanager
def connection(profile):
    if fixture() and not profile:
        yield
        return
    if (
        not profile
        or profile["endpoint"] != endpoint()
        or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9.-]*:[0-9]{1,5}", endpoint())
    ):
        raise HTTPException(409, "PROFILE_REQUIRED")
    with tempfile.TemporaryDirectory() as folder:
        if profile["key_type"] == "local":
            # Provisionable only by the local operator. Never accept a path from HTTP.
            key = local_key()
            if local_public_key() != profile["public_key"]:
                raise HTTPException(409, "KEY_CHANGED")
        else:
            key = Path(folder) / "identity"
            try:
                raw = keybox().decrypt(profile["secret"].encode())
            except InvalidToken:
                raise HTTPException(503, "KEY_STORAGE") from None
            with os.fdopen(
                os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
            ) as f:
                f.write(raw)
        token = gerrit.identity.set(
            (profile["account"] + "@" + endpoint(), str(key), profile["key_type"])
        )
        try:
            gerrit.check_identity()
            yield
        finally:
            gerrit.identity.reset(token)


def routes(app, auth, result):
    from fastapi import Request

    @app.get("/api/v1/me/gerrit")
    def get(request: Request):
        with transaction() as c:
            uid, _ = auth(c, request)
            return result(visible(c, uid))

    @app.post("/api/v1/me/gerrit")
    def change(request: Request, body: dict):
        op = body.get("op")
        with transaction() as c:
            uid, _ = auth(c, request)
            old = load(c, uid)
        if op == "test":
            with connection(old):
                gerrit.ssh("version")
        elif op == "save":
            if old and body.get("replace") is not True:
                raise HTTPException(409, "VERSION_CONFLICT")
            new = generate(uid, body)
        elif op != "remove":
            raise HTTPException(400, "INVALID_INPUT")
        with transaction() as c:
            if auth(c, request)[0] != uid:
                raise HTTPException(403, "FORBIDDEN")
            lock(c, "profile:" + uid)
            if load(c, uid) != old:
                raise HTTPException(409, "VERSION_CONFLICT")
            if op == "test":
                query(
                    c, "update connections set tested=:t where uid=:u", u=uid, t=now()
                )
            else:
                save(c, new if op == "save" else {"uid": uid})
            return result(visible(c, uid))
