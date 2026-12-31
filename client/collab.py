"""Activity registration only. Never relays prompts, command arguments or output."""

import argparse
import getpass
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib import error, parse, request

config = Path.home() / ".config/collab/endpoint"


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def call(url, token, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = request.Request(
        url + "/api/v1/" + path,
        data,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Idempotency-Key": str(uuid.uuid4()),
        },
    )
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    for attempt in range(3):
        try:
            with opener.open(req, timeout=20) as f:
                return json.load(f)["data"]
        except error.HTTPError as e:
            if e.code != 503:
                raise RuntimeError(
                    f"请求失败 HTTP {e.code} {json.load(e).get('error', {}).get('code', '')}"
                ) from None
        except (OSError, TimeoutError):
            pass
        if attempt < 2:
            time.sleep(0.4 * (attempt + 1))
    raise RuntimeError("平台不可用")


def endpoint(args):
    url = (
        getattr(args, "url", None)
        or os.getenv("COLLAB_URL")
        or (config.read_text().strip() if config.exists() else "http://127.0.0.1:8100")
    )
    u = parse.urlsplit(url)
    if (
        u.hostname not in ("127.0.0.1", "localhost")
        or u.scheme not in ("http", "https")
        or u.username
        or u.query
        or u.fragment
        or u.path.strip("/")
    ):
        raise RuntimeError("仅支持本地平台地址")
    return url.rstrip("/")


