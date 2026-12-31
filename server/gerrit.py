"""Local deployment: explicit per-account Gerrit identity, read-only."""

import json
import os
import re
import shlex
import subprocess
import sys
from contextvars import ContextVar

from fastapi import HTTPException

from .store import now

identity = ContextVar("identity", default=None)


def fail(code, status=422):
    raise HTTPException(status, code)


def settings():
    remote = identity.get()[0] if identity.get() else None
    if not remote:
        return None
    if not re.fullmatch(r"[a-zA-Z0-9_.]+@[a-zA-Z0-9.-]+:[0-9]{1,5}", remote):
        fail("GERRIT_CONFIG", 503)
    return remote


def valid(s):
    return (
        isinstance(s, str)
        and len(s) < 201
        and ".." not in s
        and re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*", s
        )
    )


def allowed(repo):
    if not valid(repo) or repo not in os.getenv("GERRIT_PROJECTS", "").split(","):
        fail("REPO_NOT_ALLOWED")


def ssh_options():
    opts = [
        "ssh",
        "-oControlMaster=no",
        "-oControlPath=none",
        "-i",
        identity.get()[1],
        "-oIdentitiesOnly=yes",
        "-oIdentityAgent=none",
        "-oBatchMode=yes",
        "-oStrictHostKeyChecking=yes",
        "-oConnectTimeout=5",
        "-oForwardAgent=no",
    ]
    if sys.platform == "darwin" and identity.get()[2] == "local":
        opts.append("-oUseKeychain=yes")
    return opts


def read(args):
    try:
        result = subprocess.run(
            args,
            cwd="/",
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=12,
            text=True,
            env={
                **{
                    k: os.environ[k]
                    for k in ["HOME", "PATH", "SSH_AUTH_SOCK", "USER", "LANG"]
                    if k in os.environ
                },
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_SSH_COMMAND": shlex.join(ssh_options()),
            },
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        fail("GERRIT_UNAVAILABLE", 503)
    if result.returncode:
        fail(
            "GERRIT_DENIED"
            if "Permission denied" in result.stderr
            else "GERRIT_UNAVAILABLE",
            503,
        )
    return result.stdout


def check_identity():
    name, port = settings().rsplit(":", 1)
    cfg = read([*ssh_options(), "-G", "-p", port, name])
    files = [
        x.split(" ", 1)[1] for x in cfg.splitlines() if x.startswith("identityfile ")
    ]
    if files != [identity.get()[1]]:
        fail("AMBIGUOUS_IDENTITY", 503)


def ssh(*args):
    if not settings():
        fail("GERRIT_CONFIG", 503)
    name, port = settings().rsplit(":", 1)
    return read([*ssh_options(), "-p", port, name, "gerrit", *args])


def projects():
    result = []
    for name in os.getenv("GERRIT_PROJECTS", "").split(","):
        if (
            name
            and valid(name)
            and name in ssh("ls-projects", "--prefix", name).splitlines()
        ):
            result.append(name)
    return result


def heads(repo):
    allowed(repo)
    if not settings():
        fail("GERRIT_CONFIG", 503)
    lines = read(
        ["git", "ls-remote", "--heads", "ssh://" + settings() + "/" + repo]
    ).splitlines()
    return {
        x.split()[1][11:]: x.split()[0]
        for x in lines
        if re.fullmatch(r"[a-f0-9]{40,64}\s+refs/heads/\S+", x)
    }


def verify(repo, branch):
    if not valid(branch):
        fail("INVALID_BRANCH")
    if not settings():
        if os.getenv("GERRIT_MODE") == "fixture":
            return {"verified": now(), "head": "0" * 40, "authority": "fixture"}
        fail("GERRIT_CONFIG", 503)
    sha = heads(repo).get(branch)
    if not sha:
        fail("BRANCH_UNKNOWN")
    return dict(verified=now(), head=sha, authority=settings().split("@")[1])


def change(repo, branch, number):
    allowed(repo)
    if not valid(branch) or not re.fullmatch("[1-9][0-9]{0,11}", str(number)):
        fail("INVALID_INPUT")
    out = ssh(
        "query",
        "--format=JSON",
        "--current-patch-set",
        f"project:{repo}",
        f"branch:{branch}",
        f"change:{number}",
    )
    for line in out.splitlines():
        x = json.loads(line)
        if (
            x.get("project") == repo
            and x.get("branch") == branch
            and str(x.get("number")) == str(number)
        ):
            ps = x.get("currentPatchSet", {})
            if not ps.get("revision"):
                break
            return dict(
                number=str(number),
                change_id=x["id"],
                sha=ps["revision"],
                ps=ps["number"],
                status=x["status"],
                checked=now(),
            )
    fail("CHANGE_UNKNOWN")
