"""One test per merge rule (see graft/merge.py)."""
import datetime as dt

from graft import merge
from graft.store import canonical, open_store, write
from graft.testing import copy_store, run

SCHEMA = [("CREATE CONSTRAINT person_name IF NOT EXISTS FOR (p:Person) REQUIRE p.name IS UNIQUE", {}),
          ("CREATE CONSTRAINT project_name IF NOT EXISTS FOR (p:Project) REQUIRE p.name IS UNIQUE", {})]
BASE = SCHEMA + [
    ("CREATE (:Person {name:'ada', role:'eng'}), (:Person {name:'grace', role:'eng'}), (:Project {name:'relate'})", {}),
    ("MATCH (a:Person {name:'ada'}), (p:Project {name:'relate'}) CREATE (a)-[:WORKS_ON {since: 2024}]->(p)", {}),
]


def kinds(result):
    return sorted(c.kind for c in result.conflicts)


def merged_equals_sequential(p, ours, theirs):
    """The merge equals applying both branches' statements in order (they don't interact)."""
    r = merge(p["base"], p["ours"], p["theirs"])
    assert not r.conflicts
    write(p["out"], p["base"], r.nodes, r.rels)
    copy_store(p["base"], p["ab"])
    run(p["ab"], ours + theirs)
    assert canonical(p["out"]) == canonical(p["ab"])


def test_disjoint_changes_merge(stores):
    ours = [("MATCH (p:Person {name:'ada'}) SET p.role = 'lead'", {})]
    theirs = [("CREATE (:Person {name:'noor', role:'pm'})", {}),
              ("MATCH (g:Person {name:'grace'}), (p:Project {name:'relate'}) CREATE (g)-[:WORKS_ON {since: 2026}]->(p)", {})]
    merged_equals_sequential(stores(BASE, ours, theirs), ours, theirs)


def test_both_sides_add_nodes_with_colliding_internal_ids(stores):
    ours = [("CREATE (:Person {name:'noor', role:'pm'})", {})]
    theirs = [("CREATE (:Person {name:'lin', role:'ops'})", {})]
    merged_equals_sequential(stores(BASE, ours, theirs), ours, theirs)


def test_same_property_changed_differently_is_a_conflict(stores):
    p = stores(BASE, [("MATCH (p:Person {name:'ada'}) SET p.role = 'lead'", {})],
               [("MATCH (p:Person {name:'ada'}) SET p.role = 'pm'", {})])
    assert kinds(merge(p["base"], p["ours"], p["theirs"])) == ["property"]


def test_label_changes_merge_against_the_base(stores):
    """A label one side removed stays removed when the other side edits the same node."""
    p = stores(BASE + [("MATCH (p:Person) SET p:Active", {})],
               [("MATCH (p:Person {name:'ada'}) REMOVE p:Active SET p:Lead", {})],
               [("MATCH (p:Person {name:'ada'}) SET p.role = 'pm'", {})])
    r = merge(p["base"], p["ours"], p["theirs"])
    assert not r.conflicts
    assert r.nodes[("Person", "ada")].labels == ("Lead", "Person")
    assert r.nodes[("Person", "ada")].props["role"] == "pm"


def test_identical_changes_merge_once(stores):
    same = [("MATCH (p:Person {name:'ada'}) SET p.role = 'lead'", {})]
    merged_equals_sequential(stores(BASE, same, same), same, [])


def test_add_add_with_different_content_is_a_conflict(stores):
    p = stores(BASE, [("CREATE (:Person {name:'noor', role:'pm'})", {})], [("CREATE (:Person {name:'noor', role:'ops'})", {})])
    assert kinds(merge(p["base"], p["ours"], p["theirs"])) == ["add/add"]


def test_delete_wins_over_modify(stores):
    p = stores(BASE, [("MATCH (p:Person {name:'grace'}) DETACH DELETE p", {})],
               [("MATCH (p:Person {name:'grace'}) SET p.role = 'lead'", {})])
    r = merge(p["base"], p["ours"], p["theirs"])
    assert not r.conflicts and ("delete wins over modify", ("Person", "grace")) in r.notes
    assert ("Person", "grace") not in r.nodes


