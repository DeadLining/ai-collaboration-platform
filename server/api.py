import re
import secrets
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from jsonschema import Draft202012Validator
from sqlalchemy.exc import IntegrityError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from server import gerrit, profiles, work
from server.store import (
    add_user,
    digest,
    dump,
    engine,
    hasher,
    ident,
    json,
    lock,
    now,
    one,
    query,
    rows,
    transaction,
)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
root = Path(__file__).parent
spec = json.loads((root / "contracts.json").read_text())
spec["project.configure"]["properties"]["name"] = {
    "type": "string",
    "minLength": 1,
    "maxLength": 60,
}
spec["run.end"]["properties"]["outcome"]["enum"].append("completed")
device_actions = work.machine | {
    "project.get",
    "run.start",
    "run.get",
    "run.heartbeat",
    "progress.report",
    "run.end",
}
sync = {"health": "REPOSITORY_ONLY"}


def require(ok, code=400, msg="INVALID_INPUT"):
    if not ok:
        raise HTTPException(code, msg)


def result(data, version=None):
    return dict(ok=True, data=data, version=version)


@app.exception_handler(HTTPException)
async def error(r, e):
    return JSONResponse(
        dict(
            ok=False,
            request_id=r.state.rid,
            error=dict(
                code=e.detail, message=e.detail, retryable=False, fields={}, links=[]
            ),
        ),
        status_code=e.status_code,
    )


@app.exception_handler(IntegrityError)
async def duplicate(r, e):
    return await error(r, HTTPException(409, "ALREADY_EXISTS"))


@app.middleware("http")
async def protect(r: Request, next):
    r.state.rid = ident()
    if r.method != "GET":
        if r.headers.get("origin") not in (None, str(r.base_url).rstrip("/")):
            return await error(r, HTTPException(403, "ORIGIN"))
        if r.method == "POST":
            if not r.headers.get("content-type", "").startswith("application/json"):
                return await error(r, HTTPException(415, "JSON_REQUIRED"))
            if len(await r.body()) > 262144:
                return await error(r, HTTPException(413, "TOO_LARGE"))
    response = await next(r)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Request-Id": r.state.rid,
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
        }
    )
    return response


def auth(c, r, pid=None, a=None):
    bearer = r.headers.get("authorization")
    if bearer:
        d = one(
            c,
            "select * from devices where digest=:v and revoked is null and expires>:t",
            v=digest(bearer.removeprefix("Bearer ")),
            t=now(),
        )
        require(d, 401, "AUTH_REQUIRED")
        require(
            a == "projects" or (pid == d["pid"] and a in json.loads(d["actions"])),
            403,
            "FORBIDDEN",
        )
        return d["uid"], d
    key = digest(r.cookies.get("sid", ""))
    ses = one(
        c,
        "select * from sessions where digest=:d and seen>:idle and created>:limit",
        d=key,
        idle=now() - 1800,
        limit=now() - 28800,
    )
    require(ses, 401, "AUTH_REQUIRED")
    if r.method != "GET":
        require(
            secrets.compare_digest(r.headers.get("x-csrf-token", ""), ses["csrf"]),
            403,
            "CSRF",
        )
    query(c, "update sessions set seen=:t where digest=:d", t=now(), d=key)
    return ses["uid"], None


def account(c, uid):
    return one(c, "select id,login,name from users where id=:u", u=uid)


@app.get("/health/live")
def live():
    return {"live": True}


@app.get("/health/ready")
def ready():
    with engine.connect() as c:
        require(
            one(c, "select 1 from alembic_version where version_num='003'"),
            503,
            "MIGRATIONS",
        )
    return {"ready": True}


@app.get("/api/v1/session")
def me(request: Request):
    with transaction() as c:
        if not one(c, "select id from users limit 1"):
            return result({"setup": True})
        if not request.cookies.get("sid"):
            return result({"setup": False})
        uid, _ = auth(c, request)
        return result(
            dict(
                user=account(c, uid),
                csrf=one(
                    c,
                    "select csrf from sessions where digest=:k",
                    k=digest(request.cookies["sid"]),
                )["csrf"],
            )
        )


