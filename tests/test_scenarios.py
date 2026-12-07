"""Real-world merges. Each scenario is modelled on a recipe from Relate's own cookbook or docs, and states the
expected merge before it runs.

  Scenario 1  two agents write different slots of one agent memory
  Scenario 2  a codebase context graph: two edits to one node, a delete racing an edit, the same ADR on both branches
  Scenario 3  the same property edited two ways on a codebase context graph
  Scenario 4  two agents continue one agent trajectory (relationship constraints on STEP)
  Scenario 5  a purchase history: several BOUGHT relationships between the same two nodes
  Scenario 6  a refund on one branch while the other adds a purchase
  Scenario 7  a GDPR delete of a person racing a new fact about them
  Scenario 8  three agents, 300 facts, overlapping corrections across 60 slots, an index added on one branch and two
              successive real `git merge`s; the result must equal one agent replaying every episode in time order
  Scenario 9  a doc-generation tool regenerates a few ADRs while someone hand-edits one of them
  Scenario 10 nodes with no key value of their own: an unidentified person, a fact tagged twice
  Scenario 11 two agents answer the same question under different slot names, found by Relate's vector search
"""
import time

import pytest

from graft.invariants import check
from graft.merge import merge
from graft.models import MODELS, detect
from graft.store import canonical, open_store, write
from graft.testing import MEMORY_SCHEMA, copy_store, embed, entity, fact, memory_base, run
from test_git import graft, sh


def versions(tmp_path, base, ours, theirs, ext=""):
    """Three versions of one store: a base, and two branches that each ran their own statements on a copy of it.
    `ext=".rl"` makes them single-file stores."""
    paths = [str(tmp_path / (v + ext)) for v in ("base", "ours", "theirs")]
    run(paths[0], base)
    for path, stmts in zip(paths[1:], (ours, theirs)):
        copy_store(paths[0], path)
        run(path, stmts)
    return paths


def merged(tmp_path, base, ours, theirs, model=None):
    model = MODELS[model] if model else detect(base, ours, theirs)
    result = merge(base, ours, theirs, resolver=model.resolver)
    out = str(tmp_path / ("merged" + (".rl" if base.endswith(".rl") else "")))
    if not result.conflicts:
        write(out, [base, ours, theirs], result.nodes, result.rels)
    return result, out, (check(out, model.invariants) if not result.conflicts else None)


def q(store, cypher, **params):
    c = open_store(store)
    try:
        return [dict(r) for r in c.execute(cypher, params).fetchall()]
    finally:
        c.close()


def current(store):
    return {r["slot"]: r["text"] for r in q(store, "MATCH (f:Fact) WHERE f.closedAt IS NULL RETURN f.slot AS slot, f.text AS text")}


def test_scenario_1_agents_write_different_slots(tmp_path):
    base, ours, theirs = versions(
        tmp_path, memory_base(),
        [fact("a-f1", "a-e1", "A", "2026-03-10T09:00:00Z", "docs/owner", ["ada", "docs"], "Ada owns the docs.")],
        [entity("kim"),
         fact("b-f1", "b-e1", "B", "2026-03-11T09:00:00Z", "relate/triage", ["kim", "relate"], "Kim triages issues.")])
    result, out, violated = merged(tmp_path, base, ours, theirs)
    assert result.conflicts == [] and violated == {}
    assert current(out) == {"relate/release-reviewer": "Grace reviews each relate release.",
                            "relate/triage": "Kim triages issues.", "docs/owner": "Ada owns the docs."}
    assert q(out, "MATCH (n) RETURN count(n) AS n")[0]["n"] == 10 + 2 + 3     # base + A's episode, fact + B's three


CODEBASE_SCHEMA = [(s, {}) for s in (                                     # Relate cookbook: codebase-context-graph
    "CREATE CONSTRAINT crate_name IF NOT EXISTS FOR (c:Crate) REQUIRE c.name IS UNIQUE",
    "CREATE CONSTRAINT doc_path IF NOT EXISTS FOR (d:Doc) REQUIRE d.path IS UNIQUE",
    "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT adr_number IF NOT EXISTS FOR (a:ADR) REQUIRE a.number IS UNIQUE")]
