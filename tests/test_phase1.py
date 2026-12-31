import datetime
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

os.environ.pop("GERRIT_ENDPOINT", None)
os.environ["GERRIT_MODE"] = "fixture"
tmp = tempfile.TemporaryDirectory()
pg = os.environ.get("TEST_DATABASE_URL")
if pg:
    db = create_engine(pg)
    schema = "test_" + uuid.uuid4().hex
    with db.begin() as c:
        c.execute(text("create schema " + schema))
    os.environ["DATABASE_URL"] = pg + "?options=-csearch_path%3D" + schema
else:
    os.environ["DATABASE_URL"] = "sqlite:///" + tmp.name + "/test.db"
from server.api import app  # noqa: E402
from server.store import add_user, engine, query, transaction  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def database():
    command.upgrade(Config("alembic.ini"), "head")
    yield
    engine.dispose()
    if pg:
        with db.begin() as c:
            c.execute(text("drop schema " + schema + " cascade"))
    tmp.cleanup()


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()["data"]


def post(c, path, body, key=None):
    return c.post(
        "/api/v1/" + path,
        json=body,
        headers={"Idempotency-Key": key or uuid.uuid4().hex},
    )


def cmd(c, p, a, b, v=None):
    data = {"action": a, "payload": b}
    if v:
        data["expected_version"] = v
    return post(c, "projects/" + p + "/commands", data)


def first():
    c = TestClient(app)
    pw = uuid.uuid4().hex
    result = ok(
        post(c, "session", dict(setup=True, login="user1", name="小林", password=pw))
    )
    c.headers["X-CSRF-Token"] = result["csrf"]
    return c, pw


@pytest.fixture(scope="module")
def account(database):
    c, pw = first()
    with transaction() as db:
        add_user(db, "user2", "小周", pw)
    b = TestClient(app)
    b.headers["X-CSRF-Token"] = ok(
        post(b, "session", dict(login="user2", password=pw))
    )["csrf"]
    return c, b


def test_setup(account):
    c, b = account
    assert post(c, "session", {"setup": True}).status_code == 409
    assert (
        b.post("/api/v1/projects", json={}, headers={"X-CSRF-Token": "bad"}).status_code
        == 403
    )
    assert c.get("/health/ready").status_code == 200


def test_duplicate(account):
    c, b = account

    def create(_):
        return ok(post(c, "projects", dict(name="测试", slug="alpha"), "same"))["id"]

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(create, range(2)))
    assert ids[0] == ids[1]
    assert (
        post(c, "projects", dict(name="其他", slug="beta"), "same").status_code == 409
    )
    assert b.get("/api/v1/projects/" + ids[0] + "/board").status_code == 404


def test_team(account):
    c, b = account
    p = ok(post(c, "projects", dict(name="权限", slug="team")))["id"]
    assert (
        cmd(c, p, "member.set", dict(user_id="user1", grants=[]), 1).status_code == 409
    )
    ok(cmd(c, p, "member.set", dict(user_id="user2", grants=["read"]), 1))
    assert (
        cmd(
            b, p, "member.set", dict(user_id="user2", grants=["read", "configure"]), 2
        ).status_code
        == 403
    )
    assert (
        cmd(c, p, "member.set", dict(user_id="user2", grants=[]), 1).status_code == 409
    )
    assert ok(b.get("/api/v1/projects/" + p + "/board"))["items"] == []
    ok(cmd(c, p, "member.set", dict(user_id="user2", grants=[]), 2))
    assert b.get("/api/v1/projects/" + p + "/board").status_code == 404


