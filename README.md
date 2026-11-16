<div align="center">

<img src="assets/logo.svg" width="96" alt="Graft logo">

# Graft

**When two AI agents change the same memory, Graft merges the graphs, not the text.**

A three-way merge for [Relate](https://relatedb.ai) graph stores. It works inside `git merge`, from Claude Code,
over MCP, and as a Python library, and it comes with a merge viewer that runs Relate in the browser.

[![Relate by Neo4j Hackathon](https://img.shields.io/badge/Relate_by_Neo4j-Hackathon_2026-018bff)](https://relate.devpost.com)
[![Relate 1.0.1](https://img.shields.io/badge/Relate-1.0.1-13865b)](https://relatedb.ai)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![MCP server](https://img.shields.io/badge/MCP-server-6b4fbb)](#with-an-ai-agent-claude-code-and-mcp)
[![Tests: 67](https://img.shields.io/badge/tests-67_passing-brightgreen)](tests/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[Try it](#try-it-in-two-minutes) · [Use case](#use-case) · [How it uses Relate](#how-it-uses-relate) ·
[How it works](#how-it-works) · [Use it](#use-graft) · [Viewer](#the-merge-viewer) · [Results](#results) ·
[Data](#where-the-data-lives) · [Limits](#design-choices-and-limits)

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
  <img src="assets/viewer-merge-light.png" alt="Scenario 1 in the merge viewer: what agent-a and agent-b each learned; without Graft, git stops and keeping one side loses agent-b's facts; with Graft, every change is kept and all four memory rules hold.">
</picture>

## The problem in one minute

Relate is a graph database that lives in a folder, like SQLite. Relate's docs suggest keeping an agent's memory
in git, so you can review what the agent learned as a diff
([diffable memory](https://relatedb.ai/docs/guides/agents/diffable-memory/)).

That works for one agent. Now run two agents on two branches. Both learn things, and both write the memory. When
you merge the branches, git sees two different versions of one data file and stops with a conflict. Git compares
lines of text. It cannot tell that agent A added a fact about the docs and agent B added a fact about releases, and
that both should simply be kept.

Relate's own guide lists this failure. Its advice is to keep one side and replay the other side's writes by hand.
The ideas list from one of the hackathon judges says *"Real merging is deliberately deferred"*
([relate-ideas](https://github.com/jexp/relate-ideas)).

**Graft is that merge.** It reads the three versions of the memory that git already has (the common starting
point, your branch and theirs), merges them as graphs, checks the result against the memory's own rules, and writes
a new store through Relate.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-why-dark.png">
  <img src="assets/diagram-why-light.png" alt="Two agents correct who reviews releases on separate branches. Keeping one side loses agent B's correction; Graft keeps both and rebuilds one SUPERSEDES chain in recordedAt order with exactly one current fact.">
</picture>

What Graft does, in plain terms:

- **Keeps everyone's work.** Changes that don't clash are all kept.
- **Puts corrections in time order.** If both agents corrected the same fact, the result is what one agent would
  have written after seeing both sessions, one after the other.
- **Checks the rules of the memory.** For example, a question must have exactly one current answer. A merge that
  breaks a rule is reported, never written silently.
- **Spots the same question asked twice.** Two agents may store the same answer under different names. Graft uses
  Relate's vector search to find such pairs and asks whether they are one question.
- **Asks instead of guessing.** A real disagreement (two different names for one person) becomes a conflict with
  an ID and the evidence from each side. An agent or a person picks.
- **Always writes a valid store.** The result is written by Relate itself, never by editing files.

## Try it in two minutes

You need Python 3.10 or newer, git, and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/rahulkaushal04/relate-graft && cd relate-graft
```

```bash
make install   # creates .venv with graft and its test tools
```

```bash
make demo      # about 10 seconds; the three-part demo below
```

```bash
make view      # opens the merge viewer in your browser (http://127.0.0.1:8000); Ctrl+C stops it
```

```bash
make test      # 67 tests, about 40 seconds
```

No uv? Instead of `make install`, run this with Python 3.10 or newer (the `pip` upgrade is needed for an editable
install):

```bash
python3 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e '.[dev]'
```

`make demo` builds a real git repository in a temporary folder and runs three stories:

1. **Two agents, no real disagreement.** `git merge` fails on the memory. `graft resolve` merges it, rebuilds the
   correction chains in time order, and every rule holds.
2. **A real disagreement.** One agent learned Kim's name is "Kim Park", the other "Kim Park-Lee". Graft stops with a
   conflict. A scripted agent reads the evidence over a real MCP connection and picks the newer one:

   ```text
   graft_explain(90a040ed10): property ['Entity', 'kim'] .name  {'base': 'Kim', 'ours': 'Kim Park', 'theirs': 'Kim Park-Lee'}
     ours   evidence: episode c-e1 at 2026-03-14 09:00:00+00:00: Kim's full name is Kim Park.
     theirs evidence: episode d-e1 at 2026-03-16 11:00:00+00:00: Kim's full name is Kim Park-Lee.
   agent: the theirs branch has the more recent evidence -> graft_resolve(90a040ed10, 'theirs')
   ```

3. **The same question under two names.** One agent stores "who reviews releases" as `relate/release-reviewer`,
   the other as `release/approver`. Each branch is fine alone; merged, the memory would give two answers. Relate's
   vector search finds the pair, and `--choose <id>=same` links them into one chain.

## Use case

**Who it's for:** teams that run several AI agents (or several branches, or CI jobs) that share one Relate memory
kept in git.

**The problem:** git can't merge two versions of a graph store, so today one agent's work is thrown away or
replayed by hand.

**Which relationships matter:**

- **`SUPERSEDES`** links a corrected fact to the fact it replaced. Graft rebuilds these chains in time order, so each
  question keeps one current answer.
- **`FROM`** links a fact to the episode (the agent session) it came from. That is the evidence Graft shows when two
  branches disagree.
- **`ABOUT` and `MENTIONS`** link facts and episodes to entities (people, projects). If one branch deletes a person
  and the other adds a fact about them, these edges show what must be dropped and reported.
- **Every relationship's endpoints.** An edge that points at a node the other branch deleted is caught, not left
  dangling.

## How it uses Relate

- **Mode:** a **directory store**, committed to git (`memory/`, JSON codec). Single-file `.rl` stores work too.
  The viewer uses **in-memory** stores in the browser.
- **Why this mode:** a directory store is what Relate recommends for memory in git: its files are what git
  stores, diffs and merges. Graft runs at exactly that point. The viewer only reads and throws its data away, so in
  memory is the right fit there.
- **What the graph models:** Relate's
  [agent-memory model](https://relatedb.ai/docs/guides/agents/model-agent-memory/):
  `(:Episode)` is one thing an agent saw or did, `(:Fact)` is something it learned, `(:Entity)` is a person or
  project. `(:Fact)-[:FROM]->(:Episode)`, `(:Fact)-[:ABOUT]->(:Entity)`, `(:Episode)-[:MENTIONS]->(:Entity)`, and
  `(:Fact)-[:SUPERSEDES]->(:Fact)`. Graft also merges any other schema (for example a codebase graph), with
  general rules instead of memory-specific ones.

Relate features Graft depends on:

| Relate feature | What Graft uses it for |
|---|---|
| `SHOW CONSTRAINTS` | Uniqueness keys tell Graft which node is which across branches |
| `elementId()` | Tells "edited" apart from "deleted and re-created" |
| Cypher, with quantified path patterns | Reads each version, and checks the memory's rules on the result |
| Vector index and `SEARCH` | Finds two facts that answer the same question |
| `SHOW INDEXES` and `createStatement` | Rebuilds the schema of all three versions, so an index one branch added is kept |
| JSON, markdown and Parquet codecs, `.rl` files | Writes the result in the same format as the input |
| `@relate/relate-wasm` | Runs Relate in the browser for the viewer |
| The `relate` CLI | Queries the committed store ([Where the data lives](#where-the-data-lives)) |

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-pipeline-dark.png">
  <img src="assets/diagram-pipeline-light.png" alt="Graft exports base, ours and theirs from git; matches nodes by key, diffs three ways, rebuilds SUPERSEDES chains and checks invariants. If all hold it writes and stages the store; otherwise it reports conflicts, takes a decision and re-runs.">
</picture>

A **three-way merge** compares two changed versions with the version they both started from. If only one side
changed something, take that change. If both changed it the same way, take it once. If both changed it differently,
that's a conflict. Git does this line by line; Graft does it node by node and property by property.

| Step | What happens |
|---|---|
| **1. Match** | Each branch gives nodes its own internal IDs, so IDs can't be compared. Graft matches nodes by their uniqueness keys instead (for example `Fact.id`). A node with no key is matched by its content. |
| **2. Compare** | For every node, relationship and property: changed on one side, take it. Changed two ways, conflict. Deleted on one side and edited on the other, the delete wins and is reported. |
| **3. Repair edges** | An edge to a deleted node is dropped and reported. |
| **4. Apply the memory model** | For each question (slot) the merge touched, rebuild the `SUPERSEDES` chain in the order the facts were recorded. Then look for the same question stored under two names. |
| **5. Check the rules** | Run Cypher checks on the result: one current fact per slot, a fact replaced at most once, every fact has a source, no loops. |
| **6. Write or stop** | If everything holds, write a fresh store through Relate and stage it in git. If not, list the conflicts with IDs. A decision (`--choose ID=CHOICE`) re-runs the merge with that choice. |

Why step 5 matters: two agents that each write the *first* fact into an empty slot merge "cleanly" as structure,
yet the memory now has two current answers. In the [benchmark](#results), 27 of 150 scenarios are like this, and
Graft flags all 27.

## Use Graft

### In git

Install it in your own project:

```bash
pip install "relate-graft[mcp] @ git+https://github.com/rahulkaushal04/relate-graft"
```

Then, for a store in `memory/`:

```bash
graft install memory            # once: tells git the store's files are binary, so git never edits them
git merge other-branch          # git reports a conflict in memory/ (a rebase or cherry-pick works too)
graft resolve memory            # merges and stages the store, or lists the conflicts
graft explain <conflict-id>     # each side's value, and the evidence each branch added
graft resolve memory --choose <conflict-id>=theirs
git commit                      # or git rebase --continue, as graft tells you
```

<details>
<summary><b>All commands</b></summary>

| Command | What it does |
|---|---|
| `graft install STORE` | Adds `STORE/** binary` (or `STORE.rl binary`) to `.gitattributes` |
| `graft resolve STORE [--choose ID=CHOICE]…` | During a `git merge`, `rebase` or `cherry-pick`: merges the store, stages it, and names the command that finishes. Exits 1 with the open conflicts if it can't |
| `graft status` | JSON: the operation in progress, and each store's open conflicts |
| `graft explain ID` | One conflict: each side's value, and what each branch added around it |
| `graft merge BASE OURS THEIRS -o OUT` | Merges three store folders, no git needed |
| `graft check STORE` | Runs the model's rules on a store |
| `graft view [BASE OURS THEIRS] -o DIR` | Writes the merge viewer for the open merge, or for three stores |
| `graft setup-claude` | Sets up the Claude Code hook, the MCP server and a skill in this repository |
| `graft mcp` | Runs the MCP server on stdio |

</details>

### With an AI agent: Claude Code and MCP

```bash
graft setup-claude   # adds the hook to .claude/settings.json, the server to .mcp.json, and .claude/skills/graft
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/diagram-agents-dark.png">
  <img src="assets/diagram-agents-light.png" alt="Architecture: Claude Code runs git merge and git commit in the repository. The graft hook (after each Bash call) and the graft MCP server (explain, resolve) both drive one merge core, which writes the merged memory/ store and keeps merge state in .git/graft/, which is never committed.">
</picture>

- **The hook** runs after every shell command the agent runs. It does nothing unless a merge is in progress with a
  Relate store in it. Then it merges what it can and tells the agent "merged and staged", or lists the conflicts.
- **The MCP server** gives the agent three tools: `graft_status` (open merges and conflicts), `graft_explain`
  (each side's value and its evidence), and `graft_resolve` (record a choice and merge again).
- **Merge state** lives in `.git/graft/<store>/` and is never committed.

The agent needs nothing in its prompt: the skill and the hook's message tell it what to do. This was tested in live
Claude Code sessions, and `make demo` part 2 runs it with a scripted agent over a real MCP connection.

### From any language

Relate has clients for Rust, Python, Node, Go, Java, C, Swift and the browser, all around one Rust engine, so a store
written from one opens in the others. Graft works on the stores, so your agent can be written in any of them:

- Use the **`graft` command** in your git workflow, CI job or script. `graft status` prints JSON.
- Connect any **MCP client** to `graft mcp`.
- Install Graft with `pipx install` or `uv tool install` so `graft` is on your PATH; your own code needs no Python.

### As a Python library

The CLI, hook, MCP server and viewer are all built on a small API:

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

`base`, `ours` and `theirs` are paths to Relate stores (folders or `.rl` files). `out` must be a new path. `describe(note)`
turns `result.notes` into sentences. For your own schema, write a `Model(name, resolver, invariants)`.
[tests/test_api.py](tests/test_api.py) runs this example as written.

## The merge viewer

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/viewer-conflict-dark.png">
  <img src="assets/viewer-conflict-light.png" alt="Scenario 2 in the merge viewer. Without Graft: git's real conflict output, and keeping one side loses agent-d's fact. With Graft: Graft asks what Kim's name is, the answer Kim Park-Lee is chosen, the graft resolve command that records it is shown, and all four memory rules hold.">
</picture>

`graft view -o DIR` writes a web page that tells each merge as a short story, and **runs Relate itself, compiled
to WebAssembly**, to do it. Each version of the merge is loaded into its own in-memory Relate store in the browser,
and everything on the page is read back from those stores with Cypher.

For each scenario, top to bottom:

1. **What each agent learned** on its own branch.
2. **Without Graft:** git's real conflict output, and what is lost if you keep one branch's copy.
   **With Graft:** what Graft did, the question it asks if it needs a decision (pick an answer to see the result
   and the `graft resolve --choose` command), and the memory's rules checked with Cypher.
3. **The memory after the merge:** one row per question, the current answer first, then the answers it replaced.
4. **Look closer:** the whole graph of any version, and a Cypher console.

[docs/](docs/) holds the viewer for the demo's three scenarios. `make view` serves it and opens it in your browser;
`make docs` rebuilds it. The page loads Relate, d3 and its fonts from public CDNs, so it needs a network connection.

## Results

Every number comes from `make bench` (about 15 minutes; full output in [bench/RESULTS.md](bench/RESULTS.md)). Each
scenario is a real Relate store with two branches of random edits, scored against a correct answer worked out
without the merge.

**Agent memory**, 150 scenarios. The correct answer is to replay every session of both branches in time order.

| Method | Correct | Stopped safely to ask | Silently wrong | Broken store |
|---|---:|---:|---:|---:|
| `git merge` | 10 | 140 | 0 | 0 |
| A generic JSON three-way merge | 10 | 140 | 0 | 0 |
| Graft, structure and rules only | 77 | 73 | **0** | 0 |
| **Graft with the memory model** | **149** | 1 | **0** | **0** |

**Any graph** (people, projects, `WORKS_ON`; two random seeds, 7 and 11). The correct answer is to apply branch A
then B, and B then A; when both orders agree, that graph is the right merge.

| Method | Clean merges done right | Real conflicts merged silently | Wrong or broken |
|---|---:|---:|---:|
| `git merge` | 1/191 · 0/219 | 0 | 0 |
| A generic JSON three-way merge | 138/191 · 155/219 | **11/45 · 6/39** | 0 |
| Relate's "keep one, replay the other" advice | 191/191 · 219/219 | **45/45 · 39/39** (last writer wins) | 0 |
| **Graft** | **191/191 · 218/219** | **0/45 · 0/39** | **0** |

The one miss is a false alarm: Graft stopped on a change it could have merged. It never merged a real conflict
silently.

### Real-world scenarios

[tests/test_scenarios.py](tests/test_scenarios.py) merges stores modelled on recipes from Relate's cookbook. Each
expected result was written before the test first ran.

| Scenario | What happens | What must hold |
|---|---|---|
| 1 | Two agents write different slots of one memory | Every fact from both, no conflict, rules hold |
| 2 | A codebase graph (`Crate`, `Doc`, `Chunk`, `ADR`): two edits to one node, a delete racing an edit, one ADR added on both branches | Both edits kept; the delete wins and is reported; the ADR exists once |
| 3 | One property of one ADR edited two ways | A conflict, with an ID |
| 4 | Two agents continue one agent trajectory (`STEP {ts}` with relationship constraints), as a folder and as one `.rl` file | Both continuations, in `ts` order; constraints kept |
| 5 | A purchase history: several `BOUGHT` relationships between the same two nodes, added on both branches | No purchase lost or doubled |
| 6 | A refund (one `BOUGHT` deleted) on one branch, a new purchase on the other | Refund applied, purchase kept |
| 7 | A GDPR delete of a person racing a new fact about them | The person stays deleted; the fact kept; its dropped edges reported |
| 8 | Three agents, 300 facts, overlapping corrections in 60 slots, an index added on one branch, two real `git merge`s in a row | Equal to one agent replaying everything in time order; the index survives |
| 9 | A branch deletes and re-creates 2 of 8 nodes while the other edits one of them | A conflict, never a silent merge |
| 10 | Nodes with no key: an entity created without its key, two identical tags | All of them kept |
| 11 | Two agents answer "who reviews releases" under two slot names | Found by vector search; "same" leaves one current answer, "different" leaves two |

## Where the data lives

[examples/team-memory/](examples/team-memory/) is a persistent Relate store (a folder, JSON codec): two agents'
sessions, merged by Graft. Query it with the [Relate CLI](https://relatedb.ai/docs/get-started/install/):

```bash
relate --database examples/team-memory --read-only \
  "MATCH (f:Fact) WHERE f.closedAt IS NULL RETURN f.slot AS slot, f.text AS current ORDER BY slot"
```

Or check its rules with `graft check examples/team-memory`.

Commit a Relate store **whole**. The `.cypherlite.lock` and `.cypherlite.writer` files are part of it, and a clone
without them won't open.

## Words used here

| Word | Meaning |
|---|---|
| **Store** | One Relate database: a folder, or a single `.rl` file |
| **Base, ours, theirs** | The version both branches started from, your branch's version, and the other branch's version |
| **Three-way merge** | Combining ours and theirs by comparing each with the base |
| **Episode** | One thing an agent saw or did in a session |
| **Fact** | Something an agent learned, linked to the episode it came from |
| **Slot** | The question a fact answers, such as `relate/release-reviewer` ("who reviews releases") |
| **`SUPERSEDES`** | A correction never deletes the old fact: it closes it and links the new fact to it, so each slot keeps a chain with one current fact |
| **Invariant** | A rule the memory must always follow, checked with Cypher |
| **Conflict** | A change Graft won't decide alone; it has an ID and a set of choices |

## Design choices and limits

- **Graft never guesses which node is which.** A label whose nodes change needs a uniqueness constraint. Without
  one, an edited node can't be told apart from one deleted and another added, so Graft reports the change instead
  of merging it.
- **Time ordering needs a model.** Only Relate's agent-memory model says what a fact and a slot are. Other schemas get
  the general merge and any rules you add as a `Model`.
- **"Same question" is a similarity score, so Graft only asks.** Two facts are candidates when Relate's score is 0.95
  or more (`SAME_QUESTION` in [models/memory.py](src/graft/models/memory.py)). The right value depends on your
  embedding model. Graft never joins two facts on the score alone, and skips the check, with a note, when the store
  has no vector index on `Fact.embedding`.
- **Some conflicts are invisible to every snapshot merge, git's included.** A merge only sees what each branch
  ended up with. If a branch wrote a value the base already had, nothing shows it. The benchmark counts these cases
  separately.
- **Not handled:** octopus merges (three or more branches at once; git stops them at the first conflict anyway).
  Not tested: corrupted store files, two Graft processes on one repository at once, and stores much larger than a
  few thousand nodes.

## Project layout

```text
src/graft/
  __init__.py      the public API: merge, write, check, detect, describe, MODELS, Model, Conflict, MergeResult
  merge.py         the three-way graph merge: matching, comparing, edges, conflict IDs, decisions
  store.py         reading and writing stores through Relate (codecs, schema, .rl)
  invariants.py    a model's rules, run as Cypher
  models/          the generic model, and Relate's agent-memory model (memory.py)
  git/             merges inside git: state in .git/graft/, resolve, status, install
  agents/          the Claude Code hook, the MCP server, graft setup-claude
  viewer/          the merge viewer: export (__init__.py) and the page (static/)
  testing.py       helpers that build example stores for the tests, benchmark and demo
  cli.py           the graft command
tests/             67 tests; test_scenarios.py holds the real-world merges
bench/run.py       the benchmark behind Results
examples/demo.py   the three-part demo; examples/team-memory/ is its first merged store
docs/              the viewer for the demo's merges
```

## Built with

- [Relate](https://relatedb.ai) 1.0.1: the Python client (`relate-db`), Cypher, vector indexes and `SEARCH`,
  `SHOW CONSTRAINTS` and `SHOW INDEXES`, element IDs, the JSON, markdown and Parquet codecs, `.rl` stores,
  `@relate/relate-wasm`, and the `relate` CLI.
- git, the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and [d3](https://d3js.org).

## License

[Apache-2.0](LICENSE)
