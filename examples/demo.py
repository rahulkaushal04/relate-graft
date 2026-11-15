"""Demo: two agents, two branches, one Relate memory. `git merge` cannot merge it; `graft resolve` can.

  python examples/demo.py                 run in a temporary repository and print each step
  python examples/demo.py --keep DIR      keep the demo repository at DIR
  python examples/demo.py --export DIR    also copy the merged store to DIR (used for examples/team-memory)
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

from graft.store import open_store
from graft.testing import entity, fact, memory_base, run

AGENT_A = [  # Monday's session: a tool call reads CODEOWNERS
    fact("a-f1", "a-e1", "agent-a", "2026-03-10T09:00:00Z", "relate/release-reviewer", ["ada", "relate"],
         "Ada reviews each relate release."),
    fact("a-f2", "a-e2", "agent-a", "2026-03-11T14:00:00Z", "docs/owner", ["ada", "docs"], "Ada owns the docs."),
]
AGENT_B = [  # Tuesday's session, on another branch: a message from the team lead, and a new teammate
    entity("kim"),
    fact("b-f1", "b-e1", "agent-b", "2026-03-12T10:00:00Z", "relate/release-reviewer", ["lin", "relate"],
         "Lin reviews each relate release from this sprint."),
    fact("b-f2", "b-e2", "agent-b", "2026-03-13T16:30:00Z", "docs/owner", ["kim", "docs"], "Kim owns the docs."),
]


def step(title):
    print(f"\n\033[1m== {title}\033[0m")


def sh(cmd, cwd, check=True, show=True):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    if show and (r.stdout.strip() or r.stderr.strip()):
        print("   " + (r.stdout + r.stderr).strip().replace("\n", "\n   "))
    if check and r.returncode:
        raise SystemExit(f"command failed: {cmd}")
    return r


def recall(store):
    c = open_store(store)
    try:
        for r in c.execute("""
            MATCH (f:Fact) WHERE f.closedAt IS NULL
            OPTIONAL MATCH chain = (f)-[:SUPERSEDES*]->(old:Fact) WHERE NOT (old)-[:SUPERSEDES]->()
            WITH f, [n IN coalesce(nodes(chain), [f]) | n.text] AS history
            RETURN f.slot AS slot, f.text AS current, history ORDER BY slot""").fetchall():
            print(f"   {r['slot']:24} {r['current']}")
            for older in r["history"][1:]:
                print(f"   {'':24}   supersedes: {older}")
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep")
    ap.add_argument("--export")
    a = ap.parse_args()
    repo = a.keep or tempfile.mkdtemp(prefix="graft-demo-")
    os.makedirs(repo, exist_ok=True)
    graft = f"{sys.executable} -m graft.cli"
    mem = os.path.join(repo, "memory")

    step("A repository with team memory in Relate (the agent-memory model from Relate's docs)")
    sh("git init -q -b main && git config user.email demo@example.com && git config user.name demo", repo)
    run(mem, memory_base())
    sh(f"{graft} install memory", repo)
    sh("git add -A && git commit -qm 'team memory'", repo, show=False)
    recall(mem)

    step("Agent A, on branch agent-a: Ada took over release review; Ada owns the docs")
    sh("git checkout -q -b agent-a", repo)
    run(mem, AGENT_A)
    sh("git add -A && git commit -qm 'agent-a session'", repo, show=False)

    step("Agent B, on branch agent-b (from main): Lin reviews releases from this sprint; Kim joined and owns the docs")
    sh("git checkout -q main && git checkout -q -b agent-b", repo)
    run(mem, AGENT_B)
    sh("git add -A && git commit -qm 'agent-b session'", repo, show=False)

    step("git merge agent-b into agent-a")
    sh("git checkout -q agent-a", repo)
    sh("git merge --no-edit agent-b", repo, check=False)
    print("   git cannot merge two versions of a one-line graph.json (Relate's docs list this; their remedy is to keep one side).")

    step("graft resolve memory")
    sh(f"{graft} resolve memory", repo)
    sh("git commit -qm 'merge agent-b (graft)'", repo, show=False)

    step("Merged memory: both agents' facts, corrections ordered in time, one current fact per slot")
    recall(mem)
    sh(f"{graft} check memory", repo)

    if a.export:
        if os.path.exists(a.export):
            shutil.rmtree(a.export)
        shutil.copytree(mem, a.export)
        print(f"\n   merged store copied to {a.export}")
    print(f"\n   demo repository: {repo}" + ("" if a.keep else " (temporary)"))


if __name__ == "__main__":
    main()
