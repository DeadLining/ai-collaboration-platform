"""Opt-in, single-repository, read-only Gerrit smoke; force an isolated local database."""

import os
import tempfile
from pathlib import Path

sandbox = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(sandbox.name) / "validation.db")
# ruff: noqa: E402
import asyncio
import datetime
import secrets
import subprocess

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from server import gerrit, profiles
from server.store import ident, now, transaction

root = Path.cwd()
number = os.environ["CHECK_NUMBER"]
project = os.environ["GERRIT_PROJECTS"]
branch = os.environ["CHECK_BRANCH"]
remote = os.getenv("COLLAB_REMOTE", "origin")
if not gerrit.valid(project) or not gerrit.valid(branch) or not gerrit.valid(remote):
    raise SystemExit("Specify one valid repository, branch and remote")
ref = f"refs/remotes/{remote}/{branch}"
repo = Path(os.environ["CHECK_REPO"]).resolve()
sha = subprocess.check_output(["git", "rev-parse", ref], cwd=repo, text=True).strip()
cid = subprocess.check_output(
    ["git", "log", "-1", "--format=%(trailers:key=Change-Id,valueonly)", sha],
    cwd=repo,
    text=True,
).strip()
from alembic import command
from alembic.config import Config

from server.store import engine

if (
    engine.dialect.name != "sqlite"
    or not os.environ["DATABASE_URL"].startswith("sqlite:////")
    or Path(engine.url.database).exists()
):
    raise SystemExit("Only a new temporary database is allowed")
command.upgrade(Config("alembic.ini"), "head")
import socket
import threading
import time

import uvicorn

from server.api import app

sock = socket.socket()
sock.bind(("127.0.0.1", 0))
srv = uvicorn.Server(uvicorn.Config(app, log_level="error"))
thread = threading.Thread(target=srv.run, kwargs={"sockets": [sock]}, daemon=True)
thread.start()
for _ in range(100):
    if srv.started:
        break
    time.sleep(0.03)
url = "http://127.0.0.1:" + str(sock.getsockname()[1])
web = httpx.Client(base_url=url + "/api/v1/", trust_env=False, timeout=30)
auth = web.post(
    "session",
    json=dict(
        setup=True, name="独立联调", login="sandbox", password=secrets.token_urlsafe(34)
    ),
).json()["data"]
uid = auth["user"]["id"]
web.headers.update({"X-CSRF-Token": auth["csrf"]})
conn = dict(
    uid=uid,
    account=os.environ["CHECK_ACCOUNT"],
    endpoint=profiles.endpoint(),
    key_type="local",
    public_key=profiles.local_public_key(),
    secret="",
    generation=ident(),
    tested=now(),
)
with transaction() as c:
    profiles.save(c, conn)
assert web.post("me/gerrit", json=dict(op="test")).status_code == 200
assert web.get("me/repositories").json()["data"]["projects"] == [
    os.environ["GERRIT_PROJECTS"]
]


def create(branch):
    return web.post(
        "projects",
        json=dict(
            name=project.split("/")[-1][:40],
            slug="smoke-test",
            repo=project,
            branch=branch,
        ),
        headers={"Idempotency-Key": ident()},
    )


assert create("missing-" + ident()).status_code == 422
pid = create(branch).json()["data"]["id"]
bind = web.get(f"projects/{pid}/board").json()["data"]["bindings"][0]
with profiles.connection(conn):
    assert gerrit.verify(bind["repo"], branch)["head"] == sha
    change = gerrit.change(bind["repo"], branch, number)
    assert (
        change["sha"] == sha
        and change["change_id"] == cid
        and change["status"] == "MERGED"
    )
print("remote verified", sha, cid, flush=True)


def cmd(a, b, v=None):
    body = dict(action=a, payload=b)
    if v is not None:
        body["expected_version"] = v
    r = web.post(
        f"projects/{pid}/commands", json=body, headers={"Idempotency-Key": ident()}
    )
    if r.status_code != 200:
        raise Exception((a, r.status_code, r.json().get("error", {}).get("code")))
    return r.json()["data"]


def req():
    return next(r for r in cmd("work.list", {})["requirements"] if r["id"] == qid)


