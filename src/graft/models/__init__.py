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


def detect(path: str) -> Model:
    """Relate's agent-memory model if the store has Fact nodes with a slot; otherwise generic."""
    c = open_store(path)
    try:
        has_facts = c.execute("MATCH (f:Fact) WHERE f.slot IS NOT NULL RETURN count(f) > 0 AS yes").fetchall()[0]["yes"]
    finally:
        c.close()
    return MODELS["memory" if has_facts else "generic"]