attempts = deque()
guard = threading.Lock()


@app.post("/api/v1/session")
def login(request: Request, body: dict):
    with guard:
        while attempts and attempts[0] < now() - 60:
            attempts.popleft()
        require(len(attempts) < 30, 429, "RATE_LIMITED")
        attempts.append(now())
    username = body.get("login", "")
    pw = body.get("password", "")
    require(isinstance(username, str) and isinstance(pw, str) and len(pw) <= 128)
    with transaction() as c:
        if body.get("setup"):
            lock(c, "first-account")
            require(not one(c, "select id from users limit 1"), 409, "SETUP_COMPLETE")
            name = body.get("name", "")
            require(
                isinstance(name, str)
                and 0 < len(name.strip()) <= 40
                and re.fullmatch("[a-z0-9._-]{3,40}", username)
                and len(pw) >= 12
            )
            uid = add_user(c, username, name.strip(), pw)
        else:
            user = one(c, "select * from users where login=:u", u=username)
            require(user, 401, "INVALID_LOGIN")
            try:
                hasher.verify(user["password_hash"], pw)
            except VerifyMismatchError:
                require(False, 401, "INVALID_LOGIN")
            uid = user["id"]
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        query(
            c,
            "delete from sessions where seen<:limit or digest=:d",
            limit=now() - 1800,
            d=digest(request.cookies.get("sid", "")),
        )
        query(
            c,
            "insert into sessions values(:d,:u,:csrf,:t,:t)",
            d=digest(sid),
            u=uid,
            csrf=csrf,
            t=now(),
        )
        res = JSONResponse(result(dict(user=account(c, uid), csrf=csrf)))
        res.set_cookie(
            "sid",
            sid,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            max_age=28800,
        )
        return res


@app.delete("/api/v1/session")
def logout(request: Request):
    with transaction() as c:
        auth(c, request)
        query(
            c, "delete from sessions where digest=:d", d=digest(request.cookies["sid"])
        )
    res = JSONResponse(result({}))
    res.delete_cookie("sid")
    return res


def project(c, pid, uid):
    p = one(
        c,
        "select p.*,m.grants from projects p join members m on p.id=m.pid where p.id=:p and m.uid=:u",
        p=pid,
        u=uid,
    )
    require(p, 404, "NOT_FOUND")
    p["grants"] = json.loads(p["grants"])
    return p


def bindings(c, pid):
    return rows(
        c,
        "select id,repo,branch,verified,head,authority from bindings where pid=:p and enabled=1 order by repo,branch",
        p=pid,
    )


@app.get("/api/v1/projects")
def projects(request: Request):
    with transaction() as c:
        uid, d = auth(c, request, a="projects")
        items = rows(
            c,
            "select p.*,m.grants from projects p join members m on p.id=m.pid where m.uid=:u order by created desc,slug",
            u=uid,
        )
        for p in items:
            p.update(bindings=bindings(c, p["id"]), grants=json.loads(p["grants"]))
        return result({"items": [p for p in items if not d or d["pid"] == p["id"]]})