async def launch(token):
    env = {"COLLAB_REMOTE": remote, "COLLAB_URL": url, "COLLAB_TOKEN": token}
    params = StdioServerParameters(
        command=str(root / "collab"), args=["mcp"], cwd=str(repo), env=env
    )
    async with stdio_client(params) as (rx, tx), ClientSession(rx, tx) as session:
        await session.initialize()
        print("MCP tools", [x.name for x in (await session.list_tools()).tools])

        async def tool(name, params):
            r = await session.call_tool(name, params)
            if r.isError:
                raise Exception(r.content[0].text[:180])
            return r.structuredContent

        res = await tool(
            "start",
            dict(
                intent=f"核对 {project} {branch} 与 Gerrit #{number}",
                session="phase2",
                intent_key=tid,
                read=True,
                task_id=tid,
            ),
        )
        i = res["run_id"]
        print("registered", i, req()["status"])
        assert req()["status"] == "ACTIVE"
        await tool(
            "work", dict(action="run.heartbeat", payload=dict(run_id=i, generation=0))
        )
        await tool(
            "work",
            dict(
                action="progress.report",
                payload=dict(
                    run_id=i,
                    generation=1,
                    seq=1,
                    files=[],
                    done="已检查分支和提交尾注",
                    remaining="比对评审",
                    risks="只读验证",
                ),
            ),
        )
        done = f"远端 {branch} 与本地 {ref} 一致。#{change['number']} PS{change['ps']} 已合入，{cid}，{sha}。"
        await tool(
            "work",
            dict(
                action="run.end",
                expected_version=2,
                payload=dict(
                    run_id=i,
                    outcome="research",
                    done=done,
                    remaining="无",
                    risks="未执行代码修改",
                    next="核验调研",
                    commits=[],
                ),
            ),
        )
        assert req()["tasks"][0]["state"] == "REPORT"


try:
    token = cmd(
        "device.issue",
        dict(
            label="一次性本机联调",
            expires_at=(
                datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=8)
            ).isoformat(),
            actions=[
                "project.get",
                "run.start",
                "run.heartbeat",
                "progress.report",
                "run.get",
                "run.end",
            ],
        ),
    )["token"]
    spec = dict(
        title="[联调] 核对目标分支与真实评审",
        priority="P2",
        goal="核实目标分支与 Gerrit 已合入变更的对应关系",
        excluded="不推送，不改业务代码。仅验证协作流程。",
        criteria=[
            dict(
                key="C1",
                expected=f"远端 SHA、Change-Id 与本地 {ref} 匹配",
                method="对照 git ls-remote 和 Gerrit query",
            )
        ],
    )
    idea = cmd("idea.create", dict(title=spec["title"]))["idea_id"]
    qid = cmd("req.draft", spec)["req_id"]
    cmd(
        "idea.decide",
        dict(idea_id=idea, operation="link", reason="联调", req_id=qid),
        1,
    )
    tid = cmd(
        "task.propose",
        dict(
            req_id=qid,
            binding_id=bind["id"],
            title=f"只读核对 #{number}",
            kind="research",
            required=True,
            deliverable="核验记录",
            item_keys=["C1"],
            dependencies=[],
        ),
    )["task_id"]
    cmd(
        "req.publish",
        dict(req_id=qid, base_rev=0, spec=spec, task_ids=[tid]),
        req()["version"],
    )
    print("REQ", req()["seq"], req()["status"])
    cli = subprocess.run(
        [
            str(root / "collab"),
            "exec",
            "--intent",
            "只读验证启动前登记",
            "--read",
            "--",
            "git",
            "rev-parse",
            ref,
        ],
        env={
            "COLLAB_REMOTE": remote,
            "COLLAB_URL": url,
            "COLLAB_TOKEN": token,
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
        },
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert cli.returncode == 0 and cli.stdout.strip() == sha, cli.stderr
    assert any(
        r["state"] == "ENDED" and r["source"] == "device"
        for r in web.get(f"projects/{pid}/board").json()["data"]["items"]
    )
    print("CLI auto registration and exit verified")
    asyncio.run(launch(token))
    cmd("task.review", dict(task_id=tid, number=number), req()["tasks"][0]["version"])
    assert req()["tasks"][0]["review"]["sha"] == sha
    cmd(
        "task.confirm",
        dict(task_id=tid, reason="自动核对远端与本地通过，非用户验收"),
        req()["tasks"][0]["version"],
    )
    d = req()
    print("delivery", d["status"])
    cmd(
        "accept.vote",
        dict(
            snapshot_id=d["snapshot_id"],
            item_key="C1",
            outcome="pass",
            notes="联调脚本验证三项一致，非人工业务验收",
            task_ids=[tid],
            evidence_ids=[],
        ),
        d["version"],
    )
    cmd(
        "accept.close", dict(req_id=qid, snapshot_id=d["snapshot_id"]), req()["version"]
    )
    assert req()["status"] == "DONE"
    print("closed", req()["seq"], req()["status"])
finally:
    srv.should_exit = True
    thread.join(3)
    web.close()
    engine.dispose()
    sandbox.cleanup()
