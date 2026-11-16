<div align="center">

<img src="assets/logo.svg" width="96" alt="Graft logo">

# Graft

**Merge agent memory as a graph, not as text.**

A semantic three-way merge for [Relate](https://relatedb.ai) graph stores, with a git integration, a Claude Code hook,
an MCP server for agents, and a merge viewer that runs Relate in the browser.

[![Relate by Neo4j Hackathon](https://img.shields.io/badge/Relate_by_Neo4j-Hackathon_2026-018bff)](https://relate.devpost.com)
[![Relate 1.0.1](https://img.shields.io/badge/Relate-1.0.1-13865b)](https://relatedb.ai)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![MCP server](https://img.shields.io/badge/MCP-server-6b4fbb)](#agents-claude-code-and-mcp)
[![Tests: 67](https://img.shields.io/badge/tests-67_passing-brightgreen)](tests/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[Why](#why) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Agents](#agents-claude-code-and-mcp) ·
[Viewer](#the-merge-viewer) · [Results](#results) · [Scenarios](#real-world-scenarios) · [Library](#use-as-a-library) · [For judges](#for-judges)

</div>

```console
$ git merge agent-b
CONFLICT (content): Merge conflict in memory/graph.json
Automatic merge failed; fix conflicts and then commit the result.

$ graft resolve memory
graft merged the Relate store memory (memory model, 19 nodes, 33 relationships) and staged it. Run `git commit` to finish.
  Rebuilt the correction chain of relate/release-reviewer (3 facts) in time order.
  Rebuilt the correction chain of docs/owner (2 facts) in time order.
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/viewer-merge-dark.png">
  <img src="assets/viewer-merge-light.png" alt="The Graft merge viewer: two agents' memory branches merged. Facts from each branch are coloured blue and amber, and the SUPERSEDES chains Graft rebuilt are green.">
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
graphs. Two terms from Relate's agent-memory model come up below. A **slot** is one question the memory answers,
such as "who reviews releases". A correction never deletes the old fact: it closes it and links the new fact to it
with a **`SUPERSEDES`** relationship, so each slot keeps a chain of facts with exactly one current.

The picture shows the case git cannot handle: two agents each correct the same slot on their own branch.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-why-dark.png">
  <img src="assets/diagram-why-light.png" alt="Two agents correct who reviews releases on separate branches. Keeping one side loses agent B's correction; Graft keeps both and rebuilds one SUPERSEDES chain in recordedAt order with exactly one current fact.">
</picture>


- **It keeps both branches' work.** Every compatible change from both sides lands in the result.
- **It orders concurrent corrections in time.** If agent A and agent B each corrected the same fact, the merged
  `SUPERSEDES` chain is the one a single agent would have written after seeing both sessions in order.
- **It checks the memory's own rules.** For example, a slot holds exactly one current fact. A merge that breaks a
  rule is a conflict, never a silent write.
- **It applies that rule by meaning too.** Agents on separate branches cannot see each other's facts, so two of them
  may answer the same question under different slot names. Graft finds such pairs with Relate's vector search, the
  same search agents recall with, and asks whether they are one question.
- **It refuses to guess.** A real disagreement (two different names for the same person) becomes a conflict with an
  ID. An agent or a human settles it, with the evidence each branch added.
- **It always writes a valid store.** The result is written through Relate, never as hand-edited files.

## Quick start

Requirements: Python 3.10+, git, and [uv](https://docs.astral.sh/uv/) (or pip).

```bash
git clone https://github.com/rahulkaushal04/relate-graft && cd relate-graft
make install   # .venv with graft, the MCP SDK and pytest
make test      # 67 tests, about 40 seconds
make demo      # git merge fails, graft resolves it; a real conflict, settled over MCP; the same question in two slots
make view      # the merge viewer on http://localhost:8000
```

To use Graft in your own project:

```bash
pip install "relate-graft[mcp] @ git+https://github.com/rahulkaushal04/relate-graft"
```

```bash
graft install memory            # once per store: mark its files binary, so git never writes conflict markers into them
git merge other-branch          # or a rebase or cherry-pick: git reports a conflict in memory/
graft resolve memory            # merge the graphs and stage the result, or stop and list the conflicts
graft explain <conflict-id>     # base, ours and theirs values, plus the evidence each branch added
graft resolve memory --choose <conflict-id>=theirs
git commit                      # or git rebase --continue / git cherry-pick --continue, as graft says
```

<details>
<summary><b>All commands</b></summary>

| Command | What it does |
|---|---|
| `graft install STORE` | Adds `STORE/** binary` (or `STORE.rl binary`) to `.gitattributes`, so git leaves the store's files alone |
| `graft resolve STORE [--choose ID=CHOICE]…` | During a `git merge`, `rebase` or `cherry-pick`: merges the store, writes it back, stages it and names the command that finishes the operation. Exits 1 with the open conflicts if it can't |
| `graft status` | JSON: is a merge, rebase or cherry-pick in progress, and each store's open conflicts |
| `graft explain ID` | One conflict: each side's value, and the neighbours each branch added since the base |
| `graft merge BASE OURS THEIRS -o OUT` | Merges three store directories outside git |
| `graft check STORE` | Runs the model's invariants (for agent memory: one current fact per slot, and so on) |
| `graft view [BASE OURS THEIRS] -o DIR` | Writes the merge viewer for the open merge, or for three stores |
| `graft setup-claude` | Registers the Claude Code hook, the MCP server and a skill in this repository |
| `graft mcp` | Runs the MCP server on stdio |

</details>

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-pipeline-dark.png">
  <img src="assets/diagram-pipeline-light.png" alt="Graft exports base, ours and theirs from git; matches nodes by key, diffs three ways, rebuilds SUPERSEDES chains and checks invariants. If all hold it writes and stages the store; otherwise it reports conflicts, takes a decision and re-runs.">
</picture>

| Step | What Graft does | Relate feature it relies on |
|---|---|---|
| **Identity** | Matches nodes across versions by their uniqueness keys, because each branch mints its own internal IDs. Nodes without a key value are matched by content, and identical copies are counted, so none is lost; a change to one is flagged, not guessed. | `SHOW CONSTRAINTS` |
| **Lineage** | Same key with a new element ID means the node was deleted and re-created, which is different from edited. A store an earlier merge rewrote has new IDs for every node, so Graft merges its changes as edits. | `elementId()` |
| **Three-way merge** | Element by element and property by property: a one-sided change is taken, the same property changed two ways is a conflict, and delete beats a concurrent modify. | Cypher reads of each version |
| **Referential integrity** | An edge to a deleted node is dropped and reported. An edge to the old element of a replaced node is a conflict. | relationship endpoints |
| **Resolver** (agent memory) | For every slot the merge touched, rebuilds the `Fact` chain in `recordedAt` order. | Relate's [agent-memory model](https://relatedb.ai/docs/guides/agents/model-agent-memory/) |
| **Same question** (agent memory) | For each fact new on one branch, searches the other branch's facts by meaning. A new fact in a different slot that answers the same question is a conflict: "same" closes the older one under the newer, "different" keeps both. | `SEARCH … VECTOR INDEX`, the memory model's recall index |
| **Invariants** | Runs Cypher checks on the merged store: one current fact per slot, a fact superseded at most once, every fact has provenance, no `SUPERSEDES` cycles. | Cypher, including quantified path patterns |
| **Write** | Writes a fresh store in the base's codec. Its schema is the union of all three versions, every kind of constraint and index, so one a branch added is kept. Datetimes and vectors stay typed. | `SHOW CONSTRAINTS` and `SHOW INDEXES` (`createStatement`), `RELATE_SNAPSHOT_FORMAT` |

The invariants matter. Two agents that each write the *first* fact into an empty slot merge "cleanly" as structure,
yet leave two current facts. In the [benchmark](#results), 27 of 150 scenarios are like this, and Graft flags all 27.

## Agents: Claude Code and MCP

```bash
graft setup-claude   # merges into .claude/settings.json and .mcp.json, and adds .claude/skills/graft
```

With `graft` on your PATH (`pipx` or `uv tool install`), the config names the `graft` command, so it can be
committed and works on every machine that installs Graft.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-agents-dark.png">
  <img src="assets/diagram-agents-light.png" alt="Architecture: Claude Code runs git merge and git commit in the repository. The graft hook (after each Bash call) and the graft MCP server (explain, resolve) both drive one merge core, which writes the merged memory/ store and keeps merge state in .git/graft/, which is never committed.">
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

The agent needs no instructions in its prompt: the skill and the hook's message tell it what to do. `make demo`
part 2 runs this loop with a scripted agent over a real stdio MCP connection.

## The merge viewer

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/viewer-conflict-dark.png">
  <img src="assets/viewer-conflict-light.png" alt="The merge viewer on a real conflict: agent-c and agent-d disagree on Kim's name. The Kim node has a red ring; the Conflicts card shows base, ours and theirs with Keep ours and Keep theirs; the Invariants card shows 0 violations for each rule.">
</picture>

`graft view -o DIR` writes a static page that **runs Relate itself, compiled to WebAssembly**, in a web worker. The
page loads base, ours, theirs, the merge, and the merge under each choice of each conflict into separate in-memory
Relate stores, then draws and queries them with Cypher. Every figure on the screen comes back from those stores.

- **The header** names the merge: which branch is merged into which, from which base, with their commits. Under
  the title, one sentence gives the answer: ready to commit, or what the branches disagree on.
- **Base, Ours, Theirs and Merged** are figures as well as tabs: each version's size and its change against base.
  All four share one graph layout, so a changed element keeps its place and only its colour changes: blue from
  ours, amber from theirs, green written by the merge, faint removed, a red ring in conflict. Each slot's facts
  stack oldest first, so a rebuilt `SUPERSEDES` chain reads top to bottom. **Play merge** steps through the four.
- **Conflicts** show their base, ours and theirs values. **Keep ours** or **Keep theirs** shows the merge that
  choice makes, and the exact `graft resolve --choose` command that records it.
- **Invariants** runs the memory model's rules as Cypher, in the browser, on whichever version is shown.
- **What the merge changes** counts nodes and relationships by origin and lists what Graft did, in words.
- **The Cypher console** runs against any version.

[docs/](docs/) holds the viewer for the demo's three merges, and `make view` regenerates and serves it. Add `#1` or
`#2` to the URL to open the second or third. The page loads `@relate/relate-wasm@1.0.1`, d3 and IBM Plex from public CDNs, so it
needs a network connection. It has been checked in Chrome, in light and dark, at 1440, 768 and 390px wide.

## Results

Every number here comes from `make bench` (full output: [bench/RESULTS.md](bench/RESULTS.md)). Each scenario is a
real Relate store with two branches of random concurrent edits, scored against a ground truth computed
independently of the merge.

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
order-dependent conflicts can't be seen by *any* snapshot merge (see [Design choices and limits](#design-choices-and-limits)); RESULTS.md counts them
separately.

## Real-world scenarios

[tests/test_scenarios.py](tests/test_scenarios.py) merges real stores modelled on recipes from Relate's own cookbook,
each with its expected result written before it ran:

| Scenario | What happens | What must hold |
|---|---|---|
| 1 | Two agents write different slots of one memory | Every fact from both, no conflict, invariants hold |
| 2 | A codebase context graph (`Crate`, `Doc`, `Chunk`, `ADR`): two edits to one node, a delete racing an edit, the same ADR ingested on both branches | Both edits kept; the delete wins and is reported; the ADR exists once |
| 3 | The same property of one ADR edited two ways | A conflict, with an ID |
| 4 | Two agents continue one agent trajectory, with relationship constraints on `STEP {ts}`; as a directory store and as one `.rl` file | Both continuations, in `ts` order; the constraints kept |
| 5 | A purchase history: several `BOUGHT` relationships between the same two nodes, added on both branches | No purchase lost or duplicated |
| 6 | A refund (one `BOUGHT` deleted) on one branch, a new purchase on the other | The refund applied, the purchase kept |
| 7 | A GDPR delete of a person racing a new fact about them | The person stays erased; the fact kept, its dropped edges reported |
| 8 | Three agents, 300 facts, overlapping corrections across 60 slots, an index added on one branch, two successive real `git merge`s | Equal to one agent replaying every episode in time order; the index survives both merges |
| 9 | A branch deletes and re-creates 2 of 8 nodes while the other edits one of them | A `replace/modify` conflict, never a silent merge |
| 10 | Nodes with no key value of their own: an entity created without its key, two identical tags | Every one of them kept |
| 11 | Two agents answer who reviews releases, one under `relate/release-reviewer`, one under a slot name of its own | A "same question" conflict, found by vector search; after "same", recall returns one current answer, after "different", two |

## Use as a library

The CLI, the hook, the MCP server and the viewer are all built on a small Python API. Use it to merge stores
outside git, for example copies of one memory written by parallel agents:

```python
from graft import check, detect, merge, write

model = detect(base)                                  # Relate's agent-memory model, or generic
result = merge(base, ours, theirs, resolver=model.resolver)
if result.conflicts:
    for c in result.conflicts:
        print(c.id, c.kind, c.key, c.choices)         # settle them: merge(..., decisions={c.id: "theirs"})
else:
    write(out, [base, ours, theirs], result.nodes, result.rels)
    assert check(out, model.invariants) == {}         # the model's rules, as Cypher
```

`base`, `ours` and `theirs` are paths to Relate stores (directories or `.rl` files); `out` is a new path for the merged
store; `write` refuses one that exists. `describe(note)` turns `result.notes` into sentences. A model of your own is a
`Model(name, resolver, invariants)`. [tests/test_api.py](tests/test_api.py) runs this example as written.

## For judges

| Criterion | Where to look |
|---|---|
| **Uses Relate, connected context** | [How it works](#how-it-works): identity from `SHOW CONSTRAINTS`, lineage from `elementId`, invariants in Cypher, vector search (`SEARCH`) over the memory's recall index, the schema rebuilt from Relate's own `createStatement`s, all three codecs plus `.rl` stores, and Relate's WebAssembly build in the [viewer](#the-merge-viewer). The merge depends on relationships: `SUPERSEDES` chains, `FROM` provenance, edge endpoints. |
| **Functionality, completeness** | `make test`: 67 tests covering every merge rule, [eleven real-world merge scenarios](#real-world-scenarios), the memory model, real `git merge`, `rebase` and `cherry-pick` → `graft resolve` → fresh clone (JSON, markdown, Parquet, `.rl`), the hook, the MCP tools, the viewer export, and the library API as the README shows it. Also `make demo` and `make bench`. |
| **Usefulness** | [Why](#why): a failure that Relate's own docs list for the workflow they recommend. |
| **Agent-native** | [Agents](#agents-claude-code-and-mcp): the hook and MCP tools, tested in a live Claude Code session. |
| **Documentation, reproducibility** | `make install && make test && make demo` from a fresh clone. `make bench` regenerates the results. |
| **Creativity** | A three-way merge for embedded graph databases, with domain invariants and a time-ordered resolver for Relate's bitemporal memory model. |

## Project layout

```text
src/graft/
  __init__.py      the public API: merge, write, check, detect, describe, MODELS, Model, Conflict, MergeResult
  merge.py         three-way graph merge: identity, lineage, properties, edges, conflict IDs, decisions
  store.py         reading and writing stores through Relate (codecs, schema, .rl)
  invariants.py    a model's rules, run as Cypher
  models/          the generic model, and Relate's agent-memory model (memory.py): invariants, the time-ordered
                   resolver, the same-question check
  testing.py       helpers that build example stores (the tests, the benchmark and the demo use them)
  cli.py           the graft command
  git/             merges inside git: session.py keeps state in .git/graft/; ops.py resolve, status, install
  agents/          hook.py (Claude Code hook), mcp_server.py (MCP tools), claude.py (graft setup-claude)
  viewer/          the merge viewer: __init__.py exports a merge, static/ is the page (Relate WebAssembly, d3)
tests/             67 tests (pytest); test_scenarios.py holds the real-world merges, test_api.py the library use
bench/run.py       benchmark against git, a structural JSON merge and Relate's replay remedy
examples/demo.py   the three-part demo; examples/team-memory/ is its first merged store
docs/              the viewer for the demo's merges
```

**Where the data lives:** [examples/team-memory/](examples/team-memory/) is a persistent Relate store (directory,
`json` codec): two agents' sessions, merged by Graft. Query it with the
[Relate CLI](https://relatedb.ai/docs/get-started/install/), or check it with `graft check examples/team-memory`:

```bash
relate --database examples/team-memory --read-only \
  "MATCH (f:Fact) WHERE f.closedAt IS NULL RETURN f.slot AS slot, f.text AS current ORDER BY slot"
```

Commit Relate stores **whole**: the
`.cypherlite.lock` and `.cypherlite.writer` files mark a directory's storage role, and a clone without them won't
open.

## Design choices and limits

Two behaviours are choices, not gaps:

- **Graft never guesses an identity.** A label whose nodes change needs a uniqueness constraint. Without one, a
  changed node cannot be told apart from one deleted and another added, so Graft flags the change instead of
  merging it.
- **Time ordering is per model.** Ordering corrections in time needs to know what a fact and a slot are, which
  Relate's agent-memory model defines. Other schemas get the full generic merge and any invariants you add; a model
  of your own plugs in as a resolver plus Cypher invariants (`graft.models.Model`).
- **"Same question" is a similarity score, so Graft only asks.** Two facts count as candidates when Relate's cosine
  score is 0.95 or more (`SAME_QUESTION` in `models/memory.py`). The right value depends on the embedding model;
  a stricter or looser model needs its own. Graft never merges two facts on the score alone, and skips the check,
  with a note, when the store has no vector index on `Fact.embedding`.

One limit is shared by every snapshot merge, git's included:

- **Snapshot-invisible conflicts.** A merge sees only what each branch's store ended up as. If a branch wrote a
  value the base already had, that write leaves no trace to see. The benchmark counts these cases separately.

Octopus merges (three or more branches at once) are not handled; git itself stops them at the first conflict.

## Built with

[Relate](https://relatedb.ai) 1.0.1: its Python client (`relate-db`), Cypher, vector indexes and `SEARCH`, `SHOW CONSTRAINTS` and
`SHOW INDEXES`, element IDs,
the JSON, markdown and Parquet codecs, `.rl` stores, and `@relate/relate-wasm`. Plus git, the
[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and [d3](https://d3js.org).

AI tools: Graft was written with Claude Code as a coding assistant.

## License

[Apache-2.0](LICENSE)