def write(c, r, actor, uid, pid, action, body, fn):
    key = r.headers.get("Idempotency-Key", "")
    require(1 <= len(key) <= 128, 400, "KEY_REQUIRED")
    lock(c, actor + pid + action + key)
    args = dict(a=actor, p=pid, act=action, k=key)
    old = one(
        c,
        "select * from requests where actor=:a and pid=:p and action=:act and request_key=:k",
        **args,
    )
    h = digest(dump(body))
    if old:
        require(old["body_hash"] == h, 409, "IDEMPOTENCY_CONFLICT")
        require(action != "device.issue", 409, "TOKEN_ALREADY_ISSUED")
        if action == "project.create":
            project(c, json.loads(old["result"])["data"]["id"], uid)
        return json.loads(old["result"])
    response = fn()
    data = response["data"]
    saved = response
    if action == "device.issue":
        saved = result({"device_id": data["device_id"]})
    target = (
        data.get("run_id")
        or data.get("task_id")
        or data.get("req_id")
        or data.get("idea_id")
        or data.get("device_id")
        or body.get("payload", {}).get("user_id")
        or pid
        or data.get("id")
    )
    if action != "run.heartbeat":
        query(
            c,
            "insert into audit values(:i,:p,:u,:act,:target,:rid,:t)",
            i=ident(),
            p=pid or data["id"],
            u=uid,
            act=action,
            target=target,
            rid=r.state.rid,
            t=now(),
        )
    query(
        c,
        "insert into requests values(:a,:p,:act,:k,:h,:v,:t)",
        **args,
        h=h,
        v=dump(saved),
        t=now(),
    )
    return response


@app.post("/api/v1/projects")
def create(request: Request, body: dict):
    verified = None
    require(set(body) <= {"name", "slug", "repo", "branch"})
    if body.get("repo") or body.get("branch"):
        with transaction() as c:
            owner, _ = auth(c, request)
            profile = profiles.load(c, owner)
            require(profile and profile["tested"], 409, "PROFILE_REQUIRED")
        with profiles.connection(profile):
            verified = gerrit.verify(body.get("repo"), body.get("branch"))
    with transaction() as c:
        uid, _ = auth(c, request)

        def insert():
            name, slug = body.get("name"), body.get("slug")
            require(
                isinstance(name, str)
                and 0 < len(name.strip()) <= 60
                and isinstance(slug, str)
                and re.fullmatch("[a-z0-9][a-z0-9_-]{1,49}", slug)
            )
            pid = ident()
            query(
                c,
                "insert into projects(id,slug,name,created,creator) values(:i,:s,:n,:t,:u)",
                u=uid,
                i=pid,
                s=slug,
                n=name.strip(),
                t=now(),
            )
            query(
                c,
                "insert into members values(:p,:u,:g)",
                p=pid,
                u=uid,
                g=dump(["read", "execute", "configure"]),
            )
            if verified:
                lock(c, "profile:" + uid)
                require(
                    owner == uid and profiles.load(c, uid) == profile,
                    409,
                    "VERSION_CONFLICT",
                )
                query(
                    c,
                    "insert into bindings(id,pid,repo,branch,enabled,verified,head,authority) values(:i,:p,:r,:b,1,:verified,:head,:authority)",
                    i=ident(),
                    p=pid,
                    r=body["repo"],
                    b=body["branch"],
                    **verified,
                )
            return result(project(c, pid, uid), 1)

        return write(c, request, uid, uid, "", "project.create", body, insert)


def expire(c, pid):
    query(
        c,
        "update runs set state='LOST',version=version+1 where pid=:p and state='OPEN' and device_id is not null and seen<=:t",
        p=pid,
        t=now() - 180,
    )

    work.lost(c, pid)


def board(c, pid):
    items = rows(
        c,
        """select r.id,r.uid,r.task_id,r.req_id,r.base_sha,r.binding_id,r.intent,r.mode,r.state,r.client,r.seen,r.created,r.ended,r.version,r.summary,r.seq,
 case when r.device_id is null then 'web' else 'device' end as source,u.name,u.login,b.repo,b.branch
 from runs r join users u on u.id=r.uid join bindings b on r.binding_id=b.id
 where r.pid=:p order by r.seen desc,r.id""",
        p=pid,
    )
    for item in items:
        item["summary"] = json.loads(item["summary"])
    return items


