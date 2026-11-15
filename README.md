# Graft

**Merge agent memory as a graph, not as text.** When two agents, or two git branches, change the same
[Relate](https://relatedb.ai) store, Graft merges the graphs: it auto-merges what's compatible, orders concurrent
corrections in time, checks the memory's own invariants, and never writes a broken or silently wrong store.

```
$ git merge agent-b
CONFLICT (content): Merge conflict in memory/graph.json
$ graft resolve memory
graft merged the Relate store memory (memory model, 19 nodes, 33 relationships) and staged it. Commit to finish the merge.
  note: chronological slot chain docs/owner 2
  note: chronological slot chain relate/release-reviewer 3
```

## For judges

| Criterion | Where it is answered |
|---|---|
| Relate and connected context | [How it uses Relate](#how-it-uses-relate): identity from the store's own uniqueness constraints, lineage from element IDs, referential integrity, invariants written in Cypher, the schema replayed from `schema-as-files`, all three codecs |
| Functionality and completeness | `make test` (26 tests: every merge rule, the agent-memory model, real `git merge` → `graft resolve` → fresh clone on JSON, markdown, Parquet and single-file `.rl` stores, the Claude Code hook, the MCP tools, the viewer export), `make demo`, `make view`, `make bench` |
| Usefulness | [Use case](#use-case): a failure that Relate's own docs list for the workflow they recommend, and that the Relate ideas list calls "deliberately deferred" |
| Documentation and reproducibility | `make install && make test && make demo` from a fresh clone; `make bench` regenerates [bench/RESULTS.md](bench/RESULTS.md) |
| Creativity | Three-way merge for embedded graph stores, with domain invariants and a chronological resolver for Relate's bitemporal memory model |

## Use case

Relate recommends committing an agent's memory to git as a diffable directory store, so a session's writes can be
reviewed as a diff ([diffable memory](https://relatedb.ai/docs/guides/agents/diffable-memory/)). The same guide
lists what happens when two branches both write the memory:

> A merge conflict in `graph.json` and `manifest.json` · Two branches each wrote the memory; git cannot merge two
> versions of a one-line file · Remedy: Keep one side's `memory/` whole, then replay the other session's statements
> on it; `MERGE` writes only what is missing.

That remedy discards one branch, and it needs a statement log nobody commits. With parallel agents, a branch per
task and CI jobs that all write memory, this is the normal case, not an edge case. The Relate ideas list puts it
plainly: "Real merging is deliberately deferred" ([Clone, Fork, Pull, Push](https://github.com/jexp/relate-ideas)).

**Who benefits:** anyone who keeps Relate memory in git, from agent builders with several agents on one store to
teams that branch per task.

**Which relationships matter:**
- `(:Fact)-[:SUPERSEDES]->(:Fact)` chains: a slot holds one current fact, and concurrent corrections must be ordered.
- `(:Fact)-[:FROM]->(:Episode)` provenance.
- The endpoints of every relationship, which must survive the merge.

## How it uses Relate

- **Mode: directory store.** The committed example ([examples/team-memory/](examples/team-memory/)) uses the `json`
  codec; Graft works the same with `markdown` and the default `parquet` (tested end to end).
- **Also:** single-file `.rl` stores (same merge, tested end to end), and Relate's WebAssembly build, which runs the
  [merge viewer](#see-a-merge-the-viewer) in the browser.
- **Why this mode:** it's the mode Relate recommends for memory in git; a directory store is what branches change and
  what Graft merges. Graft reads base, ours and theirs from git, merges them through Relate's Python client, and
  writes a fresh store through Relate, so the result is always a valid store, never hand-edited files.
- **What the graph models:** whatever the store holds. For Relate's
  [agent-memory model](https://relatedb.ai/docs/guides/agents/model-agent-memory/) (Entity, Episode, Fact,
  `MENTIONS`, `FROM`, `ABOUT`, `SUPERSEDES`, valid and record time), Graft adds invariants and a resolver.

How the merge uses the graph:

1. **Identity:** node keys come from the store's single-property uniqueness constraints (`SHOW CONSTRAINTS`), because
   both branches mint colliding internal IDs. Nodes of unkeyed labels are matched by content hash, so a *change* to
   one is flagged, not guessed.
2. **Lineage:** same key plus a new element ID means the node was deleted and re-created, which is not the same as
   edited.
3. **Three-way merge, element by element and property by property.** A one-sided change is taken; the same property
   changed differently is a conflict; delete beats a concurrent modify (either application order ends that way);
   replace vs modify and add/add are conflicts.
4. **Referential integrity:** an edge to a node that ends up deleted is dropped and reported; an edge created against
   the old element of a replaced node is a conflict.
5. **Invariants, in Cypher, on the merged store.** For the memory model: one current fact per slot, a fact superseded
   at most once, every fact has provenance, `SUPERSEDES` is acyclic. A violation is a conflict, never a silent
   write. Structure alone is not enough: two agents that each write the first fact into an empty slot merge "cleanly"
   and leave two current facts.
6. **Chronological resolver (memory model):** for every slot the merge touched, rebuild the `Fact` chain in
   `recordedAt` order, as one agent that saw every episode in time order would have written it.
7. **Write:** a fresh store with the base's codec, its schema replayed from `.cypherlite/schema/schema.cypher`, and
   typed values (datetimes, vectors) intact.

## Setup and run

Prerequisites: Python 3.10+, git, and [uv](https://docs.astral.sh/uv/) (or `pip`).

```bash
make install     # .venv with graft, the MCP SDK and pytest (or: pip install -e '.[dev]')
make test        # 26 tests, about 15 seconds
make demo        # git merge fails, graft resolve merges; then a real conflict, settled by an agent over MCP
make view        # the merge viewer on http://localhost:8000 (Relate in the browser, as WebAssembly)
make bench       # regenerate bench/RESULTS.md (about 15 minutes); make bench-quick for a short run
```

In your own repository:

```bash
graft install memory          # once: mark the store's files binary so git never writes conflict markers into them
git merge other-branch        # git reports a conflict in memory/
graft resolve memory          # merge the store semantically and stage it; or list the conflicts and stop
graft explain <id>            # a conflict: base / ours / theirs values, and the evidence each branch added
graft resolve memory --choose <id>=theirs
git commit
```

Outside git: `graft merge BASE OURS THEIRS -o OUT`. To check a store's invariants: `graft check memory`.

## With agents (Claude Code)

```bash
pip install 'relate-graft[mcp]'
graft setup-claude            # merges into .claude/settings.json and .mcp.json; adds .claude/skills/graft
```

- **Hook.** `graft hook` runs after every Bash call (registered on `PostToolUse` and `PostToolUseFailure`, since a
  conflicted `git merge` exits non-zero). It does nothing unless a git merge is in progress with a Relate store in
  it. Then it merges what it can, stages it, and tells the agent in `additionalContext`: merged, or the open
  conflicts with their IDs.
- **MCP server** (`graft mcp`, stdio): `graft_status`, `graft_explain(conflict_id)` and
  `graft_resolve(conflict_id, choice)`. `graft_explain` returns the connected context the agent needs to decide: the
  neighbours each branch added since the base, for memory the episodes a fact came `FROM` or that `MENTION` an
  entity. Graft never guesses a real conflict; the agent decides, with evidence, and the decision is recorded.
- **Merge state** lives in `.git/graft/<store>/` (never committed): the three exported versions, `decisions.json`,
  `report.json`, and the same report as a small Relate store, `(:Merge)-[:HAS]->(:Conflict)`, queryable with Cypher.

`make demo` part 2 runs this loop for real: two agents give Kim different full names, `git merge` fails, the hook
reports conflict `property on Entity kim .name`, and the script, playing the agent, calls `graft_explain` and
`graft_resolve` on the MCP server over stdio and picks the branch with the more recent episode.

## See a merge: the viewer

`graft view -o DIR` (during a merge, or `graft view BASE OURS THEIRS -o DIR`) writes a static page. The page runs
Relate itself, as WebAssembly, in a worker: it loads base, ours, theirs, the merge, and the merge under each choice of
each conflict into separate in-memory Relate stores, then draws and queries them with Cypher. Nothing is drawn straight from
a file: every node and edge on screen came back from a `MATCH`.

- **Base / Ours / Theirs / Merged**, with one layout for all four, so what changed stands still while it changes
  colour: from ours (blue), from theirs (amber), written by the merge (green, moving), removed (faint), in conflict
  (red ring). **Play merge** steps through them. A slot's facts stack in time order, so a rebuilt `SUPERSEDES` chain
  reads top to bottom.
- **Conflicts:** each one with its base, ours and theirs values, and a button per choice that shows the merge
  `graft_resolve` would write.
- **A Cypher console** against any version: current facts, correction chains, the invariants, provenance.

[docs/](docs/) is the viewer for both of the demo's merges (`make view` regenerates and serves it). It loads
`@relate/relate-wasm@1.0.1` and d3 from public CDNs, so it needs a network connection; it was checked in Chrome.

## Where the data lives

- [examples/team-memory/](examples/team-memory/): the persistent Relate store (directory, `json` codec) produced by
  `make demo`. It's two agents' sessions merged by Graft: open it with the Relate CLI (`relate --database examples/team-memory --read-only`)
  or `graft check examples/team-memory`.
- [bench/RESULTS.md](bench/RESULTS.md): benchmark output.

Commit Relate stores **whole**: `.cypherlite.lock` and `.cypherlite.writer` mark a directory's storage role, and a
clone without them fails to open ("ambiguous legacy storage role").

## Results

Every number below comes from `make bench` ([bench/RESULTS.md](bench/RESULTS.md)). Each scenario is a real Relate
store, two branches of random concurrent edits, and a ground truth computed independently of the merge. Graft was
developed on other seeds; these seeds were held out.

**Generic graph** (people, projects, `WORKS_ON`). Truth: apply branch A then B and B then A; if they agree, that
graph is the correct merge.

| Method | Clean merges correct (seed 7 · seed 11) | Visible conflicts silently merged | Wrong or corrupt stores |
|---|---|---|---|
| `git merge` (text) | 1/191 · 0/219 (flags everything) | 0 | 0 |
| Structural JSON 3-way merge | 138/191 · 155/219 | **11/45 · 6/39** | 0 |
| Relate's "replay" remedy (needs a statement log) | 191/191 · 219/219 | **45/45 · 39/39** (last writer wins) | 0 |
| **Graft** | **191/191 · 218/219** | **0/45 · 0/39** | **0** |

The one seed-11 miss is a false alarm (flagged, not merged). About 35% of order-dependent conflicts are invisible to
any snapshot merge (see [Limits](#limits)); they're reported separately in [bench/RESULTS.md](bench/RESULTS.md).

**Agent memory** (Relate's agent-memory model, 150 scenarios, seed 202). Truth: replay every episode of both
branches in time order, which is what one agent that saw everything would hold.

| Method | Equals the truth | Flagged (safe) | Silently wrong | Corrupt |
|---|---|---|---|---|
| `git merge` (text) | 10 | 140 | 0 | 0 |
| Structural JSON 3-way merge | 10 | 140 | 0 | 0 |
| Graft, structure + invariants | 77 | 73 | **0** | 0 |
| **Graft + memory resolver** | **149** | 1 | **0** | **0** |

The 73 scenarios Graft flags without the resolver are exactly the ones where both agents wrote the same slot.  46 are
plain structural conflicts (both agents closed the same old fact). The other **27 merge "cleanly" by structure but
would leave two current facts in one slot**: without the invariant check they would be silently wrong. The resolver merges all but one correctly.

## Limits

- **Snapshot-invisible conflicts:** a snapshot merge only sees what each branch's store ended up as. If one branch's
  write was a no-op in its own branch (it set a value the base already had), no snapshot merge can see the conflict;
  git has the same limit. These are counted separately in the benchmark.
- **The resolver is model-specific:** Graft ships invariants and a resolver for Relate's agent-memory model. Other
  schemas get the generic merge plus whatever invariants you add.
- **Keys:** labels whose nodes change need a uniqueness constraint (Relate's agent-memory model has one on every
  label); without one, Graft flags the change instead of guessing.
- **Single-file `.rl` stores** merge like directory stores. A `.rl` file has no schema files, so Graft rebuilds the
  schema from `SHOW CONSTRAINTS` and `SHOW INDEXES`: node uniqueness constraints and node range indexes only.
- **One merge at a time:** merge state is per store in `.git/graft/`; rebases and octopus merges are not handled.

## Built with

Relate 1.0.1 through its Python client (`relate-db`): Cypher, `SHOW CONSTRAINTS`, element IDs, `schema-as-files`, the
JSON, markdown and Parquet codecs. Git for the three versions. Development used AI coding assistance (Claude Code);
the design was validated by pre-registered kill tests against non-graph baselines before any product code was written.

Licence: Apache-2.0.
