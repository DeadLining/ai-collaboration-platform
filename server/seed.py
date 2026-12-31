"""Separate demonstration data, never target the normal workspace."""

import os
import secrets
from pathlib import Path

from server.store import add_user, dump, ident, now, one, query, transaction

if os.environ.get("DATABASE_URL") != "sqlite:///.local/demo.db":
    raise SystemExit("seed requires the local demo database")
os.umask(0o077)
password_file = Path(".local/demo-login")
if not password_file.exists():
    with password_file.open("x") as f:
        f.write(secrets.token_urlsafe(20))
with transaction() as db:
    for login, name in [("user1", "林一"), ("user2", "小周")]:
        if not one(db, "select id from users where login=:l", l=login):
            add_user(db, login, name, password_file.read_text())
    for slug, title, repos in [
        ("reports", "报表服务", ["api", "web"]),
        ("tools", "内部工具", ["lib", "web"]),
    ]:
        if one(db, "select id from projects where slug=:s", s=slug):
            continue
        pid = ident()
        query(
            db,
            "insert into projects(id,slug,name,created) values(:i,:s,:n,:t)",
            i=pid,
            s=slug,
            n=title,
            t=now(),
        )
        for u in ["user1", "user2"] if slug == "reports" else ["user1"]:
            g = ["read", "execute"] + (["configure"] if u == "user1" else [])
            query(
                db,
                "insert into members select :p,id,:g from users where login=:u",
                p=pid,
                u=u,
                g=dump(g),
            )
        for repo in repos:
            query(
                db,
                "insert into bindings(id,pid,repo,branch,enabled) values(:i,:p,:r,'main',1)",
                i=ident(),
                p=pid,
                r=repo,
            )
    query(
        db,
        "update projects set creator=(select id from users where login='user1') where creator is null",
    )
    query(
        db,
        "update bindings set verified=:t,head=:sha,authority='fixture'",
        t=now(),
        sha="0" * 40,
    )
print("Isolated demo ready: user1, user2. Password stored in .local/demo-login.")
