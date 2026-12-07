<div align="center">

<img src="assets/logo.svg" width="96" alt="Graft logo">

# Graft

**Merge AI agent memory the way git merges code: as graphs, not text.**

[![Relate by Neo4j Hackathon](https://img.shields.io/badge/Relate_by_Neo4j-Hackathon_2026-018bff)](https://relate.devpost.com)
[![Relate 1.0.1](https://img.shields.io/badge/Relate-1.0.1-13865b)](https://relatedb.ai)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![Tests: 72](https://img.shields.io/badge/tests-72_passing-brightgreen)](tests/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

</div>

---

**Documentation**: [rahulkaushal04.github.io/relate-graft](https://rahulkaushal04.github.io/relate-graft/)

**Quickstart**: [a real merge in five minutes](https://rahulkaushal04.github.io/relate-graft/quickstart.html)

---

Graft is a three-way merge for [Relate](https://relatedb.ai) graph stores. When two AI agents (or two git branches)
change the same Relate memory, `git merge` stops with a conflict it cannot solve. Graft solves it: it merges the two
versions node by node, puts corrections in time order, checks the memory's rules, and asks you only when the
branches really disagree.

```console
$ git merge --no-edit agent-b
warning: Cannot merge binary files: memory/graph.json (HEAD vs. agent-b)
Auto-merging memory/graph.json
CONFLICT (content): Merge conflict in memory/graph.json
Automatic merge failed; fix conflicts and then commit the result.

$ graft resolve memory
graft merged the Relate store memory (memory model, 14 nodes, 17 relationships) and staged it. Run `git commit` to finish.
  Rebuilt the correction chain of docs/owner (1 fact) in time order.
  Rebuilt the correction chain of relate/triage (2 facts) in time order.
```

The key features are:

- **Keeps everyone's work.** Changes that don't clash are all kept, from both branches.
- **Orders corrections in time.** If both agents corrected the same fact, the result is what one agent would have
  written after seeing both sessions in order.
- **Checks the memory's rules.** For example: a question has exactly one current answer. A merge that breaks a rule
  is reported, never written silently.
- **Finds the same question asked twice.** Two agents may store one answer under two names. Graft finds such pairs
  with Relate's vector search and asks if they are the same question.
- **Asks instead of guessing.** A real disagreement becomes a conflict with an ID and the evidence each branch
  added. An agent or a person picks a side.
- **Works where you merge.** Inside `git merge`, `rebase` and `cherry-pick`; from Claude Code through a hook and an
  MCP server; and as a Python library.

## Use case

Relate is a graph database that lives in a folder, like SQLite. Relate's docs suggest keeping an agent's memory in
git, so you can review what the agent learned as a diff
([diffable memory](https://relatedb.ai/docs/guides/agents/diffable-memory/)).

That works for one agent. Run two agents on two branches, and both write the memory. When you merge the branches,
git sees two versions of one data file and stops. It compares lines of text, so it cannot tell that agent A added a
fact about the docs and agent B added a fact about releases, and that both should be kept. Relate's own guide lists
this failure and advises keeping one side and replaying the other side's writes by hand. An ideas list from one of
the hackathon judges says *"Real merging is deliberately deferred"* ([relate-ideas](https://github.com/jexp/relate-ideas)).
Graft is that merge.

**Who it's for:** teams that run several AI agents, branches or CI jobs on one Relate memory kept in git.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-why-dark.png">
  <img src="assets/diagram-why-light.png" alt="Two agents correct who reviews releases on separate branches. Keeping one side loses agent B's correction; Graft keeps both and rebuilds one SUPERSEDES chain in recordedAt order with exactly one current fact.">
</picture>

**The relationships that matter:**

| Relationship | Why Graft needs it |
|---|---|
| `(:Fact)-[:SUPERSEDES]->(:Fact)` | A correction links the new fact to the one it replaced. Graft rebuilds these chains in time order, so each question keeps one current answer. |
| `(:Fact)-[:FROM]->(:Episode)` | Where a fact came from (an agent session). This is the evidence Graft shows when branches disagree. |
| `(:Fact)-[:ABOUT]->(:Entity)`, `(:Episode)-[:MENTIONS]->(:Entity)` | What facts are about. If one branch deletes a person and the other adds a fact about them, these edges are dropped and reported. |

## How it uses Relate

- **Mode:** directory store, committed to git (`memory/`). Single-file `.rl` stores work too.
- **Why this mode:** Relate recommends a directory store for memory kept in git. Its files are what git stores,
  diffs and merges, and a merge is exactly where Graft runs.
- **What the graph models:** Relate's
  [agent-memory model](https://relatedb.ai/docs/guides/agents/model-agent-memory/). An `Episode` is one thing an
  agent saw or did, a `Fact` is something it learned, and an `Entity` is a person or project. Graft also merges any
  other schema, such as a codebase graph, with general rules instead of memory-specific ones.

| Relate feature | What Graft uses it for |
|---|---|
| `SHOW CONSTRAINTS` | Uniqueness keys tell Graft which node is which across branches |
| `elementId()` | Tells "edited" apart from "deleted and re-created" |
| Cypher, with quantified path patterns | Reads each version, and checks the memory's rules on the result |
| Vector index and `SEARCH` | Finds two facts that answer the same question |
| `SHOW INDEXES` and `createStatement` | Rebuilds the schema of all three versions, so an index one branch added is kept |
| JSON, markdown and Parquet codecs, `.rl` files | Writes the result in the same format as the input |
| The `relate` CLI | Queries the committed store (see [Where the data lives](#where-the-data-lives)) |

## Setup and run

**Requirements:** Python 3.10 or newer, and git.

### Install

```bash
pip install "relate-graft[mcp] @ git+https://github.com/rahulkaushal04/relate-graft"
```

### A first merge, in Python

Save this as `example.py` in an empty folder and run `python example.py`. It builds a small agent memory, makes two
branches that each correct "who reviews releases?", and merges them:

```python
import relate
from graft import check, describe, detect, merge, write
from graft.testing import copy_store, fact, memory_base, run

# A small agent memory, then two branches that each correct "who reviews relate releases?"
run("base", memory_base())
copy_store("base", "ours")
copy_store("base", "theirs")
run("ours", [fact("a1", "a-e1", "A", "2026-03-10T09:00:00Z", "relate/release-reviewer",
                  ["ada", "relate"], "Ada reviews each relate release.")])
run("theirs", [fact("b1", "b-e1", "B", "2026-03-12T09:00:00Z", "relate/release-reviewer",
                    ["lin", "relate"], "Lin reviews each relate release.")])

model = detect("base", "ours", "theirs")
result = merge("base", "ours", "theirs", resolver=model.resolver)
write("merged", ["base", "ours", "theirs"], result.nodes, result.rels)

print(model.name, result.conflicts)
#> memory []
print([describe(note) for note in result.notes])
#> ['Rebuilt the correction chain of relate/release-reviewer (3 facts) in time order']
print(check("merged", model.invariants))
#> {}
db = relate.connect("merged", read_only=True)
print(db.execute("MATCH (f:Fact {slot: 'relate/release-reviewer'}) WHERE f.closedAt IS NULL "
                 "RETURN f.text AS current").fetchall()[0]["current"])
#> Lin reviews each relate release.
```

Both corrections are kept. The later one (Lin, March 12) is the current answer, and the earlier ones are linked to it
with `SUPERSEDES`, as if one agent had seen both sessions in order.

### In git

For a store in `memory/`:

```bash
graft install memory            # once: marks the store's files as binary, so git never edits them
git merge other-branch          # git stops with a conflict in memory/ (rebase and cherry-pick work too)
graft resolve memory            # merges and stages the store, or lists the conflicts
graft explain <conflict-id>     # each side's value, and the evidence each branch added
graft resolve memory --choose <conflict-id>=theirs
git commit                      # or git rebase --continue, as graft tells you
```

The [quickstart](https://rahulkaushal04.github.io/relate-graft/quickstart.html) runs this end to end, a clean merge
and a real conflict, with the real output of every command.

### With Claude Code or any MCP client

```bash
graft setup-claude   # adds a hook, an MCP server and a skill to this repository's .claude/ and .mcp.json
```

After that, an agent that runs `git merge` is told what Graft merged, or which conflicts are open. It settles them
with three MCP tools: `graft_status`, `graft_explain` and `graft_resolve`. Any MCP client can use them through
`graft mcp`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-agents-dark.png">
  <img src="assets/diagram-agents-light.png" alt="Architecture: Claude Code runs git merge and git commit in the repository. The graft hook (after each Bash call) and the graft MCP server (explain, resolve) both drive one merge core, which writes the merged memory/ store and keeps merge state in .git/graft/, which is never committed.">
</picture>

### From a clone, with the tests

```bash
git clone https://github.com/rahulkaushal04/relate-graft && cd relate-graft
make install   # creates .venv with uv; without uv: python3 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e '.[dev]'
make test      # 72 tests, about 40 seconds
```

## Where the data lives

[examples/team-memory/](examples/team-memory/) is a persistent Relate store (a folder, JSON codec) holding two
agents' sessions, merged by Graft. Query it with the [Relate CLI](https://relatedb.ai/docs/get-started/install/):

```bash
relate --database examples/team-memory --read-only \
  "MATCH (f:Fact) WHERE f.closedAt IS NULL RETURN f.slot AS slot, f.text AS current ORDER BY slot"
```

Or check its rules with `graft check examples/team-memory`.

Commit a Relate store **whole**: the `.cypherlite.lock` and `.cypherlite.writer` files are part of it, and a clone
without them won't open.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-pipeline-dark.png">
  <img src="assets/diagram-pipeline-light.png" alt="Graft exports base, ours and theirs from git; matches nodes by key, diffs three ways, rebuilds SUPERSEDES chains and checks invariants. If all hold it writes and stages the store; otherwise it reports conflicts, takes a decision and re-runs.">
</picture>

A three-way merge compares two changed versions ("ours" and "theirs") with the version they both started from (the
"base"). Changed on one side only: take it. Changed the same way on both: take it once. Changed two ways: a
conflict. Git does this line by line; Graft does it node by node and property by property.

1. **Match.** Each branch numbers its nodes differently, so Graft matches them by uniqueness key (such as `Fact.id`).
2. **Compare.** Every node, relationship and property, three ways. A delete racing an edit: the delete wins, and
   is reported.
3. **Repair edges.** An edge to a deleted node is dropped and reported.
4. **Apply the memory model.** Rebuild each touched question's `SUPERSEDES` chain in recorded-time order, then look
   for the same question stored under two names.
5. **Check the rules.** Cypher checks on the result: one current fact per question, a fact replaced at most once,
   every fact has a source, no loops.
6. **Write or stop.** All good: write a fresh store through Relate and stage it. Otherwise: list conflicts with IDs.

Step 5 matters: two agents that each write the first answer to one question merge cleanly as structure, yet leave
two current answers. In the benchmark, 73 of 150 memory scenarios are exactly this, and the rule check is what
catches them. [How Graft works](https://rahulkaushal04.github.io/relate-graft/concepts.html) explains each step in
full.

## Results

From `make bench` (about 15 minutes; full output in [bench/RESULTS.md](bench/RESULTS.md)). Each scenario is a real
Relate store with two branches of random edits, scored against a correct answer worked out without the merge.

**Agent memory**, 150 scenarios. The correct answer is replaying both branches' sessions in time order.

| Method | Correct | Stopped safely to ask | Silently wrong | Broken store |
|---|---:|---:|---:|---:|
| `git merge` | 10 | 140 | 0 | 0 |
| A generic JSON three-way merge | 10 | 140 | 0 | 0 |
| Graft, structure and rules only | 77 | 73 | **0** | 0 |
| **Graft with the memory model** | **149** | 1 | **0** | **0** |

**Any graph** (people, projects, `WORKS_ON`; seeds 7 and 11). The correct answer is applying branch A then B, and B
then A; when both orders agree, that graph is the right merge.

| Method | Clean merges done right | Real conflicts merged silently | Wrong or broken |
|---|---:|---:|---:|
| `git merge` | 1/191 · 0/219 | 0 | 0 |
| A generic JSON three-way merge | 138/191 · 155/219 | **11/45 · 6/39** | 0 |
| Relate's "keep one, replay the other" advice | 191/191 · 219/219 | **45/45 · 39/39** (last writer wins) | 0 |
| **Graft** | **191/191 · 218/219** | **0/45 · 0/39** | **0** |

The one miss is a false alarm: Graft stopped on a change it could have merged. It never merged a real conflict
silently. [tests/test_scenarios.py](tests/test_scenarios.py) adds 11 real-world scenarios modelled on Relate's
cookbook, from a GDPR delete racing a new fact to three agents and two merges in a row; the docs
[walk through each one](https://rahulkaushal04.github.io/relate-graft/use-cases.html).

## Documentation

| Page | What it covers |
|---|---|
| [Quickstart](https://rahulkaushal04.github.io/relate-graft/quickstart.html) | Install, build a store, merge it twice: once clean, once a real conflict |
| [How Graft works](https://rahulkaushal04.github.io/relate-graft/concepts.html) | The six steps in full, with links to the source |
| [Watch it merge](https://rahulkaushal04.github.io/relate-graft/walkthrough.html) | Five real scenarios, animated step by step |
| [Real-world scenarios](https://rahulkaushal04.github.io/relate-graft/use-cases.html) | All 11 scenarios: context, objective, workflow, outcome |
| [Test your own data](https://rahulkaushal04.github.io/relate-graft/test-your-own-data.html) | Graft on a schema it has never seen, plus a rule you write yourself |
| [Reference](https://rahulkaushal04.github.io/relate-graft/reference.html) | Every CLI command, MCP tool and Python API call |

## Limits

- **A label whose nodes change needs a uniqueness constraint.** Without one, an edited node can't be told apart from
  one deleted and another added, so Graft reports the change instead of merging it.
- **Time ordering needs a model.** Only Relate's agent-memory model says what a fact and a question are. Other
  schemas get the general merge, plus any rules you add as a `Model`.
- **"Same question" is a similarity score, so Graft only asks.** The threshold is 0.95 on Relate's score
  (`SAME_QUESTION` in [models/memory.py](src/graft/models/memory.py)); the right value depends on your embedding
  model.
- **Some conflicts are invisible to any snapshot merge, git's included.** A merge only sees what each branch ended
  up with: if a branch wrote back a value the base already had, nothing shows it.
- **Not handled:** octopus merges (three or more branches at once). Not tested: corrupted store files, two Graft
  processes on one repository at once, and stores much larger than a few thousand nodes.

## License

[Apache-2.0](LICENSE)
