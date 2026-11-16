"""End to end with real git: branches, `git merge`, `graft resolve`, commit, fresh clone, open."""
import json
import os
import subprocess
import sys

import pytest

from graft.invariants import check
from graft.models.memory import INVARIANTS
from graft.store import canonical, open_store
from graft.store import codec as codec_of
from graft.testing import copy_store, fact, memory_base, run

ADA = fact("a-f1", "a-e1", "A", "2026-03-10T09:00:00Z", "relate/release-reviewer", ["ada", "relate"], "Ada reviews releases.")
LIN = fact("b-f1", "b-e1", "B", "2026-03-12T09:00:00Z", "relate/release-reviewer", ["lin", "relate"], "Lin reviews releases.")
NOOR = fact("b-f2", "b-e2", "B", "2026-03-13T09:00:00Z", "docs/owner", ["noor", "docs"], "Noor owns the docs.")


def sh(cmd, cwd, check=True):
    return subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, check=check)


def graft(*args, cwd):
    return subprocess.run([sys.executable, "-m", "graft.cli", *args], cwd=cwd, capture_output=True, text=True)


def schema(store):
    c = open_store(store)
    try:
        return sorted(r["name"] for q in ("SHOW CONSTRAINTS", "SHOW INDEXES") for r in c.execute(q).fetchall()
                      if r.get("type") != "LOOKUP")
    finally:
        c.close()


def store_name(codec):
    return "memory.rl" if codec == "rl" else "memory"                     # "rl": a single-file store


def two_branch_repo(tmp_path, codec, ours, theirs):
    repo = tmp_path / "repo"
    repo.mkdir()
    sh("git init -q -b main && git config user.email t@t && git config user.name t", repo)
    mem = str(repo / store_name(codec))
    run(mem, memory_base(), codec)
    assert graft("install", store_name(codec), cwd=repo).returncode == 0
    sh("git add -A && git commit -qm base", repo)
    sh("git checkout -q -b agent-a", repo); run(mem, ours, codec); sh("git add -A && git commit -qm a", repo)
    sh("git checkout -q main && git checkout -q -b agent-b", repo); run(mem, theirs, codec); sh("git add -A && git commit -qm b", repo)
    sh("git checkout -q agent-a", repo)
    return repo


@pytest.mark.parametrize("codec", ["json", "markdown", "parquet", "rl"])
def test_merge_resolve_commit_clone(tmp_path, codec):
    repo = two_branch_repo(tmp_path, codec, [ADA], [LIN, NOOR])
    assert sh("git merge --no-edit agent-b", repo, check=False).returncode != 0      # git alone cannot merge it
    r = graft("resolve", store_name(codec), cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    sh("git commit -qm 'merge agent-b' --no-edit", repo)
    clone = tmp_path / "clone"
    sh(f"git clone -q {repo} {clone}", tmp_path)
    store = str(clone / store_name(codec))
    if codec != "rl":
        assert codec_of(store) == codec                                        # the merge keeps the store's codec
    oracle = str(tmp_path / ("oracle" + (".rl" if codec == "rl" else "")))
    sh(f"git -C {repo} worktree add -q {tmp_path}/wt main", repo)
    copy_store(str(tmp_path / "wt" / store_name(codec)), oracle)
    run(oracle, [ADA, LIN, NOOR], codec)                                       # already in time order
    assert canonical(store) == canonical(oracle)
    assert check(store, INVARIANTS) == {}
    assert schema(store) == schema(oracle)                                     # constraints and indexes survive
    c = open_store(store, read_only=False)                                     # the clone is a healthy, writable store
    c.execute("MERGE (:Entity:Person {key: 'zed', name: 'Zed'})")
    c.close()


@pytest.mark.parametrize("op, start, finish", [
    ("rebase", "git checkout -q agent-b && git rebase agent-a", "git rebase --continue"),
    ("cherry-pick", "git cherry-pick agent-b", "git cherry-pick --continue"),
])
def test_rebase_and_cherry_pick(tmp_path, op, start, finish):
    """Rebasing agent-b onto agent-a, or cherry-picking agent-b's commit, gives the same memory as a merge."""
    repo = two_branch_repo(tmp_path, "json", [ADA], [LIN, NOOR])
    assert sh(start, repo, check=False).returncode != 0                     # git alone cannot replay it
    r = graft("resolve", "memory", cwd=repo)
    assert r.returncode == 0 and finish in r.stdout, r.stdout + r.stderr  # it says how to continue
    sh(f"GIT_EDITOR=true {finish}", repo)
    oracle = str(tmp_path / "oracle")
    sh(f"git -C {repo} worktree add -q {tmp_path}/wt main", repo)
    copy_store(str(tmp_path / "wt" / "memory"), oracle)
    run(oracle, [ADA, LIN, NOOR])
    assert canonical(str(repo / "memory")) == canonical(oracle)
    assert check(str(repo / "memory"), INVARIANTS) == {}


def test_real_conflict_leaves_store_intact_and_reports(tmp_path):
    rename = lambda name: [("MATCH (e:Entity {key: 'ada'}) SET e.name = $n", {"n": name})]
    repo = two_branch_repo(tmp_path, "json", rename("Ada L."), rename("Ada Lovelace"))
    sh("git merge --no-edit agent-b", repo, check=False)
    r = graft("resolve", "memory", cwd=repo)
    assert r.returncode == 1 and "NOT merged" in r.stdout
    report = json.loads(graft("status", cwd=repo).stdout)["stores"][0]
    assert report["conflicts"][0]["kind"] == "property" and report["conflicts"][0]["detail"] == "name"
    graph = open(repo / "memory" / "graph.json").read()
    assert "<<<<<<<" not in graph                                               # binary attribute: no conflict markers
    open_store(str(repo / "memory")).close()                                   # and the store still opens


@pytest.mark.parametrize("args", [["status"], ["resolve", "memory"], ["explain", "abc"], ["view", "-o", "v"],
                                  ["install", "memory"], ["setup-claude"]])
def test_git_commands_outside_a_repository_say_so(tmp_path, args):
    r = graft(*args, cwd=tmp_path)
    assert r.returncode == 1 and "Traceback" not in r.stderr, r.stderr[-300:]
    assert "not a git repository" in r.stderr


def test_resolve_with_no_merge_in_progress_says_so(tmp_path):
    repo = two_branch_repo(tmp_path, "json", [ADA], [LIN])
    r = graft("resolve", "memory", cwd=repo)
    assert r.returncode == 1 and "Traceback" not in r.stderr, r.stderr[-300:]
    assert "no git merge, rebase or cherry-pick is in progress" in r.stderr
