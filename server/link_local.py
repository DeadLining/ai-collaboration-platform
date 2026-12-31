"""Local operator only: bind a pre-approved machine key reference to one account."""

import argparse
import re

from . import gerrit, profiles
from .store import ident, lock, now, one, query, transaction


def link(login, account, slug, repo, branch):
    if not re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", account):
        raise ValueError("Bad SSH name")
    with transaction() as c:
        row = one(
            c,
            "select p.id,p.creator from projects p join users u on p.creator=u.id where p.slug=:s and u.login=:l",
            s=slug,
            l=login,
        )
        if not row:
            raise ValueError("Creator mismatch")
        uid, pid = row["creator"], row["id"]
        old = profiles.load(c, uid)
        if old and (old["key_type"] != "local" or old["account"] != account):
            raise ValueError("Profile already configured")
    pub = profiles.local_public_key()
    profile = dict(
        uid=uid,
        account=account,
        endpoint=profiles.endpoint(),
        key_type="local",
        public_key=pub,
        secret="",
        generation=ident(),
        tested=now(),
    )
    with profiles.connection(profile):
        version = gerrit.ssh("version").strip()
        if repo not in gerrit.projects():
            raise ValueError("Project unavailable")
        info = gerrit.verify(repo, branch)
    with transaction() as c:
        lock(c, pid)
        lock(c, "profile:" + uid)
        if profiles.load(c, uid) != old:
            raise ValueError("Concurrent update")
        if not old:
            profiles.save(c, profile)
        elif old["public_key"] != pub or old["endpoint"] != profiles.endpoint():
            raise ValueError("Key or server changed")
        query(
            c,
            "insert into bindings(id,pid,repo,branch,enabled,verified,head,authority) values(:i,:p,:r,:b,1,:verified,:head,:authority) on conflict(pid,repo,branch) do update set enabled=1,verified=:verified,head=:head,authority=:authority",
            p=pid,
            i=ident(),
            r=repo,
            b=branch,
            **info,
        )
        query(c, "update projects set version=version+1 where id=:p", p=pid)
        query(
            c,
            "insert into audit values(:i,:p,:u,'profile.local.link',:target,:req,:t)",
            i=ident(),
            p=pid,
            u=uid,
            target=repo + " / " + branch,
            req=ident(),
            t=now(),
        )
    print(version, slug, repo, branch, info["head"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("login", "account", "slug", "repo", "branch"):
        p.add_argument(key)
    link(**vars(p.parse_args()))