CODEBASE = CODEBASE_SCHEMA + [("""
    CREATE (core:Crate {name: 'relate-core'}), (cli:Crate {name: 'relate-cli'}),
           (d:Doc {path: 'docs/storage.md', title: 'Storage', updated: '2026-03-01'}),
           (d)-[:HAS_CHUNK]->(:Chunk {id: 'c1', text: 'Snapshots and the WAL.'}),
           (d)-[:HAS_CHUNK]->(:Chunk {id: 'c2', text: 'Codecs: json, markdown, parquet.'}),
           (d)-[:HAS_CHUNK]->(:Chunk {id: 'c3', text: 'The legacy .cl extension.'}),
           (d)-[:ABOUT]->(core), (:ADR {number: 1, title: 'Embedded first'})-[:DECIDES]->(core)""", {})]
ADR_3 = ("MATCH (cli:Crate {name: 'relate-cli'}) MERGE (a:ADR {number: 3}) ON CREATE SET a.title = 'One binary' "
         "MERGE (a)-[:DECIDES]->(cli)", {})


def test_scenario_2_codebase_graph_concurrent_edits(tmp_path):
    base, ours, theirs = versions(tmp_path, CODEBASE, [
        ("MATCH (d:Doc {path: 'docs/storage.md'}) SET d.title = 'Storage and durability'", {}),
        ("MATCH (c:Chunk {id: 'c3'}) DETACH DELETE c", {}),
        ("MATCH (core:Crate {name: 'relate-core'}) CREATE (:ADR {number: 2, title: 'WAL before snapshot'})-[:DECIDES]->(core)", {}),
        ADR_3,                                                             # both agents ingested ADR 3
    ], [
        ("MATCH (d:Doc {path: 'docs/storage.md'}) SET d.updated = '2026-03-12'", {}),
        ("MATCH (c:Chunk {id: 'c3'}) SET c.text = 'The legacy .cl extension still opens.'", {}),
        ("MATCH (d:Doc {path: 'docs/storage.md'}) CREATE (d)-[:HAS_CHUNK]->(:Chunk {id: 'c4', text: 'Single-file .rl stores.'})", {}),
        ADR_3,
    ])
    result, out, violated = merged(tmp_path, base, ours, theirs, "generic")
    assert result.conflicts == []
    doc = q(out, "MATCH (d:Doc) RETURN d.title AS title, d.updated AS updated")[0]
    assert doc == {"title": "Storage and durability", "updated": "2026-03-12"}         # both edits to one node kept
    chunks = q(out, "MATCH (:Doc)-[:HAS_CHUNK]->(c) RETURN c.id AS id ORDER BY id")
    assert [c["id"] for c in chunks] == ["c1", "c2", "c4"]                             # delete beats the edit to c3
    assert ("delete wins over modify", ("Chunk", "c3")) in result.notes
    assert q(out, "MATCH (a:ADR) RETURN a.number AS n ORDER BY n") == [{"n": 1}, {"n": 2}, {"n": 3}]
    assert q(out, "MATCH (:ADR {number: 3})-[r:DECIDES]->() RETURN count(r) AS n")[0]["n"] == 1


def test_scenario_3_same_property_two_values_is_a_conflict(tmp_path):
    base, ours, theirs = versions(tmp_path, CODEBASE,
                                  [("MATCH (d:Doc) SET d.title = 'Storage'", {}),
                                   ("MATCH (a:ADR {number: 1}) SET a.title = 'Embedded, always'", {})],
                                  [("MATCH (a:ADR {number: 1}) SET a.title = 'Embedded by default'", {})])
    result, _, _ = merged(tmp_path, base, ours, theirs, "generic")
    assert [(c.kind, c.key, c.detail) for c in result.conflicts] == [("property", ("ADR", "1"), "title")]


TRAJECTORY = [(s, {}) for s in (                                          # Relate cookbook: agent-trajectory-timeline
    "CREATE CONSTRAINT session_id IF NOT EXISTS FOR (s:Session) REQUIRE s.id IS UNIQUE",
    "CREATE CONSTRAINT tool_name IF NOT EXISTS FOR (t:Tool) REQUIRE t.name IS UNIQUE",
    "CREATE CONSTRAINT step_ts IF NOT EXISTS FOR ()-[r:STEP]-() REQUIRE r.ts IS :: INTEGER",
    "CREATE CONSTRAINT step_ts_nn IF NOT EXISTS FOR ()-[r:STEP]-() REQUIRE r.ts IS NOT NULL")]
STEP = ("""MERGE (s:Session {id: $sid}) MERGE (t:Tool {name: $tool})
           CREATE (s)-[:STEP {ts: $ts, seq: $seq}]->(:Step {id: $sid + ':' + toString($seq), text: $text})-[:CALLED]->(t)""")


