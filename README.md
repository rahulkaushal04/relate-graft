<div align="center">

<img src="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/logo.svg" width="96" alt="Graft logo">

# Graft

**Merge agent memory as a graph, not as text.**

A semantic three-way merge for [Relate](https://relatedb.ai) graph stores, with a git integration, a Claude Code hook,
an MCP server for agents, and a merge viewer that runs Relate in the browser.

[![Relate by Neo4j Hackathon](https://img.shields.io/badge/Relate_by_Neo4j-Hackathon_2026-018bff)](https://relate.devpost.com)
[![Relate 1.0.1](https://img.shields.io/badge/Relate-1.0.1-13865b)](https://relatedb.ai)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)](https://github.com/rahulkaushal04/relate-graft/blob/main/pyproject.toml)
[![MCP server](https://img.shields.io/badge/MCP-server-6b4fbb)](#agents-claude-code-and-mcp)
[![Tests: 26](https://img.shields.io/badge/tests-26_passing-brightgreen)](https://github.com/rahulkaushal04/relate-graft/tree/main/tests)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/rahulkaushal04/relate-graft/blob/main/LICENSE)

[Why](#why) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Agents](#agents-claude-code-and-mcp) ·
[Viewer](#the-merge-viewer) · [Results](#results) · [For judges](#for-judges)

</div>

```console
$ git merge agent-b
CONFLICT (content): Merge conflict in memory/graph.json
Automatic merge failed; fix conflicts and then commit the result.

$ graft resolve memory
graft merged the Relate store memory (memory model, 19 nodes, 33 relationships) and staged it. Commit to finish the merge.
  note: chronological slot chain docs/owner 2
  note: chronological slot chain relate/release-reviewer 3
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/viewer-merge-dark.png">
  <img src="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/viewer-merge-light.png" alt="The Graft merge viewer: two agents' memory branches merged. Facts from each branch are coloured blue and amber, and the SUPERSEDES chains Graft rebuilt are green.">
</picture>

## Why

Relate recommends keeping an agent's memory in git as a directory store, so every session's writes show up as a
reviewable diff ([diffable memory](https://relatedb.ai/docs/guides/agents/diffable-memory/)). That works until two
agents, or two branches, write the same memory. Relate's own guide lists the failure:

> A merge conflict in `graph.json` and `manifest.json` · Two branches each wrote the memory; git cannot merge two
> versions of a one-line file · Remedy: Keep one side's `memory/` whole, then replay the other session's statements.

The remedy throws one branch away and needs a statement log that nobody commits. The Relate ideas list says it
plainly: *"Real merging is deliberately deferred"* ([relate-ideas](https://github.com/jexp/relate-ideas)). With
parallel agents, a branch per task, and CI jobs that all write memory, this is the normal case.

**Graft is that merge.** It reads the three versions of a store from git (base, ours, theirs) and merges them as
graphs:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/diagram-why-dark.png">
  <img src="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/diagram-why-light.png" alt="Two agents correct who reviews releases on separate branches. Keeping one side loses agent B's correction; Graft keeps both and rebuilds one SUPERSEDES chain in recordedAt order with exactly one current fact.">
</picture>


- **It keeps both branches' work.** Every compatible change from both sides lands in the result.
- **It orders concurrent corrections in time.** If agent A and agent B each corrected the same fact, the merged
  `SUPERSEDES` chain is the one a single agent would have written after seeing both sessions in order.
- **It checks the memory's own rules.** For example, a slot holds exactly one current fact. A merge that breaks a
  rule is a conflict, never a silent write.
- **It refuses to guess.** A real disagreement (two different names for the same person) becomes a conflict with an
  ID. An agent or a human settles it, with the evidence each branch added.
- **It always writes a valid store.** The result is written through Relate, never as hand-edited files.

## Quick start

Requirements: Python 3.10+, git, and [uv](https://docs.astral.sh/uv/) (or pip).

```bash
git clone https://github.com/rahulkaushal04/relate-graft && cd relate-graft
make install   # .venv with graft, the MCP SDK and pytest
make test      # 26 tests, about 15 seconds
make demo      # two agents, two branches: git merge fails, graft resolves it; then a real conflict, settled over MCP
make view      # the merge viewer on http://localhost:8000
```

To use Graft in your own project:

```bash
pip install "relate-graft[mcp] @ git+https://github.com/rahulkaushal04/relate-graft"
```

```bash
graft install memory            # once per store: mark its files binary, so git never writes conflict markers into them
git merge other-branch          # git reports a conflict in memory/
graft resolve memory            # merge the graphs and stage the result, or stop and list the conflicts
graft explain <conflict-id>     # base, ours and theirs values, plus the evidence each branch added
graft resolve memory --choose <conflict-id>=theirs
git commit
```

<details>
<summary><b>All commands</b></summary>

| Command | What it does |
|---|---|
| `graft install STORE` | Adds `STORE/** binary` (or `STORE.rl binary`) to `.gitattributes`, so git leaves the store's files alone |
| `graft resolve STORE [--choose ID=CHOICE]…` | During a `git merge`: merges the store, writes it back and stages it. Exits 1 with the open conflicts if it can't |
| `graft status` | JSON: is a merge in progress, and each store's open conflicts |
| `graft explain ID` | One conflict: each side's value, and the neighbours each branch added since the base |
| `graft merge BASE OURS THEIRS -o OUT` | Merges three store directories outside git |
| `graft check STORE` | Runs the model's invariants (for agent memory: one current fact per slot, and so on) |
| `graft view [BASE OURS THEIRS] -o DIR` | Writes the merge viewer for the open merge, or for three stores |
| `graft setup-claude` | Registers the Claude Code hook, the MCP server and a skill in this repository |
| `graft mcp` | Runs the MCP server on stdio |

</details>

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/diagram-pipeline-dark.png">
  <img src="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/diagram-pipeline-light.png" alt="Graft exports base, ours and theirs from git; matches nodes by key, diffs three ways, rebuilds SUPERSEDES chains and checks invariants. If all hold it writes and stages the store; otherwise it reports conflicts, takes a decision and re-runs.">
</picture>

| Step | What Graft does | Relate feature it relies on |
|---|---|---|
| **Identity** | Matches nodes across versions by their uniqueness keys, because each branch mints its own internal IDs. Nodes without a key are matched by content hash, so a change to one is flagged, not guessed. | `SHOW CONSTRAINTS` |
| **Lineage** | Same key with a new element ID means the node was deleted and re-created, which is different from edited. | `elementId()` |
| **Three-way merge** | Element by element and property by property: a one-sided change is taken, the same property changed two ways is a conflict, and delete beats a concurrent modify. | Cypher reads of each version |
| **Referential integrity** | An edge to a deleted node is dropped and reported. An edge to the old element of a replaced node is a conflict. | relationship endpoints |
| **Resolver** (agent memory) | For every slot the merge touched, rebuilds the `Fact` chain in `recordedAt` order. | Relate's [agent-memory model](https://relatedb.ai/docs/guides/agents/model-agent-memory/) |
| **Invariants** | Runs Cypher checks on the merged store: one current fact per slot, a fact superseded at most once, every fact has provenance, no `SUPERSEDES` cycles. | Cypher, including quantified path patterns |
| **Write** | Writes a fresh store with the base's codec and schema, with datetimes and vectors intact. | schema-as-files, `RELATE_SNAPSHOT_FORMAT` |

The invariants matter. Two agents that each write the *first* fact into an empty slot merge "cleanly" as structure,
yet leave two current facts. The [benchmark](#results) found 27 such cases out of 150, and every one is caught.

## Agents: Claude Code and MCP

```bash
graft setup-claude   # merges into .claude/settings.json and .mcp.json, and adds .claude/skills/graft
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/diagram-agents-dark.png">
  <img src="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/diagram-agents-light.png" alt="Architecture: Claude Code runs git merge and git commit in the repository. The graft hook (after each Bash call) and the graft MCP server (explain, resolve) both drive one merge core, which writes the merged memory/ store and keeps merge state in .git/graft/, which is never committed.">
</picture>

- **Hook.** `graft hook` runs after every Bash call. It's registered on both `PostToolUse` and
  `PostToolUseFailure`, since a failed `git merge` can exit with either code (a pipe hides the failure). It does
  nothing unless a merge is in progress with a Relate store in it. Then it merges what it can and tells the agent,
  through `additionalContext`, either "merged and staged" or the open conflicts with their IDs.
- **MCP tools.**
  - `graft_status` lists the open merges and their conflicts.
  - `graft_explain(conflict_id)` returns each side's value plus the evidence: the neighbours each branch added since
    the base. For agent memory, those are the episodes a fact came `FROM` or that `MENTION` an entity.
  - `graft_resolve(conflict_id, choice)` records a decision and re-runs the merge.
- **Merge state** lives in `.git/graft/<store>/` and is never committed. It holds the three exported versions,
  `decisions.json`, `report.json`, and the same report as a small Relate store, `(:Merge)-[:HAS]->(:Conflict)`,
  that you can query with Cypher.

This loop was tested in a real headless Claude Code session (Sonnet). The prompt was only *"merge agent-d and
finish with a commit"*. The agent loaded the Graft skill, the hook reported the conflict, and the agent called
`graft_explain`. It then chose the branch with the more recent episode (*"it extends the earlier name rather than
contradicting it"*) and called `graft_resolve`. `make demo` part 2 runs the same loop with a scripted agent over a
real stdio MCP connection.

## The merge viewer

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/viewer-conflict-dark.png">
  <img src="https://raw.githubusercontent.com/rahulkaushal04/relate-graft/main/assets/viewer-conflict-light.png" alt="The merge viewer on a real conflict: Kim's name differs between branches, the Kim node has a red ring, and the conflict card offers graft_resolve to ours or theirs.">
</picture>

`graft view -o DIR` writes a static page that **runs Relate itself, compiled to WebAssembly**, in a web worker. The
page loads base, ours, theirs, the merge, and the merge under each choice of each conflict into separate in-memory
Relate stores, then draws and queries them with Cypher. Every node and edge on screen came back from a `MATCH`.

- **Base, Ours, Theirs and Merged** share one layout, so a changed element keeps its place and only its colour
  changes:

  | Colour | Meaning |
  |---|---|
  | blue | from ours |
  | amber | from theirs |
  | green, animated | written by the merge |
  | faint | removed |
  | red ring | in conflict |

  **Play merge** steps through the four views in order. Each slot's facts are stacked oldest first, so a rebuilt
  `SUPERSEDES` chain reads top to bottom.
- **Conflicts** show their base, ours and theirs values, with one button per choice that shows the merge
  `graft_resolve` would write.
- **The Cypher console** runs against any version, with ready-made queries for current facts, correction chains,
  the invariants and provenance.

[docs/](https://github.com/rahulkaushal04/relate-graft/tree/main/docs) holds the viewer for both of the demo's merges, and `make view` regenerates and serves it. Add `#1`
to the URL to open the conflict. The page loads `@relate/relate-wasm@1.0.1` and d3 from public CDNs, so it needs a
network connection. It has been checked in Chrome.

## Results

Every number here comes from `make bench` (full output: [bench/RESULTS.md](https://github.com/rahulkaushal04/relate-graft/blob/main/bench/RESULTS.md)). Each scenario is a
real Relate store with two branches of random concurrent edits, scored against a ground truth computed
independently of the merge. Graft was developed on other seeds; these seeds were held out.

**Agent memory** (Relate's agent-memory model, 150 scenarios). The truth is to replay every episode of both
branches in time order, which is what one agent that saw everything would hold.

| Method | Equals the truth | Flagged (safe) | Silently wrong | Corrupt |
|---|---:|---:|---:|---:|
| `git merge` (text) | 10 | 140 | 0 | 0 |
| Structural JSON three-way merge | 10 | 140 | 0 | 0 |
| Graft, structure + invariants | 77 | 73 | **0** | 0 |
| **Graft + memory resolver** | **149** | 1 | **0** | **0** |

**Generic graph** (people, projects, `WORKS_ON`; seeds 7 and 11). The truth is to apply branch A then B, and B
then A; if the two agree, that graph is the correct merge.

| Method | Clean merges correct | Real conflicts silently merged | Wrong or corrupt |
|---|---:|---:|---:|
| `git merge` (text) | 1/191 · 0/219 | 0 | 0 |
| Structural JSON three-way merge | 138/191 · 155/219 | **11/45 · 6/39** | 0 |
| Relate's "replay" remedy | 191/191 · 219/219 | **45/45 · 39/39** (last writer wins) | 0 |
| **Graft** | **191/191 · 218/219** | **0/45 · 0/39** | **0** |

The one miss on seed 11 is a false alarm: Graft flagged a change it could have merged. Roughly a third of
order-dependent conflicts can't be seen by *any* snapshot merge (see [Limits](#limits)); RESULTS.md counts them
separately.

## For judges

| Criterion | Where to look |
|---|---|
| **Uses Relate, connected context** | [How it works](#how-it-works): identity from `SHOW CONSTRAINTS`, lineage from `elementId`, invariants in Cypher, schema-as-files, all three codecs plus `.rl` stores, and Relate's WebAssembly build in the [viewer](#the-merge-viewer). The merge depends on relationships: `SUPERSEDES` chains, `FROM` provenance, edge endpoints. |
| **Functionality, completeness** | `make test`: 26 tests covering every merge rule, the memory model, real `git merge` → `graft resolve` → fresh clone (JSON, markdown, Parquet, `.rl`), the hook, the MCP tools, and the viewer export. Also `make demo` and `make bench`. |
| **Usefulness** | [Why](#why): a failure that Relate's own docs list for the workflow they recommend. |
| **Agent-native** | [Agents](#agents-claude-code-and-mcp): the hook and MCP tools, tested in a live Claude Code session. |
| **Documentation, reproducibility** | `make install && make test && make demo` from a fresh clone. `make bench` regenerates the results. |
| **Creativity** | A three-way merge for embedded graph databases, with domain invariants and a time-ordered resolver for Relate's bitemporal memory model. |

## Project layout

```text
src/graft/
  merge.py         three-way graph merge: identity, lineage, properties, edges, conflict IDs, decisions
  models/memory.py Relate agent-memory model: Cypher invariants and the time-ordered SUPERSEDES resolver
  store.py         reading and writing stores through Relate (codecs, schema, .rl)
  session.py       merge state in .git/graft/, explain, the conflict graph
  gitops.py        resolve, status, install
  hook.py          Claude Code hook          mcp_server.py   MCP tools
  claude.py        graft setup-claude        view.py         viewer export
  viewer/          the static viewer: Relate WebAssembly in a worker, d3 drawing
tests/             26 tests (pytest)
bench/run.py       benchmark against git, a structural JSON merge and Relate's replay remedy
examples/demo.py   the two-part demo; examples/team-memory/ is its merged store
docs/              the viewer for the demo's merges
```

**Where the data lives:** [examples/team-memory/](https://github.com/rahulkaushal04/relate-graft/tree/main/examples/team-memory) is a persistent Relate store (directory,
`json` codec): two agents' sessions, merged by Graft. Open it with `relate --database examples/team-memory
--read-only`, or check it with `graft check examples/team-memory`. Commit Relate stores **whole**: the
`.cypherlite.lock` and `.cypherlite.writer` files mark a directory's storage role, and a clone without them won't
open.

## Limits

- **Snapshot-invisible conflicts.** A snapshot merge sees only what each branch's store ended up as. If a branch
  wrote a value the base already had, no snapshot merge can see that write; git has the same limit. The benchmark
  counts these separately.
- **The resolver is model-specific.** Graft ships invariants and a resolver for Relate's agent-memory model. Other
  schemas get the generic merge plus any invariants you add.
- **Keys.** A label whose nodes change needs a uniqueness constraint. Without one, Graft flags the change rather
  than guessing.
- **`.rl` stores** have no schema files, so Graft rebuilds the schema from `SHOW CONSTRAINTS` and `SHOW INDEXES`.
  It handles node uniqueness constraints and node range indexes only.
- **One merge at a time.** Plain `git merge` only: rebases and octopus merges aren't handled.
- **`graft setup-claude`** writes the absolute path of the current Python into the Claude Code config, so the
  config isn't portable between machines.

## Built with

[Relate](https://relatedb.ai) 1.0.1: its Python client (`relate-db`), Cypher, `SHOW CONSTRAINTS`, element IDs,
schema-as-files, the JSON, markdown and Parquet codecs, `.rl` stores, and `@relate/relate-wasm`. Plus git, the
[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and [d3](https://d3js.org).

Development used AI coding assistance (Claude Code). Before any product code was written, the design was tested
against non-graph baselines with kill tests whose pass criteria were fixed in advance.

## License

[Apache-2.0](https://github.com/rahulkaushal04/relate-graft/blob/main/LICENSE)
