"""Git integration: resolve conflicted Relate stores during a merge, and prepare a repository for it."""
from __future__ import annotations

import os

from .session import Session, conflicted_stores, git, merge_in_progress


def resolve(store: str, model_name: str | None = None, choices: list[str] | None = None, repo: str = ".") -> dict:
    """Run (or re-run, with new decisions) the merge of one store. Returns the session outcome."""
    session = Session(repo, store, model_name)
    session.prepare()
    for item in choices or []:
        conflict_id, _, choice = item.partition("=")
        session.decide(conflict_id.strip(), choice.strip())
    return session.run()


def open_sessions(repo: str = ".") -> list[Session]:
    """Stores with a merge in progress: conflicted in git, or with Graft state from an earlier run."""
    root = git("rev-parse", "--show-toplevel", cwd=repo)
    stores = set(conflicted_stores(root))
    state = os.path.join(git("rev-parse", "--absolute-git-dir", cwd=root), "graft")
    if os.path.isdir(state):
        for slug in os.listdir(state):
            stores.add(slug.replace("__", "/"))
    return [Session(root, s) for s in sorted(stores)]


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
    rel = os.path.relpath(os.path.abspath(os.path.join(repo, store)), root).replace(os.sep, "/")
    line = f"{rel} binary\n" if rel.endswith(".rl") else f"{rel}/** binary\n"
    path = os.path.join(root, ".gitattributes")
    existing = open(path).read() if os.path.exists(path) else ""
    if line not in existing:
        with open(path, "a") as f:
            f.write(line)
    return rel