def step(sid, seq, ts, tool, text):
    return (STEP, {"sid": sid, "seq": seq, "ts": ts, "tool": tool, "text": text})


@pytest.mark.parametrize("ext", ["", ".rl"])                           # a directory store, then a single .rl file
def test_scenario_4_two_agents_continue_one_trajectory(tmp_path, ext):
    base, ours, theirs = versions(
        tmp_path, TRAJECTORY + [step("s1", i, 1000 + i, "bash", f"step {i}") for i in range(3)],
        [step("s1", 3, 2003, "bash", "A: run the tests"), step("s1", 4, 2004, "edit", "A: fix the parser")],
        [step("s1", 3, 3003, "grep", "B: search for callers"), step("s2", 0, 3100, "bash", "B: new session")], ext)
    result, out, _ = merged(tmp_path, base, ours, theirs, "generic")
    assert result.conflicts == []
    steps = q(out, "MATCH (:Session {id: 's1'})-[r:STEP]->(st) RETURN r.ts AS ts, st.text AS text ORDER BY ts")
    assert [s["ts"] for s in steps] == [1000, 1001, 1002, 2003, 2004, 3003]           # both continuations, in ts order
    assert q(out, "MATCH (t:Tool) RETURN t.name AS n ORDER BY n") == [{"n": "bash"}, {"n": "edit"}, {"n": "grep"}]
    names = {r["name"] for r in q(out, "SHOW CONSTRAINTS YIELD name RETURN name")}
    assert {"step_ts", "step_ts_nn"} <= names                                          # relationship constraints kept


PURCHASES = [(s, {}) for s in (
    "CREATE CONSTRAINT customer_id IF NOT EXISTS FOR (c:Customer) REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT product_sku IF NOT EXISTS FOR (p:Product) REQUIRE p.sku IS UNIQUE")] + [
    ("CREATE (c:Customer {id: 'c1'}), (p:Product {sku: 'tea'}), (c)-[:BOUGHT {at: '2026-03-01', qty: 1}]->(p)", {})]
BUY = "MATCH (c:Customer {id: 'c1'}), (p:Product {sku: 'tea'}) CREATE (c)-[:BOUGHT {at: $at, qty: $qty}]->(p)"


def test_scenario_5_parallel_relationships_are_not_collapsed(tmp_path):
    base, ours, theirs = versions(tmp_path, PURCHASES,
                                  [(BUY, {"at": "2026-03-05", "qty": 2}), (BUY, {"at": "2026-03-06", "qty": 1})],
                                  [(BUY, {"at": "2026-03-07", "qty": 3})])
    result, out, _ = merged(tmp_path, base, ours, theirs, "generic")
    assert result.conflicts == []
    bought = q(out, "MATCH (:Customer)-[r:BOUGHT]->(:Product) RETURN r.at AS at, r.qty AS qty ORDER BY at")
    assert bought == [{"at": "2026-03-01", "qty": 1}, {"at": "2026-03-05", "qty": 2},
                      {"at": "2026-03-06", "qty": 1}, {"at": "2026-03-07", "qty": 3}]


def test_scenario_6_parallel_relationship_deleted_on_one_side(tmp_path):
    base, ours, theirs = versions(tmp_path, PURCHASES + [(BUY, {"at": "2026-03-02", "qty": 5})],
                                  [("MATCH ()-[r:BOUGHT {at: '2026-03-02'}]->() DELETE r", {})],   # a refund
                                  [(BUY, {"at": "2026-03-07", "qty": 3})])
    result, out, _ = merged(tmp_path, base, ours, theirs, "generic")
    assert result.conflicts == []
    assert [r["at"] for r in q(out, "MATCH ()-[r:BOUGHT]->() RETURN r.at AS at ORDER BY at")] == ["2026-03-01", "2026-03-07"]


