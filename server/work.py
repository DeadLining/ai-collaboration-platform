"""Requirement aggregates. Writers hold the existing per-project transaction lock."""

import json

from fastapi import HTTPException

from .store import dump, ident, now, one, query, rows

machine = {
    "work.list",
    "idea.create",
    "req.draft",
    "task.propose",
    "task.claim",
    "task.rework",
    "run.bind",
}
cas = {
    "idea.decide",
    "req.publish",
    "req.transition",
    "task.claim",
    "task.transfer",
    "task.confirm",
    "task.rework",
    "task.review",
    "accept.vote",
    "accept.close",
    "run.bind",
}


def check(ok, msg="INVALID_TRANSITION", code=409):
    if not ok:
        raise HTTPException(code, msg)


def result(data, v=None):
    return dict(ok=True, data=data, version=v)


def docs(c, pid):
    return [
        json.loads(i["doc"])
        for i in rows(
            c,
            "select doc from requirements where pid=:p order by updated desc,seq desc",
            p=pid,
        )
    ]


def find(c, pid, b):
    for doc in docs(c, pid):
        if b.get("req_id") == doc["id"] or (
            b.get("snapshot_id") and b["snapshot_id"] == doc.get("snapshot_id")
        ):
            return doc, None
        for t in doc["tasks"]:
            if t["id"] == b.get("task_id"):
                return doc, t
    check(False, "NOT_FOUND", 404)


def live(c, d):
    return rows(
        c, "select id,task_id from runs where req_id=:r and state='OPEN'", r=d["id"]
    )


def available(c, t):
    return one(
        c,
        "select id from bindings where id=:b and enabled=1 and verified is not null",
        b=t["binding_id"],
    )


def update(c, d, uid, action, note=""):
    if d["status"] not in ("DONE", "CANCELED", "PAUSED"):
        tasks = [t for t in d["tasks"] if t["published"] and t["required"]]
        if not d["rev"]:
            status = "DRAFT"
        elif tasks and all(t["state"] == "DELIVERED" for t in tasks) and not live(c, d):
            status = "VERIFY"
        elif any(t["state"] in ("WORKING", "REWORK", "REPORT") for t in tasks):
            status = "ACTIVE"
        elif any(t["state"] == "REVIEW" for t in tasks):
            status = "REVIEW"
        else:
            status = "READY"
        if status != "VERIFY" or d["status"] != "VERIFY":
            d["snapshot_id"] = ident() if status == "VERIFY" else None
            d["votes"] = {}
        d["status"] = status
    d["version"] += 1
    d["events"].append(
        dict(at=now(), user=uid, action=action, note=note, state=d["status"])
    )
    query(
        c,
        "update requirements set doc=:d,version=:v,updated=:t where id=:i",
        d=dump(d),
        v=d["version"],
        t=now(),
        i=d["id"],
    )


def listing(c, pid):
    return dict(
        requirements=docs(c, pid),
        ideas=rows(c, "select * from ideas where pid=:p order by created desc", p=pid),
    )


def candidate(c, pid, bid, uid):
    return [
        dict(
            req_id=d["id"],
            seq=d["seq"],
            title=t["title"],
            task_id=t["id"],
            kind=t["kind"],
            version=t["version"],
        )
        for d in docs(c, pid)
        if d["status"] in ("READY", "ACTIVE", "REVIEW")
        for t in d["tasks"]
        if t["binding_id"] == bid
        and t["published"]
        and t["assignee"] in (uid, None)
        and t["state"] in ("TODO", "REWORK")
    ]