def test_device(account):
    c, b = account
    p = ok(post(c, "projects", dict(name="测试", slug="device")))["id"]
    q = ok(post(c, "projects", dict(name="第二项目", slug="other")))["id"]
    ok(
        cmd(
            c,
            p,
            "project.configure",
            dict(bindings={"1": dict(repo="api", branch="main")}, enabled=True),
            1,
        )
    )
    bid = ok(cmd(c, p, "project.get", {}))["bindings"][0]["id"]
    issue = ok(
        cmd(
            c,
            p,
            "device.issue",
            dict(
                label="mac",
                expires_at=(
                    datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=1)
                ).isoformat(),
                actions=[
                    "run.start",
                    "run.get",
                    "run.end",
                    "run.heartbeat",
                    "progress.report",
                    "project.get",
                ],
            ),
        )
    )
    d = TestClient(app, headers={"Authorization": "Bearer " + issue["token"]})
    assert cmd(d, q, "project.get", {}).status_code == 403
    assert (
        cmd(d, p, "member.set", dict(user_id="user1", grants=[]), 2).status_code == 403
    )

    def start(_):
        return ok(
            cmd(
                d,
                p,
                "run.start",
                dict(
                    binding_id=bid,
                    client="CLI",
                    session="s",
                    intent_key="i",
                    intent="测试登记",
                    mode="work",
                ),
            )
        )["run_id"]

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(start, range(2)))
    assert len(set(ids)) == 1
    i = ids[0]
    ok(cmd(d, p, "run.heartbeat", dict(run_id=i, generation=0)))
    ok(
        cmd(
            d,
            p,
            "progress.report",
            dict(
                run_id=i,
                generation=1,
                seq=1,
                done="检查",
                remaining="无",
                risks="无",
                files=[],
            ),
        )
    )
    assert len(ok(c.get("/api/v1/projects/" + p + "/board"))["items"]) == 1
    end = dict(
        run_id=i,
        outcome="completed",
        done="完成",
        remaining="无",
        next="无",
        risks="无",
        commits=[],
    )
    assert cmd(d, p, "run.end", end, 1).status_code == 409
    ok(cmd(d, p, "run.end", end, 2))
    assert cmd(d, p, "run.heartbeat", dict(run_id=i, generation=0)).status_code == 409
    i = start(0)
    with transaction() as db:
        query(db, "update runs set seen=seen-181 where id=:i", i=i)
    assert ok(cmd(d, p, "run.get", dict(run_id=i)))["run"]["state"] == "LOST"
    assert cmd(d, p, "run.heartbeat", dict(run_id=i, generation=0)).status_code == 409
    ok(cmd(c, p, "device.revoke", dict(device_id=issue["device_id"])))
    assert cmd(d, p, "project.get", {}).status_code == 401
    with transaction() as db:
        assert all(
            issue["token"] not in r[0] for r in query(db, "select result from requests")
        )


def test_real_launcher(account):
    import socket
    import subprocess
    import sys
    import threading
    import time

    import uvicorn

    c, _ = account
    p = ok(post(c, "projects", dict(name="CLI", slug="launch")))["id"]
    ok(
        cmd(
            c,
            p,
            "project.configure",
            dict(enabled=True, bindings={"1": dict(repo="team/api", branch="master")}),
            1,
        )
    )
    binding = ok(cmd(c, p, "project.get", {}))["bindings"][0]["id"]
    issue = ok(
        cmd(
            c,
            p,
            "device.issue",
            dict(
                label="cli",
                expires_at=(
                    datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=1)
                ).isoformat(),
                actions=[
                    "project.get",
                    "run.start",
                    "run.get",
                    "run.heartbeat",
                    "run.end",
                ],
            ),
        )
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        th = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        th.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.02)
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ["DATABASE_URL", "TEST_DATABASE_URL", "COLLAB_PASSWORD"]
            }
            env.update(
                COLLAB_URL=f"http://127.0.0.1:{sock.getsockname()[1]}",
                COLLAB_TOKEN=issue["token"],
            )
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "client.collab",
                    "exec",
                    "--binding",
                    binding,
                    "--intent",
                    "检查下载超时",
                    "--",
                    sys.executable,
                    "-c",
                    'import os,sys;assert os.getenv("COLLAB_RUN_ID") and not os.getenv("COLLAB_TOKEN");input();sys.exit(7)',
                ],
                env=env,
                stdin=subprocess.PIPE,
            )

            def board():
                return ok(c.get("/api/v1/projects/" + p + "/board"))["items"]

            try:
                for _ in range(60):
                    if board():
                        break
                    time.sleep(0.05)
                assert board()[0]["state"] == "OPEN"
                proc.communicate(b"go\n", timeout=8)
                assert proc.returncode == 7
                assert board()[0]["summary"]["outcome"] == "failed"
                assert board()[0]["state"] == "ENDED"
            finally:
                if proc.poll() is None:
                    proc.terminate()
        finally:
            server.should_exit = True
            th.join(3)