def test_scenario_7_gdpr_delete_races_a_new_fact(tmp_path):
    """Branch A erases Grace (a deletion request); branch B learns something new about her. The erasure wins: the
    new fact survives, but its ABOUT edge to Grace is dropped and reported, never silently re-creating Grace."""
    base, ours, theirs = versions(
        tmp_path, memory_base(),
        [("MATCH (e:Entity {key: 'grace'}) DETACH DELETE e", {})],
        [fact("b-f1", "b-e1", "B", "2026-03-11T09:00:00Z", "grace/timezone", ["grace"], "Grace works from Lisbon.")])
    result, out, violated = merged(tmp_path, base, ours, theirs)
    assert result.conflicts == [] and violated == {}
    assert q(out, "MATCH (e:Entity {key: 'grace'}) RETURN count(e) AS n")[0]["n"] == 0
    dropped = {n[1] for n in result.notes if n[0] == "edge to deleted node dropped"}
    assert ("ABOUT", ("Fact", "b-f1"), ("Entity", "grace")) in dropped
    assert ("MENTIONS", ("Episode", "b-e1"), ("Entity", "grace")) in dropped


SLOTS = [f"svc{i:02d}/owner" for i in range(60)]
PEOPLE = [f"p{i:03d}" for i in range(120)]


def team_memory():
    stmts = [(s, {}) for s in MEMORY_SCHEMA] + [entity(p) for p in PEOPLE]
    for i, slot in enumerate(SLOTS):                    # five corrections per slot already in the base: 300 facts
        for v in range(5):
            stmts.append(fact(f"f{i}-{v}", f"e{i}-{v}", "s0", f"2026-01-{1 + v:02d}T{i // 6:02d}:{i % 6 * 10:02d}:00Z",
                              slot, [PEOPLE[(i + v) % 120]], f"{slot} v{v}"))
    return stmts


def session(agent, slots, day, offset):
    return [fact(f"{agent}-{slot}", f"{agent}-e-{slot}", agent, f"2026-03-{day:02d}T{(offset + i) % 24:02d}:00:00Z",
                 slot, [PEOPLE[(offset + i) % 120]], f"{slot} by {agent}") for i, slot in enumerate(slots)]


A = session("a", SLOTS[0:40], 10, 0)                    # agent A corrects 40 slots on the 10th
B = session("b", SLOTS[20:60], 12, 5)                   # agent B corrects 40 slots on the 12th; 20 overlap with A
C = session("c", SLOTS[10:30] + SLOTS[50:60], 11, 9)    # agent C, between them in time, overlaps both