@app.get("/api/v1/projects/{pid}/board")
def get_board(pid: str, request: Request):
    with transaction() as c:
        lock(c, pid)
        uid, _ = auth(c, request)
        p = project(c, pid, uid)
        expire(c, pid)
        members = rows(
            c,
            "select u.id,u.login,u.name,m.grants from users u join members m on u.id=m.uid where m.pid=:p order by u.login",
            p=pid,
        )
        for m in members:
            m["grants"] = json.loads(m["grants"])
        devices = rows(
            c,
            "select id,label,created,expires,revoked from devices where pid=:p and uid=:u order by created desc",
            p=pid,
            u=uid,
        )
        audit = (
            rows(
                c,
                "select a.action,a.created,u.name,a.target from audit a join users u on u.id=a.uid where a.pid=:p order by a.created desc limit 50",
                p=pid,
            )
            if "configure" in p["grants"]
            else []
        )
        return result(
            dict(
                project=p,
                bindings=bindings(c, pid),
                items=board(c, pid),
                **work.listing(c, pid),
                members=members,
                devices=devices,
                audit=audit,
                time=now(),
            ),
            p["version"],
        )


def configure(c, p, a, b, validated):
    pid = p["id"]
    if a == "project.configure":
        require(not b.get("rules") and len(b["bindings"]) <= 100)
        name = b.get("name", p["name"]).strip()
        require(name)
        enabled = int(b["enabled"])
        active = set()
        for item in b["bindings"].values():
            require(isinstance(item, dict))
            repo, branch = item.get("repo"), item.get("branch")
            for value in (repo, branch):
                require(
                    isinstance(value, str)
                    and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", value)
                    and ".." not in value
                    and len(value) < 200
                )
            row = one(
                c,
                "select id from bindings where pid=:p and repo=:r and branch=:b",
                p=pid,
                r=repo,
                b=branch,
            )
            bid = row["id"] if row else ident()
            if row:
                query(c, "update bindings set enabled=1 where id=:i", i=bid)
            else:
                query(
                    c,
                    "insert into bindings(id,pid,repo,branch,enabled) values(:i,:p,:r,:b,1)",
                    i=bid,
                    p=pid,
                    r=repo,
                    b=branch,
                )
            if (repo, branch) in validated:
                query(
                    c,
                    "update bindings set head=:head,verified=:verified,authority=:authority where id=:i",
                    i=bid,
                    **validated[(repo, branch)],
                )
            require(bid not in active)
            active.add(bid)
        for item in bindings(c, pid):
            if item["id"] not in active:
                require(
                    not any(
                        t["binding_id"] == item["id"]
                        for doc in work.docs(c, pid)
                        if doc["status"] not in ("DONE", "CANCELED")
                        for t in doc["tasks"]
                    ),
                    409,
                    "ACTIVE_TASK",
                )
                require(
                    not one(
                        c,
                        "select id from runs where binding_id=:b and state='OPEN'",
                        b=item["id"],
                    ),
                    409,
                    "ACTIVE_RUN",
                )
                query(c, "update bindings set enabled=0 where id=:i", i=item["id"])
        if not enabled:
            require(
                not one(c, "select id from runs where pid=:p and state='OPEN'", p=pid),
                409,
                "ACTIVE_RUN",
            )
        query(
            c,
            "update projects set version=version+1,enabled=:e,name=:n where id=:p",
            e=enabled,
            n=name,
            p=pid,
        )
        return result(
            {"project": one(c, "select * from projects where id=:p", p=pid)},
            p["version"] + 1,
        )
    user = one(c, "select id from users where id=:v or login=:v", v=b["user_id"])
    require(user, 404, "USER_UNKNOWN")
    uid = user["id"]
    g = b["grants"]
    require(uid != p["creator"] or "configure" in g, 409, "LAST_CONFIGURER")
    require(set(g) <= {"read", "execute", "configure"} and (not g or "read" in g))
    query(c, "delete from members where uid=:u and pid=:p", u=uid, p=pid)
    if g:
        query(c, "insert into members values(:p,:u,:g)", p=pid, u=uid, g=dump(g))
    require(
        any(
            "configure" in json.loads(row["grants"])
            for row in rows(c, "select grants from members where pid=:p", p=pid)
        ),
        409,
        "LAST_CONFIGURER",
    )
    if "execute" not in g:
        query(
            c,
            "update devices set revoked=:t where uid=:u and pid=:p and revoked is null",
            t=now(),
            u=uid,
            p=pid,
        )
        query(
            c,
            "update runs set state='LOST',version=version+1 where uid=:u and pid=:p and state='OPEN'",
            u=uid,
            p=pid,
        )
    query(c, "update projects set version=version+1 where id=:p", p=pid)
    return result({"permission_epoch": p["version"] + 1}, p["version"] + 1)