def bind(c, pid, uid, device, i, tid, v=None):
    r = one(c, "select * from runs where id=:i and pid=:p", i=i, p=pid)
    check(r and r["uid"] == uid and r["device_id"] == device, "FORBIDDEN", 403)
    check(
        r["state"] == "OPEN" and not r["task_id"] and (v is None or v == r["version"]),
        "VERSION_CONFLICT",
    )
    d, t = find(c, pid, {"task_id": tid})
    check(
        d["status"] in ("READY", "ACTIVE", "REVIEW")
        and t["published"]
        and t["state"] in ("TODO", "REWORK")
        and t["assignee"] in (None, uid),
        "TASK_BUSY",
    )
    check(
        t["binding_id"] == r["binding_id"]
        and available(c, t)
        and (r["mode"] == "read") == (t["kind"] == "research"),
        "TASK_MISMATCH",
    )
    check(
        all(
            x["state"] == "DELIVERED"
            for x in d["tasks"]
            if x["id"] in t["dependencies"]
        ),
        "DEPENDENCY_PENDING",
    )
    query(
        c,
        "update runs set req_id=:q,task_id=:t,version=version+:inc where id=:i",
        i=i,
        t=tid,
        q=d["id"],
        inc=int(v is not None),
    )
    t.update(state="WORKING", assignee=uid, version=t["version"] + 1)
    update(c, d, uid, "run.bind", t["title"])
    return result(
        dict(task_id=tid, run_id=i, epoch=t["version"]),
        r["version"] + int(v is not None),
    )


def finish(c, r, summary):
    if not r["task_id"]:
        return
    d, t = find(c, r["pid"], {"task_id": r["task_id"]})
    t.update(
        state="REPORT" if summary["outcome"] in ("research", "completed") else "REWORK",
        version=t["version"] + 1,
        report=summary["done"],
        run_id=r["id"],
    )
    update(c, d, r["uid"], "run.end", summary["done"])


def lost(c, pid):
    for d in docs(c, pid):
        changed = False
        for t in d["tasks"]:
            if t["state"] == "WORKING" and not one(
                c, "select id from runs where task_id=:i and state='OPEN'", i=t["id"]
            ):
                t.update(state="REWORK", version=t["version"] + 1)
                changed = True
        if changed:
            update(c, d, None, "run.lost")


def new_task(b):
    return dict(
        id=ident(),
        version=1,
        state="TODO",
        assignee=None,
        published=False,
        **{
            k: b[k]
            for k in (
                "kind",
                "binding_id",
                "required",
                "title",
                "item_keys",
                "dependencies",
                "deliverable",
            )
        },
    )