def test_scenario_8_three_agents_two_merges_equal_the_replay(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    sh("git init -q -b main && git config user.email t@t && git config user.name t", repo)
    mem = str(repo / "memory")
    run(mem, team_memory())
    assert graft("install", "memory", cwd=repo).returncode == 0
    sh("git add -A && git commit -qm base", repo)
    for branch, stmts in (("agent-a", A + [("CREATE INDEX episode_session IF NOT EXISTS FOR (e:Episode) ON (e.session)", {})]),
                          ("agent-b", B), ("agent-c", C)):
        sh(f"git checkout -q main && git checkout -q -b {branch}", repo)
        run(mem, stmts)
        sh(f"git add -A && git commit -qm {branch}", repo)
    sh("git checkout -q main && git merge -q --ff-only agent-a", repo)
    started = time.monotonic()
    for branch in ("agent-b", "agent-c"):                # each merge: base is the original commit, ours has grown
        assert sh(f"git merge --no-edit {branch}", repo, check=False).returncode != 0
        r = graft("resolve", "memory", cwd=repo)
        assert r.returncode == 0, r.stdout + r.stderr
        sh(f"git commit -qm 'merge {branch}' --no-edit", repo)
    elapsed = time.monotonic() - started

    oracle = str(tmp_path / "oracle")                   # one agent that saw every episode, in time order
    sh(f"git -C {repo} worktree add -q {tmp_path}/wt HEAD~3", repo)
    copy_store(str(tmp_path / "wt" / "memory"), oracle)
    run(oracle, sorted(A + B + C, key=lambda s: s[1]["e"]["at"]) +
        [("CREATE INDEX episode_session IF NOT EXISTS FOR (e:Episode) ON (e.session)", {})])

    assert canonical(mem) == canonical(oracle)
    assert check(mem, MODELS["memory"].invariants) == {}
    assert len(current(mem)) == 60
    indexes = {r["name"] for r in q(mem, "SHOW INDEXES YIELD name RETURN name")}
    assert "episode_session" in indexes                 # agent A's schema change survives both merges
    assert elapsed < 60, f"two merges of a {len(team_memory())}-statement memory took {elapsed:.0f}s"


ADRS = [("CREATE CONSTRAINT adr9_number IF NOT EXISTS FOR (a:ADR) REQUIRE a.number IS UNIQUE", {})] + [
    ("CREATE (:ADR {number: $n, title: $t, status: 'accepted'})", {"n": n, "t": f"Decision {n}"}) for n in range(1, 9)]
REGENERATE = [(f"MATCH (a:ADR {{number: {n}}}) DELETE a CREATE (:ADR {{number: {n}, title: $t, status: 'accepted'}})",
              {"t": f"Decision {n}, regenerated from the design log"}) for n in (1, 2)]


def test_scenario_9_replacing_a_few_nodes_is_still_a_conflict(tmp_path):
    """A doc-generation tool regenerates 2 of 8 ADRs from the design log (it deletes and re-creates those nodes
    instead of editing them), while someone hand-edits one of the same two ADRs on the other branch. Most ADRs are
    untouched, so this is not a rewritten store: the regenerated ADR must stay a replace/modify conflict, never a
    silent merge that could keep the wrong title."""
    base, ours, theirs = versions(tmp_path, ADRS, REGENERATE,
                                  [("MATCH (a:ADR {number: 1}) SET a.title = 'Decision 1, revised after review'", {})])
    result, _, _ = merged(tmp_path, base, ours, theirs, "generic")
    assert [(c.kind, c.key) for c in result.conflicts] == [("replace/modify", ("ADR", "1"))]


def test_scenario_10_nodes_without_their_own_key_are_all_kept(tmp_path):
    """Before an agent learns someone's key, it records them as a placeholder Entity with only a name ("the new
    hire", "the on-call engineer"); and a Fact can carry the same Tag twice if two sessions each tag it "urgent".
    Both kinds of unkeyed node must survive a merge that touches neither of them."""
    base_stmts = [("CREATE CONSTRAINT k IF NOT EXISTS FOR (e:Entity) REQUIRE e.key IS UNIQUE", {}),
                  ("CREATE (:Entity {key: 'ada'}), (:Entity {name: 'the new hire'}), "
                   "(:Entity {name: 'the on-call engineer'})", {}),
                  ("CREATE (:Tag {name: 'urgent'}), (:Tag {name: 'urgent'})", {})]
    base, ours, theirs = versions(tmp_path, base_stmts, [("MATCH (e:Entity {key: 'ada'}) SET e.name = 'Ada'", {})], [])
    result, out, _ = merged(tmp_path, base, ours, theirs, "generic")
    assert result.conflicts == []
    assert q(out, "MATCH (e:Entity) RETURN count(e) AS n")[0]["n"] == 3
    assert q(out, "MATCH (t:Tag) RETURN count(t) AS n")[0]["n"] == 2


def recall(store, question):
    """Relate's agent-memory recall: the current facts nearest to a question, by vector search."""
    return q(store, "MATCH (f:Fact) SEARCH f IN (VECTOR INDEX fact_embedding FOR $v WHERE f.closedAt IS NULL LIMIT 3) "
                    "SCORE AS score WITH f, score WHERE score >= 0.95 RETURN f.text AS text ORDER BY score DESC",
             v=embed(question, ""))


@pytest.mark.parametrize("choice, answers", [("same", ["Lin approves relate releases."]),
                                             ("different", ["Ada reviews each relate release.", "Lin approves relate releases."])])
def test_scenario_11_same_question_under_two_slot_names(tmp_path, choice, answers):
    """Agent A corrects relate/release-reviewer; agent B, on its own branch, records the same answer's question under
    a slot name of its own. Each branch alone is valid; merged, recall would return two current answers. Graft asks."""
    base, ours, theirs = versions(
        tmp_path, memory_base(),
        [fact("a-f9", "a-e9", "A", "2026-03-10T09:00:00Z", "relate/release-reviewer", ["ada", "relate"],
              "Ada reviews each relate release.")],
        [fact("b-f9", "b-e9", "B", "2026-03-12T09:00:00Z", "release/approver", ["lin", "relate"],
              "Lin approves relate releases.", meaning="relate/release-reviewer")])
    model = MODELS["memory"]
    first = merge(base, ours, theirs, resolver=model.resolver)
    (c,) = first.conflicts
    assert (c.kind, c.choices) == ("same question", ("same", "different"))
    result = merge(base, ours, theirs, resolver=model.resolver, decisions={c.id: choice})
    assert result.conflicts == []
    out = str(tmp_path / "merged")
    write(out, [base, ours, theirs], result.nodes, result.rels)
    assert check(out, model.invariants) == {}
    assert sorted(r["text"] for r in recall(out, "relate/release-reviewer")) == answers