def test_two_personal_profiles(account, monkeypatch, tmp_path):
    from cryptography.fernet import Fernet

    from server import gerrit, profiles

    key = tmp_path / "key"
    key.write_bytes(Fernet.generate_key())
    key.chmod(0o600)
    monkeypatch.setenv("COLLAB_KEY_FILE", str(key))
    monkeypatch.setenv("GERRIT_ENDPOINT", "test.invalid:29418")
    monkeypatch.setattr(gerrit, "check_identity", lambda: None)
    used = []
    monkeypatch.setattr(gerrit, "ssh", lambda *args: "version")

    def branches(repo):
        used.append(gerrit.settings())
        return {"master": "2" * 40}

    monkeypatch.setattr(gerrit, "heads", branches)
    a, b = account
    for n, x in enumerate((a, b)):
        assert not ok(x.get("/api/v1/me/gerrit"))["configured"]
        assert (
            post(
                x,
                "projects",
                dict(name="demo", slug=f"pending{n}", repo="r", branch="master"),
            ).status_code
            == 409
        )
        r = ok(post(x, "me/gerrit", dict(op="save", account="dev" + str(n))))
        assert "secret" not in r and r["public_key"].startswith("ssh-rsa ")
        ok(post(x, "me/gerrit", {"op": "test"}))
        project = ok(
            post(
                x,
                "projects",
                dict(name="demo", slug=f"demo{n}", repo="r", branch="master"),
            )
        )
        assert used[-1] == f"dev{n}@test.invalid:29418"
        assert gerrit.settings() is None
        assert (
            post(
                x,
                "projects",
                dict(name="missing", slug="missing", repo="r", branch="bad"),
            ).status_code
            == 422
        )
    assert "dev1" not in a.get("/api/v1/me/gerrit").text
    ok(post(b, "me/gerrit", {"op": "remove"}))
    assert not ok(b.get("/api/v1/projects/" + project["id"] + "/board"))["bindings"][0][
        "verified"
    ]
    assert ok(a.get("/api/v1/me/gerrit"))["tested"]
    aid = ok(a.get("/api/v1/session"))["user"]["id"]
    with transaction() as db:
        assert profiles.load(db, aid)["secret"].startswith("gAAAA")


def test_requirement(account):
    c, b = account
    p = ok(post(c, "projects", dict(name="需求", slug="workflow")))["id"]
    ok(
        cmd(
            c,
            p,
            "project.configure",
            dict(enabled=True, bindings={"1": dict(repo="api", branch="master")}),
            1,
        )
    )
    bid = ok(cmd(c, p, "project.get", {}))["bindings"][0]["id"]
    ok(cmd(c, p, "member.set", dict(user_id="user2", grants=["read", "execute"]), 2))

    def req():
        return ok(cmd(c, p, "work.list", {}))["requirements"][0]

    spec = dict(
        title="核验",
        goal="目标",
        excluded="禁止推送",
        priority="P2",
        criteria=[dict(key="C1", expected="核对", method="检查")],
    )
    idea = ok(cmd(c, p, "idea.create", dict(title="调研")))["idea_id"]
    q = ok(cmd(c, p, "req.draft", spec))["req_id"]
    ok(
        cmd(
            c,
            p,
            "idea.decide",
            dict(idea_id=idea, operation="link", reason="采纳", req_id=q),
            1,
        )
    )
    tid = ok(
        cmd(
            c,
            p,
            "task.propose",
            dict(
                req_id=q,
                binding_id=bid,
                title="调研",
                kind="research",
                required=True,
                deliverable="报告",
                item_keys=["C1"],
                dependencies=[],
            ),
        )
    )["task_id"]
    publish = dict(req_id=q, spec=spec, task_ids=[tid], base_rev=0)
    assert cmd(b, p, "req.publish", publish, 2).status_code == 403
    ok(cmd(c, p, "req.publish", publish, 2))
    assert req()["status"] == "READY"
    for outcome in ["fail", "pass"]:
        start = dict(
            session="ctx",
            intent_key=tid,
            intent="核验",
            client="test",
            mode="read",
            task_id=tid,
            binding_id=bid,
        )
        i = ok(cmd(b, p, "run.start", start))["run_id"]
        assert cmd(c, p, "run.start", start).status_code == 409
        assert req()["status"] == "ACTIVE"
        ok(
            cmd(
                b,
                p,
                "run.end",
                dict(
                    run_id=i,
                    outcome="research",
                    done="结论",
                    remaining="无",
                    risks="无",
                    next="验收",
                    commits=[],
                ),
                1,
            )
        )
        ok(
            cmd(
                c,
                p,
                "task.confirm",
                dict(task_id=tid, reason="记录通过"),
                req()["tasks"][-1]["version"],
            )
        )
        d = req()
        assert d["status"] == "VERIFY"
        close = dict(req_id=q, snapshot_id=d["snapshot_id"])
        assert cmd(c, p, "accept.close", close, d["version"]).status_code == 409
        vote = ok(
            cmd(
                c,
                p,
                "accept.vote",
                dict(
                    snapshot_id=d["snapshot_id"],
                    item_key="C1",
                    outcome=outcome,
                    notes="验证",
                    task_ids=[tid],
                    evidence_ids=[],
                ),
                d["version"],
            )
        )
        if outcome == "fail":
            assert req()["status"] == "READY"
            tid = vote["rework_ids"][0]
    assert cmd(b, p, "accept.close", close, req()["version"]).status_code == 403
    ok(cmd(c, p, "accept.close", close, req()["version"]))
    assert req()["status"] == "DONE"