def test_edge_to_deleted_node_is_dropped(stores):
    p = stores(BASE, [("MATCH (p:Person {name:'grace'}) DETACH DELETE p", {})],
               [("MATCH (g:Person {name:'grace'}), (p:Project {name:'relate'}) CREATE (g)-[:WORKS_ON {since: 2026}]->(p)", {})])
    r = merge(p["base"], p["ours"], p["theirs"])
    assert not r.conflicts and any(n[0] == "edge to deleted node dropped" for n in r.notes)


def test_replaced_node_is_not_mistaken_for_an_edit(stores):
    """Theirs deletes and re-creates ada; ours attaches a new edge to the old ada. Keys alone can't see this."""
    p = stores(BASE + [("CREATE (:Project {name:'docs'})", {})],
               [("MATCH (a:Person {name:'ada'}), (p:Project {name:'docs'}) CREATE (a)-[:WORKS_ON {since: 2026}]->(p)", {})],
               [("MATCH (a:Person {name:'ada'}) DETACH DELETE a", {}), ("CREATE (:Person {name:'ada', role:'pm'})", {})])
    assert "edge to replaced node" in kinds(merge(p["base"], p["ours"], p["theirs"]))


def test_change_to_unkeyed_node_is_a_conflict(stores):
    base = BASE + [("CREATE (:Note {text: 'kickoff'})", {})]
    p = stores(base, [("MATCH (n:Note) SET n.text = 'kickoff, moved'", {})], [])
    r = merge(p["base"], p["ours"], p["theirs"])
    assert [c.kind for c in r.conflicts] == ["unkeyed node changed"]


def test_unchanged_unkeyed_nodes_merge(stores):
    base = BASE + [("CREATE (:Note {text: 'kickoff'})", {})]
    ours = [("MATCH (p:Person {name:'ada'}) SET p.role = 'lead'", {})]
    merged_equals_sequential(stores(base, ours, []), ours, [])


def test_typed_values_round_trip(stores):
    base = SCHEMA + [("CREATE (:Person {name:'ada', since: datetime('2026-03-02T10:00:00Z'), "
                      "v: vector([0.5, 0.25], 2, FLOAT32)})", {})]
    p = stores(base, [("CREATE (:Person {name:'noor'})", {})], [])
    r = merge(p["base"], p["ours"], p["theirs"])
    write(p["out"], p["base"], r.nodes, r.rels)
    c = open_store(p["out"])
    row = c.execute("MATCH (p:Person {name:'ada'}) RETURN p.since AS s, p.v AS v").fetchall()[0]
    c.close()
    assert row["s"] == dt.datetime(2026, 3, 2, 10, 0, tzinfo=dt.timezone.utc)
    assert list(row["v"].values) == [0.5, 0.25]


def test_merge_output_order_is_the_same_in_every_process(stores):
    """Notes, conflicts and the order nodes are written in must not depend on Python's per-process hash seed."""
    import os
    import subprocess
    import sys
    from graft.testing import fact, memory_base
    p = stores(memory_base(), [("MATCH (e:Entity {key: 'grace'}) DETACH DELETE e", {})],
               [fact("b-f1", "b-e1", "B", "2026-03-11T09:00:00Z", "grace/timezone", ["grace"], "Grace is in Lisbon.")])
    code = ("import sys; from graft import merge, MODELS; r = merge(*sys.argv[1:4], resolver=MODELS['memory'].resolver); "
            "print(r.notes, r.conflicts, list(r.nodes), list(r.rels))")
    outs = {subprocess.run([sys.executable, "-c", code, p["base"], p["ours"], p["theirs"]], capture_output=True, text=True,
                           check=True, env={**os.environ, "PYTHONHASHSEED": seed}).stdout for seed in ("1", "3", "6")}
    assert len(outs) == 1
