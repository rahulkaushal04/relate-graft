"""Git integration: resolve a conflicted Relate store during `git merge`, and set a repository up for it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

from . import invariants as inv
from .merge import merge
from .models import MODELS, detect
from .store import write

REPORT = "graft-conflicts.json"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def _export(rev: str, path: str, dest: str) -> str:
    """Materialise `path` as it is at `rev` (the whole store directory, marker files included)."""
    os.makedirs(dest, exist_ok=True)
    tar = subprocess.run(["git", "archive", rev, "--", path], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", dest], input=tar, check=True)
    return os.path.join(dest, path)


def resolve(store: str, model_name: str | None = None) -> int:
    """Merge the store between HEAD and MERGE_HEAD. Returns 0 if merged and staged, 1 if conflicts remain."""
    store = os.path.relpath(os.path.abspath(store), _git("rev-parse", "--show-toplevel"))
    os.chdir(_git("rev-parse", "--show-toplevel"))
    ours, theirs = _git("rev-parse", "HEAD"), _git("rev-parse", "MERGE_HEAD")
    base_rev = _git("merge-base", ours, theirs)
    tmp = tempfile.mkdtemp(prefix="graft-")
    try:
        base, mine, other = (_export(rev, store, os.path.join(tmp, name))
                             for rev, name in ((base_rev, "base"), (ours, "ours"), (theirs, "theirs")))
        model = MODELS[model_name] if model_name else detect(base)
        result = merge(base, mine, other, resolver=model.resolver)
        merged = os.path.join(tmp, "merged")
        violated = {}
        if not result.conflicts:
            write(merged, base, result.nodes, result.rels)
            violated = inv.check(merged, model.invariants)
        if result.conflicts or violated:
            report = {"store": store, "model": model.name,
                      "conflicts": [{"kind": c.kind, "key": list(c.key), "detail": c.detail} for c in result.conflicts],
                      "invariant_violations": violated}
            json.dump(report, open(REPORT, "w"), indent=2, default=str)
            print(f"graft: {store} NOT merged ({len(result.conflicts)} conflicts, "
                  f"{len(violated)} invariant violations); details in {REPORT}")
            for c in result.conflicts:
                print(f"  conflict  {c.kind:24} {c.key} {c.detail}")
            for name, n in violated.items():
                print(f"  invariant {name}: {n} violation(s)")
            return 1
        shutil.rmtree(store)
        shutil.copytree(merged, store)
        _git("add", "-A", "--", store)
        print(f"graft: merged {store} ({model.name} model): {len(result.nodes)} nodes, {len(result.rels)} relationships")
        for note in result.notes:
            print("  note:", note[0], note[1:] if len(note) > 1 else "")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install(store: str) -> None:
    """Mark the store's files as binary for git, so a conflicted merge never writes conflict markers into them."""
    root = _git("rev-parse", "--show-toplevel")
    rel = os.path.relpath(os.path.abspath(store), root).replace(os.sep, "/")
    line = f"{rel}/** binary\n"
    path = os.path.join(root, ".gitattributes")
    existing = open(path).read() if os.path.exists(path) else ""
    if line not in existing:
        with open(path, "a") as f:
            f.write(line)
    print(f"graft: {rel}/ is marked binary in .gitattributes. After a conflicted `git merge`, run: graft resolve {rel}")
