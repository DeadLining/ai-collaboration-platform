import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager

from argon2 import PasswordHasher
from sqlalchemy import create_engine, event, text

engine = create_engine(
    os.getenv("DATABASE_URL", "sqlite:///collab.db"), pool_pre_ping=True
)
sqlite = engine.dialect.name == "sqlite"
if sqlite:

    @event.listens_for(engine, "connect")
    def configure(db, record):
        db.execute("pragma foreign_keys=on")
        db.execute("pragma busy_timeout=5000")


hasher = PasswordHasher()


def now():
    return int(time.time())


def ident():
    return str(uuid.uuid4())


def digest(v):
    return hashlib.sha256(v.encode()).hexdigest()


def dump(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def query(c, sql, **params):
    return c.execute(text(sql), params)


def rows(c, sql, **params):
    return [dict(r) for r in query(c, sql, **params).mappings()]


def one(c, sql, **params):
    r = query(c, sql, **params).mappings().first()
    return dict(r) if r else None


@contextmanager
def transaction():
    with engine.begin() as c:
        if sqlite:
            c.exec_driver_sql("BEGIN IMMEDIATE")
        yield c


def lock(c, key):
    if not sqlite:
        query(c, "select pg_advisory_xact_lock(hashtext(:key))", key=key)


def add_user(c, login, name, password):
    uid = ident()
    query(
        c,
        "insert into users values(:id,:login,:name,:pw,:t)",
        id=uid,
        login=login,
        name=name,
        pw=hasher.hash(password),
        t=now(),
    )
    return uid
