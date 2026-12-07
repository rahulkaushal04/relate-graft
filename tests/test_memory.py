"""Relate's agent-memory model: concurrent corrections and first writes into an empty slot."""
from graft import merge
from graft.invariants import check
from graft.models import MODELS, detect
from graft.models.memory import INVARIANTS
from graft.store import canonical, open_store, write
from graft.testing import copy_store, fact, memory_base, run

ADA = fact("a-f1", "a-e1", "A", "2026-03-10T09:00:00Z", "relate/release-reviewer", ["ada", "relate"],
           "Ada reviews each relate release.")
LIN = fact("b-f1", "b-e1", "B", "2026-03-12T09:00:00Z", "relate/release-reviewer", ["lin", "relate"],
           "Lin reviews each relate release.")
DOCS_A = fact("a-f2", "a-e2", "A", "2026-03-11T09:00:00Z", "docs/owner", ["ada", "docs"], "Ada owns the docs.")
DOCS_B = fact("b-f2", "b-e2", "B", "2026-03-13T09:00:00Z", "docs/owner", ["noor", "docs"], "Noor owns the docs.")


def chronological_oracle(p, *assertions):
    """What one agent that saw every episode in time order would hold."""
    copy_store(p["base"], p["ab"])
    run(p["ab"], sorted(assertions, key=lambda a: a[1]["e"]["at"]))
    return canonical(p["ab"])


def current(path, slot):
    c = open_store(path)
    rows = c.execute("MATCH (f:Fact {slot: $s}) WHERE f.closedAt IS NULL RETURN f.text AS t", {"s": slot}).fetchall()
    c.close()
    return [r["t"] for r in rows]


def test_model_is_detected(stores):
    p = stores(memory_base(), [], [])
    assert detect(p["base"]).name == "memory"


def test_concurrent_corrections_are_ordered_in_time(stores):
    p = stores(memory_base(), [ADA], [LIN])
    r = merge(p["base"], p["ours"], p["theirs"], resolver=MODELS["memory"].resolver)
    assert not r.conflicts
    write(p["out"], p["base"], r.nodes, r.rels)
    assert check(p["out"], INVARIANTS) == {}
    assert current(p["out"], "relate/release-reviewer") == ["Lin reviews each relate release."]
    assert canonical(p["out"]) == chronological_oracle(p, ADA, LIN)


def test_first_writes_into_an_empty_slot_are_chained(stores):
    p = stores(memory_base(), [DOCS_A], [DOCS_B])
    r = merge(p["base"], p["ours"], p["theirs"], resolver=MODELS["memory"].resolver)
    write(p["out"], p["base"], r.nodes, r.rels)
    assert check(p["out"], INVARIANTS) == {}
    assert canonical(p["out"]) == chronological_oracle(p, DOCS_A, DOCS_B)


def test_structure_alone_breaks_the_memory_invariant_and_check_catches_it(stores):
    """Without the resolver, two first writes into an empty slot merge 'cleanly' but leave two current facts."""
    p = stores(memory_base(), [DOCS_A], [DOCS_B])
    r = merge(p["base"], p["ours"], p["theirs"])
    assert not r.conflicts
    write(p["out"], p["base"], r.nodes, r.rels)
    assert check(p["out"], INVARIANTS) == {"one current fact per slot": 1}


def test_memory_that_starts_empty_is_merged_as_memory(stores):
    """A new memory has no facts at the branch point; the branches' facts still pick the memory model."""
    from graft.cli import main
    from graft.testing import MEMORY_SCHEMA, entity
    empty = [(s, {}) for s in MEMORY_SCHEMA] + [entity(k) for k in ("ada", "noor")] + [entity("docs", "Project")]
    p = stores(empty, [DOCS_A], [DOCS_B])
    assert detect(p["base"], p["ours"], p["theirs"]).name == "memory"
    assert main(["merge", p["base"], p["ours"], p["theirs"], "-o", p["out"]]) == 0
    assert current(p["out"], "docs/owner") == ["Noor owns the docs."]


def test_a_fact_without_a_slot_is_left_out_of_slot_chains(stores):
    note = ("CREATE (:Fact {id: 'n1', text: 'a note'})-[:FROM]->(:Episode {id: 'n1-e'})", {})
    p = stores(memory_base(), [note, DOCS_A], [])
    r = merge(p["base"], p["ours"], p["theirs"], resolver=MODELS["memory"].resolver)
    assert not r.conflicts
    assert ("chronological slot chain", None, 1) not in r.notes
