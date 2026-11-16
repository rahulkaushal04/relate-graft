"""Demo: two agents, two branches, one Relate memory. `git merge` cannot merge it; `graft resolve` can.

  python examples/demo.py                 run in a temporary repository and print each step
  python examples/demo.py --keep DIR      keep the demo repository at DIR
  python examples/demo.py --export DIR    also copy the merged store to DIR (used for examples/team-memory)
  python examples/demo.py --view DIR      also write the merge viewer for both merges to DIR (used for docs/)

Part 2: two agents disagree about the same property. Graft will not guess; the Claude Code hook reports the conflict,
and an agent settles it through the Graft MCP server (here the script plays the agent, over a real stdio connection).
"""
from __future__ import annotations

import argparse
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile

import anyio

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



def rename_kim(name, fact_id, at, session):
    return [("MATCH (e:Entity {key: 'kim'}) SET e.name = $n", {"n": name}),
            fact(fact_id, fact_id.replace("f", "e"), session, at, "people/kim/name", ["kim"], f"Kim's full name is {name}.")]


def as_agent(repo):
    """What an agent does with the hook's message: explain, weigh the evidence, resolve. Over MCP, on stdio."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "graft.cli", "mcp"],
                                       env={**os.environ, "GRAFT_REPO": repo})
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            call = lambda tool, **args: s.call_tool(tool, args)
            status = json.loads((await call("graft_status")).content[0].text)
            for c in status["stores"][0]["conflicts"]:
                ex = json.loads((await call("graft_explain", conflict_id=c["id"])).content[0].text)
                print(f"   graft_explain({c['id']}): {ex['kind']} {ex['element']} .{ex['detail']}  {ex['values']}")
                when = {}
                for side, ev in ex["evidence_added_since_base"].items():
                    eps = [n["properties"] for n in ev if "Episode" in n["labels"]]
                    when[side] = max(e["at"] for e in eps)
                    for e in eps:
                        print(f"     {side:6} evidence: episode {e['id']} at {e['at']}: {e['text']}")
                choice = max(when, key=when.get)
                print(f"   agent: the {choice} branch has the more recent evidence -> graft_resolve({c['id']}, '{choice}')")
                out = json.loads((await call("graft_resolve", conflict_id=c["id"], choice=choice)).content[0].text)
                print(f"   merged: {out['merged']}")
    anyio.run(go)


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
    ap.add_argument("--view")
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

    scenarios = [capture(repo, "Two agents, one memory", PART1)]
    step("graft resolve memory")
    sh(f"{graft} resolve memory", repo)
    sh("git commit -qm 'merge agent-b (graft)'", repo, show=False)

    step("Merged memory: both agents' facts, corrections ordered in time, one current fact per slot")
    recall(mem)
    sh(f"{graft} check memory", repo)

    if a.export:
        export(mem, a.export)

    step("Part 2. Two agents disagree: Kim's full name")
    for branch, name, fid, at in (("agent-c", "Kim Park", "c-f1", "2026-03-14T09:00:00Z"),
                                  ("agent-d", "Kim Park-Lee", "d-f1", "2026-03-16T11:00:00Z")):
        sh(f"git checkout -q agent-a && git checkout -q -b {branch}", repo)
        run(mem, rename_kim(name, fid, at, branch))
        sh(f"git add -A && git commit -qm '{branch} session'", repo, show=False)
        print(f"   {branch}: Kim's name is {name!r} (learned {at})")
    sh("git checkout -q agent-c", repo)
    sh("git merge --no-edit agent-d", repo, check=False, show=False)

    step("The Claude Code hook runs after that failed `git merge` and tells the agent")
    hook = json.dumps({"hook_event_name": "PostToolUseFailure", "cwd": repo, "tool_name": "Bash",
                       "tool_input": {"command": "git merge agent-d"}})
    out = subprocess.run([sys.executable, "-m", "graft.cli", "hook"], input=hook, capture_output=True, text=True)
    print("   " + json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"].replace("\n", "\n   "))

    scenarios.append(capture(repo, "A real conflict", PART2))
    step("The agent resolves it through the Graft MCP server")
    as_agent(repo)
    sh("git commit -qm 'merge agent-d (graft, resolved by agent)'", repo, show=False)
    recall(mem)
    sh(f"{graft} check memory", repo)

    step("Part 3. The same question under two slot names")
    for branch, slot, who, text, at in (
            ("agent-e", "relate/release-reviewer", "noor", "Noor reviews each relate release now.", "2026-03-18T09:00:00Z"),
            ("agent-f", "release/approver", "kim", "Kim approves relate releases.", "2026-03-19T15:00:00Z")):
        sh(f"git checkout -q agent-c && git checkout -q -b {branch}", repo)
        run(mem, [fact(f"{branch[-1]}-f1", f"{branch[-1]}-e1", branch, at, slot, [who, "relate"], text,
                       meaning="relate/release-reviewer")])
        sh(f"git add -A && git commit -qm '{branch} session'", repo, show=False)
        print(f"   {branch}: slot {slot}: {text}")
    sh("git checkout -q agent-e", repo)
    sh("git merge --no-edit agent-f", repo, check=False, show=False)
    print("   Each branch is valid alone. Merged, a recall for 'who reviews releases' would get two current answers.")
    scenarios.append(capture(repo, "Same question, two slots", PART3))

    step("graft resolve memory: Relate's vector search finds the two facts")
    out = sh(f"{graft} resolve memory", repo, check=False)
    cid = re.search(r"conflict (\w+):", out.stdout).group(1)
    step(f"They are one question: graft resolve memory --choose {cid}=same")
    sh(f"{graft} resolve memory --choose {cid}=same", repo)
    sh("git commit -qm 'merge agent-f (graft)'", repo, show=False)
    recall(mem)
    sh(f"{graft} check memory", repo)

    if a.view:
        from graft.viewer import write_view
        print(f"\n   merge viewer written to {write_view(a.view, scenarios)}")
    print(f"\n   demo repository: {repo}" + ("" if a.keep else " (temporary)"))


PART1 = ("Agent A and agent B each corrected who reviews releases and who owns the docs, on separate branches. git "
         "cannot merge the store; Graft merges the graphs and rebuilds each slot's SUPERSEDES chain in time order.")
PART3 = ("Two agents answered who reviews releases, one under its usual slot, one under a slot name of its own. "
         "Relate's vector search finds the two facts close in meaning. Say whether they are the same question.")
PART2 = ("Two agents gave Kim different full names. Graft will not guess: it reports the conflict, with the episode "
         "each branch learned the name from. Pick a side to see the merge an agent's graft_resolve would write.")


def capture(repo, title, story):
    """The merge as the viewer draws it, captured before it is resolved (from Graft's session state)."""
    from graft.git import Session
    from graft.viewer import revisions, scenario
    s = Session(repo, "memory")
    s.prepare()
    return scenario(title, s._v("base"), s._v("ours"), s._v("theirs"), story=story, revs=revisions(s))


def export(mem, dest):
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(mem, dest)
    print(f"\n   merged store copied to {dest}")


if __name__ == "__main__":
    main()
