"""Git integration: resolve conflicted Relate stores during a merge, and prepare a repository for it."""
from __future__ import annotations

import os
import shutil

from ..store import is_store
from .session import Session, conflicted_stores, git, merge_in_progress


def resolve(store: str, model_name: str | None = None, choices: list[str] | None = None, repo: str = ".") -> dict:
    """Run (or re-run, with new decisions) the merge of one store. Returns the session outcome."""
    root = git("rev-parse", "--show-toplevel", cwd=repo)
    if not is_store(os.path.join(root, store)) and store not in conflicted_stores(root):
        raise ValueError(f"not a Relate store: {store}")
    session = Session(repo, store, model_name)
    session.prepare()
    if choices:
        if not session.report():                      # no run yet: find the open conflicts first
            outcome = session.run()
            if outcome["merged"]:
                return outcome
        open_ = {c["id"]: c["choices"] for c in session.report()["conflicts"]}
        for item in choices:
            conflict_id, sep, choice = (x.strip() for x in item.partition("="))
            if not sep:
                raise ValueError(f"--choose takes ID=CHOICE, got {item!r}")
            if conflict_id not in open_:
                raise ValueError(f"no open conflict {conflict_id}; graft status lists the current ones")
            if choice not in open_[conflict_id]:
                raise ValueError(f"choice must be one of {open_[conflict_id]} for {conflict_id}")
            session.decide(conflict_id, choice)
    return session.run()


def open_sessions(repo: str = ".") -> list[Session]:
    """The stores git lists as conflicted now. A store stays conflicted until Graft stages its merge, so state left
    for any other store came from an aborted or finished operation, and is removed rather than resumed."""
    root = git("rev-parse", "--show-toplevel", cwd=repo)
    sessions = [Session(root, s) for s in conflicted_stores(root)]
    state = os.path.join(git("rev-parse", "--absolute-git-dir", cwd=root), "graft")
    if os.path.isdir(state):
        live = {os.path.basename(s.dir) for s in sessions}
        for slug in set(os.listdir(state)) - live:
            shutil.rmtree(os.path.join(state, slug), ignore_errors=True)
    return sessions


def status(repo: str = ".") -> dict:
    if not merge_in_progress(repo):
        return {"merge_in_progress": False, "stores": []}
    stores = []
    for s in open_sessions(repo):
        s.prepare()                                   # drops state left by an aborted or different merge
        stores.append(s.report() if os.path.exists(os.path.join(s.dir, "report.json")) else s.run())
    return {"merge_in_progress": True, "stores": stores}


def session_for(conflict_id: str, repo: str = ".") -> Session:
    """The open merge that has this conflict."""
    for s in open_sessions(repo):
        s.prepare()
        if any(c["id"] == conflict_id for c in s.report().get("conflicts", [])):
            return s
    raise ValueError(f"no open conflict {conflict_id}; graft status lists the current ones")


def install(store: str, repo: str = ".") -> str:
    """Mark the store's file(s) as binary for git, so a conflicted merge never writes conflict markers into them."""
    root = git("rev-parse", "--show-toplevel", cwd=repo)
    if not is_store(os.path.join(repo, store)):
        raise ValueError(f"not a Relate store: {store}")
    rel = os.path.relpath(os.path.abspath(os.path.join(repo, store)), root).replace(os.sep, "/")
    line = f"{rel} binary\n" if rel.endswith(".rl") else f"{rel}/** binary\n"
    path = os.path.join(root, ".gitattributes")
    existing = open(path).read() if os.path.exists(path) else ""
    if line not in existing:
        with open(path, "a") as f:
            f.write(line)
    return rel