def choose(bindings, bid):
    bindings = [
        b for b in bindings if b.get("verified") and (not bid or b["id"] == bid)
    ]
    if bid and all(b["authority"] == "fixture" for b in bindings):
        available = bindings
    else:
        remote = subprocess.run(
            ["git", "remote", "get-url", "--", os.getenv("COLLAB_REMOTE", "origin")],
            capture_output=True,
            text=True,
        )
        if remote.returncode:
            raise RuntimeError("请在仓库内运行，或指定 --binding")
        location = remote.stdout.strip().removesuffix(".git")
        repo = (
            parse.urlsplit(location).path
            if "://" in location
            else location.split(":", 1)[-1]
        ).lstrip("/")
        parsed = parse.urlsplit(location)
        host = (
            parsed.hostname if parsed.scheme else location.split(":")[0].split("@")[-1]
        )
        if parsed.scheme == "ssh":
            host = f"{host}:{parsed.port or 22}"
        available = [
            b
            for b in bindings
            if b["repo"] == repo
            and (
                b["authority"] == host
                or (parsed.scheme == "https" and b["authority"].split(":")[0] == host)
            )
        ]
    if len(available) != 1:
        raise RuntimeError("仓库未匹配或存在多个分支，请用 doctor 查看并指定 --binding")
    return available[0]["id"]


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("login").add_argument("--url")
    sub.add_parser("doctor")
    sub.add_parser("work")
    sub.add_parser("mcp")
    for op in ("exec", "start"):
        p = sub.add_parser(op)
        p.add_argument("--intent", help="可共享的任务摘要，不要传完整提示词")
        p.add_argument("--binding")
        p.add_argument("--task")
        p.add_argument("--client")
        p.add_argument("--session")
        p.add_argument("--key")
        p.add_argument("--read", action="store_true")
        if op == "exec":
            p.add_argument("command", nargs=argparse.REMAINDER)
    for op in ("heartbeat", "end", "progress"):
        p = sub.add_parser(op)
        p.add_argument("run_id")
        if op != "heartbeat":
            p.add_argument("--done", required=True)
        if op == "progress":
            p.add_argument("--file", action="append", default=[])
    args = parser.parse_args()
    url = endpoint(args)
    token = os.environ.get("COLLAB_TOKEN")
    if args.op == "login":
        token = getpass.getpass("设备令牌: ").strip()
    elif not token:
        import keyring

        token = keyring.get_password("collab", url)
    if not token:
        raise RuntimeError("请先 login 或设置 COLLAB_TOKEN")
    projects = call(url, token, "projects")["items"]
    if len(projects) != 1:
        raise RuntimeError("设备必须绑定单个项目")
    proj = projects[0]
    if args.op == "login":
        import keyring

        keyring.set_password("collab", url, token)
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(url)
    if args.op in ("doctor", "login"):
        print(
            json.dumps(
                dict(
                    project=proj["name"],
                    bindings=proj["bindings"],
                    mode="project-registration",
                ),
                ensure_ascii=False,
            )
        )
        return

    def cmd(action, payload, v=None):
        body = {"action": action, "payload": payload}
        if v is not None:
            body["expected_version"] = v
        return call(url, token, "projects/" + proj["id"] + "/commands", body)

    def begin(intent, client, session, key, read=False, task=None, bid=None):
        binding = choose(proj["bindings"], bid)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True
        )
        extra = {"task_id": task} if task else {}
        if head.returncode == 0:
            extra["base_sha"] = head.stdout.strip()
        return cmd(
            "run.start",
            dict(
                binding_id=binding,
                session=session,
                intent_key=key,
                intent=intent,
                client=client,
                mode="read" if read else "work",
                **extra,
            ),
        )

    if args.op == "work":
        print(json.dumps(cmd("work.list", {}), ensure_ascii=False))
        return
    if args.op == "mcp":
        from mcp.server.fastmcp import FastMCP

        mcp = FastMCP("collab")

        @mcp.tool()
        def start(
            intent: str,
            session: str,
            intent_key: str,
            read: bool = False,
            task_id: str | None = None,
            binding_id: str | None = None,
        ) -> dict[str, object]:
            """Register one sanitized intent before work. Returns other active work."""
            return begin(intent, "MCP", session, intent_key, read, task_id, binding_id)

        @mcp.tool()
        def work(
            action: str, payload: dict, expected_version: int | None = None
        ) -> dict[str, object]:
            """List or propose work. Never approve, close or change credentials."""
            if action not in {
                "project.get",
                "work.list",
                "idea.create",
                "req.draft",
                "task.propose",
                "task.claim",
                "run.bind",
                "task.rework",
                "run.get",
                "run.heartbeat",
                "run.end",
                "progress.report",
            }:
                raise ValueError("Action not permitted")
            return cmd(action, payload, expected_version)

        mcp.run(transport="stdio")
        return

    def end(i, msg, outcome):
        run = cmd("run.get", {"run_id": i})["run"]
        return cmd(
            "run.end",
            dict(
                run_id=i,
                outcome=outcome,
                done=msg,
                remaining="未声明",
                risks="未声明",
                next="待用户确认",
                commits=[],
            ),
            run["version"],
        )

    if args.op == "end":
        print(json.dumps(end(args.run_id, args.done, "completed")))
        return
    if args.op == "heartbeat":
        print(json.dumps(cmd("run.heartbeat", dict(run_id=args.run_id, generation=0))))
        return
    if args.op == "progress":
        run = cmd("run.get", {"run_id": args.run_id})["run"]
        files = [{"path": f, "added": 0, "removed": 0} for f in args.file]
        print(
            json.dumps(
                cmd(
                    "progress.report",
                    dict(
                        run_id=args.run_id,
                        generation=1,
                        seq=run["seq"] + 1,
                        files=files,
                        done=args.done,
                        remaining="未声明",
                        risks="未声明",
                    ),
                )
            )
        )
        return
    command = getattr(args, "command", [])
    if command[:1] == ["--"]:
        command = command[1:]
    if not command and args.op == "exec":
        parser.error("需要 -- 后的启动命令")
    if args.task and not args.intent:
        items = cmd("work.list", {})["requirements"]
        matches = [
            (r, t)
            for r in items
            for t in r["tasks"]
            if t["id"] == args.task and t["published"]
        ]
        if len(matches) != 1:
            raise RuntimeError("没有找到对应的已发布任务")
        req, task = matches[0]
        args.intent = f"REQ-{req['seq']} · {task['title']}"
        args.read = task["kind"] == "research"
        args.binding = task["binding_id"]
    if not args.intent:
        parser.error("至少需要 --intent 或 --task")
    start = begin(
        args.intent,
        args.client or (Path(command[0]).name if command else "Hook"),
        args.session or str(uuid.uuid4()),
        args.key or str(uuid.uuid4()),
        args.read,
        args.task,
        args.binding,
    )
    i = start["run_id"]
    print(
        json.dumps(start, ensure_ascii=False),
        file=sys.stderr if command else sys.stdout,
        flush=True,
    )
    if not command:
        return
    env = os.environ.copy()
    env.pop("COLLAB_TOKEN", None)
    env["COLLAB_RUN_ID"] = i
    if args.task:
        env["COLLAB_TASK_ID"] = args.task
    try:
        proc = subprocess.Popen(command, env=env)
    except OSError:
        end(i, "启动失败", "failed")
        raise
    try:
        while True:
            try:
                code = proc.wait(timeout=200)
                break
            except subprocess.TimeoutExpired:
                try:
                    cmd("run.heartbeat", dict(run_id=i, generation=0))
                except RuntimeError as e:
                    print(f"登记心跳失败，当前进程仍在运行：{e}", file=sys.stderr)
    except KeyboardInterrupt:
        if proc.poll() is None:
            proc.terminate()
        code = proc.wait()
    try:
        end(
            i,
            f"进程退出码 {code}，未验证交付结果",
            "completed" if code == 0 else "failed",
        )
    except RuntimeError as e:
        print(f"结束登记失败：{e}", file=sys.stderr)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as e:
        print(e, file=sys.stderr)
        sys.exit(6)
