"""Helpers shared by the tests, the benchmark and the demo: build stores, and write agent memory the way Relate's
agent-memory guide does (https://relatedb.ai/docs/guides/agents/model-agent-memory/)."""
from __future__ import annotations

import hashlib
import math
import os
import random

from .store import copy, open_store

DIMS = 16

MEMORY_SCHEMA = [
    "CREATE CONSTRAINT entity_key IF NOT EXISTS FOR (e:Entity) REQUIRE e.key IS UNIQUE",
    "CREATE CONSTRAINT episode_id IF NOT EXISTS FOR (ep:Episode) REQUIRE ep.id IS UNIQUE",
    "CREATE CONSTRAINT fact_id IF NOT EXISTS FOR (f:Fact) REQUIRE f.id IS UNIQUE",
    "CREATE INDEX fact_slot IF NOT EXISTS FOR (f:Fact) ON (f.slot)",
    # The guide's recall index: facts by meaning, with closedAt filterable inside the search.
    f"CREATE VECTOR INDEX fact_embedding IF NOT EXISTS FOR (f:Fact) ON (f.embedding) WITH [f.closedAt] "
    f"OPTIONS {{indexConfig: {{`vector.dimensions`: {DIMS}, `vector.similarity_function`: 'cosine'}}}}",
]

# The guide's "remember" and "record a correction" statements, combined: write the episode and the fact, then close
# the slot's current fact (if any) and link it with SUPERSEDES.
ASSERT_FACT = """
WITH $e AS e, $f AS f
CREATE (ep:Episode {id: e.id, session: e.session, kind: e.kind, at: datetime(e.at), text: e.text})
CREATE (new:Fact {id: f.id, text: f.text, slot: f.slot, validFrom: datetime(f.validFrom), recordedAt: ep.at,
                  embedding: vector(f.embedding, f.dims, FLOAT32)})-[:FROM]->(ep)
WITH ep, new, e, f
CALL (ep, e) { UNWIND e.mentions AS key MATCH (n:Entity {key: key}) CREATE (ep)-[:MENTIONS]->(n) }
CALL (new, f) { UNWIND f.about AS key MATCH (n:Entity {key: key}) CREATE (new)-[:ABOUT]->(n) }
WITH new
OPTIONAL MATCH (old:Fact {slot: new.slot}) WHERE old <> new AND old.closedAt IS NULL
FOREACH (o IN CASE WHEN old IS NULL THEN [] ELSE [old] END |
  SET o.validTo = new.validFrom, o.closedAt = new.recordedAt
  CREATE (new)-[:SUPERSEDES]->(o))
"""


def run(path: str, statements, codec: str = "json") -> None:
    """Open (or create) a store and run (statement, params) pairs, then close it so it checkpoints."""
    if not path.endswith(".rl"):
        os.environ["RELATE_SNAPSHOT_FORMAT"] = codec
    c = open_store(path, read_only=False)
    try:
        for stmt, params in statements:
            c.execute(stmt, params)
    finally:
        c.close()


def copy_store(src: str, dst: str) -> None:
    """Copy a closed store whole (marker files included), as git would commit it."""
    copy(src, dst)


def entity(key: str, label: str = "Person"):
    return (f"MERGE (e:Entity:`{label}` {{key: $key}}) ON CREATE SET e.name = $name", {"key": key, "name": key.title()})


def embed(meaning: str, text: str) -> list[float]:
    """A stand-in for an embedding model: a fact's vector comes from the question it answers (`meaning`) plus a
    little from its own wording, so facts that answer the same question land close together and others do not."""
    question = random.Random(hashlib.sha1(meaning.encode()).digest())
    wording = random.Random(hashlib.sha1(text.encode()).digest())
    v = [question.gauss(0, 1) + 0.1 * wording.gauss(0, 1) for _ in range(DIMS)]
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


def fact(fact_id: str, episode_id: str, session: str, at: str, slot: str, about: list[str], text: str,
         meaning: str | None = None):
    """One assertion: an episode at `at` that yields a fact for `slot` (closing the slot's current fact). Its
    embedding answers `meaning`, by default the slot itself."""
    embedding = embed(meaning or slot, text)
    return (ASSERT_FACT, {
        "e": {"id": episode_id, "session": session, "kind": "message", "at": at, "text": text, "mentions": about},
        "f": {"id": fact_id, "text": text, "slot": slot, "about": about, "validFrom": at, "embedding": embedding,
              "dims": DIMS},
    })


def memory_base():
    """The guide's example memory: four people, two projects, two facts from session s1."""
    stmts = [(s, {}) for s in MEMORY_SCHEMA]
    stmts += [entity(p) for p in ("ada", "grace", "noor", "lin")]
    stmts += [entity(p, "Project") for p in ("relate", "docs")]
    stmts.append(fact("f1", "e1", "s1", "2026-03-02T10:00:00Z", "relate/release-reviewer", ["grace", "relate"],
                      "Grace reviews each relate release."))
    stmts.append(fact("f2", "e2", "s1", "2026-03-02T10:05:00Z", "relate/triage", ["noor", "relate"],
                      "Noor triages new relate issues."))
    return stmts