def devices(c, uid, pid, a, b):
    if a == "device.issue":
        require(any(x["verified"] for x in bindings(c, pid)), 409, "VERIFY_REPO_FIRST")
        require(
            b["actions"]
            and set(b["actions"]) <= device_actions
            and len(b["label"]) <= 60
        )
        try:
            exp = int(datetime.fromisoformat(b["expires_at"]).timestamp())
        except (ValueError, OverflowError):
            require(False)
        require(now() < exp <= now() + 2592000)
        token = secrets.token_urlsafe(40)
        i = ident()
        query(
            c,
            "insert into devices values(:i,:d,:u,:p,:l,:a,:e,null,:t)",
            i=i,
            d=digest(token),
            u=uid,
            p=pid,
            l=b["label"],
            a=dump(b["actions"]),
            e=exp,
            t=now(),
        )
        return result({"token": token, "device_id": i})
    i = b["device_id"]
    require(
        query(
            c,
            "update devices set revoked=:t where id=:i and pid=:p and uid=:u",
            t=now(),
            i=i,
            p=pid,
            u=uid,
        ).rowcount,
        404,
        "NOT_FOUND",
    )
    query(
        c,
        "update runs set state='LOST',version=version+1 where device_id=:i and state='OPEN'",
        i=i,
    )
    return result({"device_id": i, "revoked_at": now()})


