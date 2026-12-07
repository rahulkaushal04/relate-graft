"""Model packs: an optional resolver plus invariants (Cypher queries that must return 0 on a merged store)."""
from __future__ import annotations

from typing import NamedTuple

from ..store import open_store
from . import memory


class Model(NamedTuple):
    name: str
    resolver: object
    invariants: dict


MODELS = {
    "generic": Model("generic", None, {}),
    "memory": Model("memory", memory.resolve, memory.INVARIANTS),
}


def _has_facts(path: str) -> bool:
    c = open_store(path)
    try:
        return c.execute("MATCH (f:Fact) WHERE f.slot IS NOT NULL RETURN count(f) > 0 AS yes").fetchall()[0]["yes"]
    finally:
        c.close()


def detect(*paths: str) -> Model:
    """Relate's agent-memory model if any of the stores has Fact nodes with a slot; otherwise generic. Pass base,
    ours and theirs: a memory that starts empty has its first facts only on the branches."""
    return MODELS["memory" if any(_has_facts(p) for p in paths) else "generic"]
