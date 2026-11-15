"""Run a model's invariants on a store. Each invariant is a Cypher query returning one row with a `bad` count."""
from __future__ import annotations

from .store import open_store


def check(path: str, invariants: dict[str, str]) -> dict[str, int]:
    """Return the violated invariants only: name -> number of violations."""
    if not invariants:
        return {}
    c = open_store(path)
    try:
        counts = {name: c.execute(query).fetchall()[0]["bad"] for name, query in invariants.items()}
    finally:
        c.close()
    return {name: n for name, n in counts.items() if n}