def run(c, pid, uid, device, a, b, v):
    if a == "run.start":
        require(
            not b.get("resume_from")
            and b["intent"].strip()
            and len(b["intent"]) <= 240
            and len(b["client"]) <= 40
            and len(b["session"]) <= 128
            and len(b["intent_key"]) <= 128
        )
        require(
            any(x["id"] == b["binding_id"] and x["verified"] for x in bindings(c, pid)),
            404,
            "BINDING_UNKNOWN",
        )
        old = one(
            c,
            "select * from runs where pid=:p and uid=:u and session_key=:s and intent_key=:k and state='OPEN'",
            p=pid,
            u=uid,
            s=b["session"],
            k=b["intent_key"],
        )
        if old:
            require(
                old["task_id"] == b.get("task_id")
                and old["device_id"] == device
                and all(
                    old[k] == b[k] for k in ("intent", "binding_id", "client", "mode")
                ),
                409,
                "INTENT_CONFLICT",
            )
        i = old["id"] if old else ident()
        if not old:
            query(
                c,
                "insert into runs(id,pid,binding_id,uid,device_id,client,session_key,intent_key,intent,mode,state,summary,created,seen) values(:i,:p,:binding_id,:u,:d,:client,:session,:intent_key,:intent,:mode,'OPEN','{}',:t,:t)",
                i=i,
                p=pid,
                u=uid,
                d=device,
                t=now(),
                **b,
            )
            if b.get("base_sha"):
                query(
                    c, "update runs set base_sha=:s where id=:i", s=b["base_sha"], i=i
                )
            if b.get("task_id"):
                work.bind(c, pid, uid, device, i, b["task_id"])
        active = [
            {k: t[k] for k in ("id", "name", "intent", "repo", "branch", "client")}
            for t in board(c, pid)
            if t["state"] == "OPEN" and t["id"] != i
        ]
        return result(
            dict(
                run_id=i,
                active=active,
                candidates=work.candidate(c, pid, b["binding_id"], uid),
                sync=sync,
                task_id=b.get("task_id"),
            ),
            old["version"] if old else 1,
        )
    i = b["run_id"]
    row = one(c, "select * from runs where id=:i and pid=:p", i=i, p=pid)
    require(row, 404, "NOT_FOUND")
    if a == "run.get":
        item = next(t for t in board(c, pid) if t["id"] == i)
        history = rows(
            c,
            "select seq,summary,created from progress where run_id=:i order by seq",
            i=i,
        )
        for e in history:
            e["summary"] = json.loads(e["summary"])
        return result(
            dict(run=item, summary=item["summary"], lease=None, history=history),
            row["version"],
        )
    require(
        row["uid"] == uid and (not device or row["device_id"] == device),
        403,
        "FORBIDDEN",
    )
    require(row["state"] == "OPEN", 409, "RUN_INACTIVE")
    version = row["version"]
    if a == "run.heartbeat":
        require(b["generation"] == 0)
        query(c, "update runs set seen=:t where id=:i", t=now(), i=i)
        return result(dict(run_id=i, expires_at=now() + 180), version)
    if a == "progress.report":
        require(
            b["seq"] > row["seq"] and b["generation"] == 1, 409, "SEQUENCE_CONFLICT"
        )
        for f in b["files"]:
            require(not f["path"].startswith("/") and ".." not in f["path"].split("/"))
        args = dict(i=i, s=b["seq"], m=dump(b), t=now())
        query(c, "insert into progress values(:i,:s,:m,:t)", **args)
        query(
            c,
            "update runs set seq=:s,summary=:m,seen=:t,version=version+1 where id=:i",
            **args,
        )
        return result(dict(run_id=i, seq=b["seq"], outside_scope=None), version + 1)
    require(v == version, 409, "VERSION_CONFLICT")
    require(not b["commits"] and b["outcome"] != "submitted")
    query(
        c,
        "update runs set state='ENDED',summary=:m,ended=:t,seen=:t,version=version+1 where id=:i",
        m=dump({**b, "files": json.loads(row["summary"]).get("files", [])}),
        t=now(),
        i=i,
    )
    work.finish(c, row, b)
    return result(dict(run_id=i, state="ENDED", released=True), version + 1)