def handle(c, pid, uid, device, a, b, v, remote=None):
    if a == "work.list":
        return result(listing(c, pid))
    if a == "run.bind":
        return bind(c, pid, uid, device, b["run_id"], b["task_id"], v)
    if a == "idea.create":
        i = ident()
        check(b["title"].strip())
        query(
            c,
            "insert into ideas values(:i,:p,:u,:n,:b,'OPEN',null,1,null,:t)",
            i=i,
            p=pid,
            u=uid,
            n=b["title"],
            b=b.get("body", ""),
            t=now(),
        )
        return result(dict(idea_id=i, state="OPEN"), 1)
    if a == "idea.decide":
        idea = one(
            c, "select * from ideas where pid=:p and id=:i", p=pid, i=b["idea_id"]
        )
        check(idea and idea["owner"] == uid, "FORBIDDEN", 403)
        check(idea["version"] == v, "VERSION_CONFLICT")
        op = b["operation"]
        check(
            idea["state"]
            == {
                "park": "OPEN",
                "link": "OPEN",
                "restore": "PARKED",
                "unlink": "LINKED",
            }[op]
        )
        rid = (
            find(c, pid, {"req_id": b.get("req_id")})[0]["id"] if op == "link" else None
        )
        state = {"park": "PARKED", "link": "LINKED"}.get(op, "OPEN")
        query(
            c,
            "update ideas set state=:s,version=version+1,req_id=:r,reason=:n where id=:i",
            i=idea["id"],
            s=state,
            r=rid,
            n=b["reason"],
        )
        return result(dict(idea_id=idea["id"], state=state), v + 1)
    if a == "req.draft" and not b.get("req_id"):
        seq = one(
            c,
            "select coalesce(max(seq),0)+1 as n from requirements where pid=:p",
            p=pid,
        )["n"]
        i = ident()
        d = dict(
            id=i,
            seq=seq,
            owner=uid,
            version=0,
            rev=0,
            cycle=1,
            status="DRAFT",
            events=[],
            tasks=[],
            history=[],
            votes={},
            snapshot_id=None,
        )
        query(
            c,
            "insert into requirements values(:i,:p,:n,:u,0,'{}',:t)",
            i=i,
            p=pid,
            n=seq,
            u=uid,
            t=now(),
        )
        t = None
    else:
        d, t = find(c, pid, b)
    if a == "accept.get":
        return result(
            dict(
                snapshot=d["snapshot_id"],
                items=d["votes"],
                blockers=[] if d["status"] == "VERIFY" else [d["status"]],
            ),
            d["version"],
        )
    if a not in ("task.claim", "task.rework", "task.transfer"):
        check(d["owner"] == uid, "FORBIDDEN", 403)
    if a in cas:
        check(v == (t or d)["version"], "VERSION_CONFLICT")
    if a != "req.transition":
        check(d["status"] not in ("DONE", "CANCELED", "PAUSED"))
    reason = b.get("reason", b.get("notes", ""))
    data = {"req_id": d["id"]}
    if a == "req.draft":
        check(b["title"].strip())
        if d["version"]:
            check(
                b.get("base_rev") == d["rev"]
                and b.get("draft_version") == d["version"],
                "VERSION_CONFLICT",
            )
        d["draft"] = {
            k: b[k]
            for k in ("title", "goal", "excluded", "criteria", "priority")
            if k in b
        }
        data["draft"] = d["draft"]
    elif a == "task.propose":
        check(
            one(
                c,
                "select id from bindings where pid=:p and id=:i and enabled=1 and verified is not null",
                p=pid,
                i=b["binding_id"],
            ),
            "VERIFY_REPO_FIRST",
        )
        check(
            set(b["dependencies"]) <= {x["id"] for x in d["tasks"]},
            "DEPENDENCY_PENDING",
        )
        check(b["title"].strip() and b["deliverable"].strip())
        t = new_task(b)
        d["tasks"].append(t)
        data["task_id"] = t["id"]
    elif a == "req.publish":
        check(not live(c, d), "ACTIVE_RUN")
        check(
            b["base_rev"] == d["rev"] and d.get("draft") == b["spec"],
            "VERSION_CONFLICT",
        )
        s = b["spec"]
        keys = {k["key"] for k in s["criteria"]}
        check(
            keys
            and len(keys) == len(s["criteria"])
            and s["goal"].strip()
            and s["excluded"].strip()
            and all(
                k["expected"].strip() and k["method"].strip() for k in s["criteria"]
            )
        )
        tasks = [x for x in d["tasks"] if x["id"] in b["task_ids"]]
        check(
            len(tasks) == len(b["task_ids"])
            and keys == {k for x in tasks if x["required"] for k in x["item_keys"]},
            "CRITERIA_UNCOVERED",
        )
        for x in d["tasks"]:
            x["published"] = x in tasks
            if x["published"]:
                check(
                    available(c, x)
                    and set(x["item_keys"]) <= keys
                    and set(x["dependencies"]) <= set(b["task_ids"])
                )
                x.update(state="TODO", version=x["version"] + 1, report="", review=None)
        d["rev"] += 1
        d["spec"] = d.pop("draft")
        d["history"].append(dict(rev=d["rev"], spec=s, tasks=json.loads(dump(tasks))))
        data["rev"] = d["rev"]
    elif a == "req.transition":
        op = b["operation"]
        check(not live(c, d), "ACTIVE_RUN")
        if op == "reopen":
            check(d["status"] in ("DONE", "CANCELED"))
            d["cycle"] += 1
            for x in d["tasks"]:
                if x["published"]:
                    x.update(state="REWORK", version=x["version"] + 1, review=None)
        elif op == "resume":
            check(d["status"] == "PAUSED")
        else:
            check(
                d["status"] not in ("DONE", "CANCELED")
                and (d["status"] != "PAUSED" or op == "cancel")
            )
        d["status"] = {"pause": "PAUSED", "cancel": "CANCELED"}.get(op, "READY")
        data["cycle"] = d["cycle"]
    elif a.startswith("task."):
        check(t["published"] and t["state"] != "WORKING", "ACTIVE_RUN")
        if a == "task.claim":
            check(
                t["assignee"] in (None, uid) and t["state"] in ("TODO", "REWORK"),
                "TASK_BUSY",
            )
            t["assignee"] = uid
            data.update(assignee_id=uid, epoch=v + 1)
        elif a == "task.transfer":
            check(uid == t["assignee"] and t["state"] != "DELIVERED", "FORBIDDEN", 403)
            m = one(
                c,
                "select grants from members where pid=:p and uid=:u",
                p=pid,
                u=b["user_id"],
            )
            check(m and "execute" in json.loads(m["grants"]))
            t["assignee"] = b["user_id"]
            data.update(assignee_id=t["assignee"], epoch=v + 1)
        elif a == "task.rework":
            check(t["assignee"] == uid and t["state"] in ("REPORT", "REVIEW"))
            t.update(state="REWORK", review=None)
        elif a == "task.review":
            check(t["state"] in ("REPORT", "REVIEW") and remote)
            t.update(review=remote, state="REVIEW")
            reason = remote["change_id"]
        elif a == "task.confirm":
            check(t["state"] in ("REPORT", "REVIEW") and t.get("report"))
            if t["kind"] == "code":
                check(
                    remote
                    and remote["status"] == "MERGED"
                    and remote["sha"] == b.get("tested_sha") == t["review"]["sha"],
                    "EVIDENCE_MISMATCH",
                )
                t.update(review=remote, tested_sha=b["tested_sha"])
            t.update(state="DELIVERED", confirmation=reason)
        t["version"] += 1
        data["state"] = t["state"]
    elif a.startswith("accept."):
        check(
            d["status"] == "VERIFY" and d["snapshot_id"] == b["snapshot_id"],
            "VERSION_CONFLICT",
        )
        keys = {k["key"] for k in d["spec"]["criteria"]}
        if a == "accept.vote":
            k = b["item_key"]
            check(k in keys and reason.strip())
            d["votes"][k] = dict(
                outcome=b["outcome"], notes=reason, evidence_ids=b["evidence_ids"]
            )
            data.update(outcome=b["outcome"], rework_ids=[])
            if b["outcome"] == "fail":
                check(b["task_ids"])
                for tid in b["task_ids"]:
                    old = next(
                        (
                            x
                            for x in d["tasks"]
                            if x["id"] == tid and x["published"] and k in x["item_keys"]
                        ),
                        None,
                    )
                    check(old)
                    task = new_task(old)
                    task.update(
                        published=True,
                        required=True,
                        origin=tid,
                        title="返工 · " + old["title"],
                        item_keys=[k],
                    )
                    d["tasks"].append(task)
                    data["rework_ids"].append(task["id"])
        else:
            check(not d.get("draft"), "UNPUBLISHED_DRAFT")
            check(
                all(d["votes"].get(k, {}).get("outcome") == "pass" for k in keys),
                "ITEM_PENDING",
            )
            d["status"] = "DONE"
            data["closed_at"] = now()
        d.setdefault("acceptance", []).append(
            dict(
                snapshot=d["snapshot_id"],
                votes=json.loads(dump(d["votes"])),
                at=now(),
                closed=d["status"] == "DONE",
            )
        )
    else:
        check(False)
    update(c, d, uid, a, reason)
    data["status"] = d["status"]
    return result(data, (t or d)["version"])