def test_review_gate(account, monkeypatch):
    from server import gerrit

    c, _ = account
    p = ok(post(c, "projects", dict(name="评审", slug="reviews")))["id"]
    ok(
        cmd(
            c,
            p,
            "project.configure",
            dict(enabled=True, bindings={"1": dict(repo="api", branch="master")}),
            1,
        )
    )
    bid = ok(cmd(c, p, "project.get", {}))["bindings"][0]["id"]
    spec = dict(
        title="重试",
        goal="幂等",
        excluded="无",
        priority="P2",
        criteria=[dict(key="A", expected="一次", method="测试")],
    )
    q = ok(cmd(c, p, "req.draft", spec))["req_id"]
    t = ok(
        cmd(
            c,
            p,
            "task.propose",
            dict(
                req_id=q,
                binding_id=bid,
                title="开发",
                kind="code",
                required=True,
                deliverable="代码",
                item_keys=["A"],
                dependencies=[],
            ),
        )
    )["task_id"]
    ok(cmd(c, p, "req.publish", dict(req_id=q, spec=spec, task_ids=[t], base_rev=0), 2))
    i = ok(
        cmd(
            c,
            p,
            "run.start",
            dict(
                session="s",
                intent_key="i",
                intent="开发",
                client="codex",
                mode="work",
                task_id=t,
                binding_id=bid,
            ),
        )
    )["run_id"]
    ok(
        cmd(
            c,
            p,
            "run.end",
            dict(
                run_id=i,
                outcome="completed",
                done="测试通过",
                remaining="无",
                risks="无",
                next="核对",
                commits=[],
            ),
            1,
        )
    )

    def task():
        return ok(cmd(c, p, "work.list", {}))["requirements"][0]["tasks"][0]

    review = dict(status="NEW", sha="a" * 40, number="13", change_id="I" + "2" * 40)
    monkeypatch.setattr(gerrit, "change", lambda *args: review)
    ok(cmd(c, p, "task.review", dict(task_id=t, number="13"), task()["version"]))

    def confirm(sha):
        return cmd(
            c,
            p,
            "task.confirm",
            dict(task_id=t, reason="测试通过", tested_sha=sha),
            task()["version"],
        )

    assert confirm("a" * 40).status_code == 409
    review.update(status="MERGED", sha="b" * 40)
    assert confirm("a" * 40).status_code == 409
    ok(cmd(c, p, "task.review", dict(task_id=t, number="13"), task()["version"]))
    ok(confirm("b" * 40))
    assert task()["state"] == "DELIVERED"