@app.post("/api/v1/projects/{pid}/commands")
def commands(pid: str, request: Request, body: dict):
    a, b, v = body.get("action"), body.get("payload"), body.get("expected_version")
    require(
        isinstance(a, str) and a in spec and Draft202012Validator(spec[a]).is_valid(b)
    )
    cas = a in work.cas or a in ("project.configure", "member.set", "run.end")
    require(
        set(body)
        == ({"action", "payload", "expected_version"} if cas else {"action", "payload"})
        and (not cas or type(v) is int)
    )
    profile = None
    validated = {}
    remote = None
    if a in ("project.configure", "task.review", "task.confirm") or (
        a == "run.start" and not profiles.fixture()
    ):
        with transaction() as c:
            who, _ = auth(c, request, pid, a)
            proj = project(c, pid, who)
            if a == "project.configure":
                require("configure" in proj["grants"], 403, "FORBIDDEN")
                require(proj["creator"] == who, 403, "FORBIDDEN")
                candidates = list(b["bindings"].values())
                require(len(candidates) <= 20)
            elif a == "run.start":
                require("execute" in proj["grants"], 403, "FORBIDDEN")
                current = next(
                    (
                        x
                        for x in bindings(c, pid)
                        if x["id"] == b["binding_id"] and x["verified"]
                    ),
                    None,
                )
                require(current, 409, "VERIFY_REPO_FIRST")
            else:
                doc, t = work.find(c, pid, b)
                require(doc["owner"] == who, 403, "FORBIDDEN")
                repo = next(
                    (x for x in bindings(c, pid) if x["id"] == t["binding_id"]), None
                )
                require(repo, 409, "VERIFY_REPO_FIRST")
                number = b.get("number") or (t.get("review") or {}).get("number")
            profile = (
                profiles.owner(c, proj)
                if a == "run.start"
                or (a == "project.configure" and candidates)
                or a == "task.review"
                or (a == "task.confirm" and t["kind"] == "code")
                else None
            )
        if profile or profiles.fixture():
            with profiles.connection(profile):
                if a == "project.configure":
                    for item in candidates:
                        require(isinstance(item, dict))
                        repo, branch = item.get("repo"), item.get("branch")
                        require(gerrit.valid(repo) and gerrit.valid(branch))
                        validated[(repo, branch)] = gerrit.verify(repo, branch)
                elif a == "run.start":
                    remote = gerrit.verify(current["repo"], current["branch"])
                elif a == "task.review" or t["kind"] == "code":
                    require(number, 409, "CHANGE_REQUIRED")
                    remote = gerrit.change(repo["repo"], repo["branch"], number)
    with transaction() as c:
        lock(c, pid)
        uid, d = auth(c, request, pid, a)
        p = project(c, pid, uid)
        if profile:
            lock(c, "profile:" + profile["uid"])
            require(
                profiles.owner(c, p)["generation"] == profile["generation"],
                409,
                "VERSION_CONFLICT",
            )
        if a == "project.get":
            return result(
                dict(
                    project=p, bindings=bindings(c, pid), grants=p["grants"], sync=sync
                ),
                p["version"],
            )
        admin = a in ("project.configure", "member.set")
        if admin:
            require("configure" in p["grants"], 403, "FORBIDDEN")
        elif a not in ("run.get", "device.revoke", "work.list", "accept.get"):
            require("execute" in p["grants"], 403, "FORBIDDEN")
        expire(c, pid)

        def execute():
            if admin:
                require(v == p["version"], 409, "VERSION_CONFLICT")
                return configure(c, p, a, b, validated)
            if a.startswith("device."):
                return devices(c, uid, pid, a, b)
            require(p["enabled"] or a == "run.get", 409, "ARCHIVED")
            if a.startswith(("task.", "req.", "idea.", "accept.")) or a in (
                "work.list",
                "run.bind",
            ):
                require(not d or a in work.machine, 403, "FORBIDDEN")
                return work.handle(c, pid, uid, d and d["id"], a, b, v, remote)
            if a == "run.start" and remote:
                query(
                    c,
                    "update bindings set verified=:verified,head=:head,authority=:authority where id=:i and pid=:p",
                    i=b["binding_id"],
                    p=pid,
                    **remote,
                )
            return run(c, pid, uid, d and d["id"], a, b, v)

        if a in ("run.get", "work.list", "accept.get"):
            return execute()
        return write(c, request, d["id"] if d else uid, uid, pid, a, body, execute)


@app.get("/api/v1/projects/{pid}/gerrit")
def discover(pid: str, request: Request, repo: str | None = None):
    with transaction() as c:
        uid, _ = auth(c, request)
        proj = project(c, pid, uid)
        require(
            proj["creator"] == uid and "configure" in proj["grants"], 403, "FORBIDDEN"
        )
        profile = profiles.owner(c, proj)
    with profiles.connection(profile):
        return result(
            dict(branches=gerrit.heads(repo))
            if repo
            else dict(projects=gerrit.projects())
        )


@app.get("/api/v1/me/repositories")
def my_repositories(request: Request, repo: str | None = None):
    with transaction() as c:
        uid, _ = auth(c, request)
        profile = profiles.load(c, uid)
        require(profile and profile["tested"], 409, "PROFILE_REQUIRED")
    with profiles.connection(profile):
        return result(
            dict(branches=gerrit.heads(repo))
            if repo
            else dict(projects=gerrit.projects())
        )


profiles.routes(app, auth, result)


app.mount(
    "/", StaticFiles(directory=root.parent / "web/dist", html=True, check_dir=False)
)
