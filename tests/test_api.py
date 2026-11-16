"""The public API, used exactly as the README's "Use as a library" section shows it."""
import graft
from graft.testing import copy_store, fact, memory_base, run


def test_readme_library_example(tmp_path):
    base, ours, theirs, out = (str(tmp_path / n) for n in ("base", "ours", "theirs", "merged"))
    run(base, memory_base())
    copy_store(base, ours)
    copy_store(base, theirs)
    run(ours, [fact("a1", "ae1", "A", "2026-03-10T09:00:00Z", "docs/owner", ["ada", "docs"], "Ada owns the docs.")])
    run(theirs, [fact("b1", "be1", "B", "2026-03-11T09:00:00Z", "docs/owner", ["noor", "docs"], "Noor owns the docs.")])

    # --- the README example, verbatim
    from graft import check, detect, merge, write

    model = detect(base)                                  # Relate's agent-memory model, or generic
    result = merge(base, ours, theirs, resolver=model.resolver)
    if result.conflicts:
        for c in result.conflicts:
            print(c.id, c.kind, c.key, c.choices)         # settle them: merge(..., decisions={c.id: "theirs"})
    else:
        write(out, [base, ours, theirs], result.nodes, result.rels)
        assert check(out, model.invariants) == {}         # the model's rules, as Cypher
    # ---

    assert result.conflicts == [] and model.name == "memory"
    assert [graft.describe(n) for n in result.notes] == ["Rebuilt the correction chain of docs/owner (2 facts) in time order"]


def test_public_names():
    assert set(graft.__all__) == {"merge", "write", "check", "detect", "describe", "MODELS", "Model", "Conflict",
                                  "MergeResult", "__version__"}
    for name in graft.__all__:
        assert hasattr(graft, name)
