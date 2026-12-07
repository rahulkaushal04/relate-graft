"""Relate's agent-memory model (https://relatedb.ai/docs/guides/agents/model-agent-memory/).

Entity / Episode / Fact; (:Fact)-[:FROM]->(:Episode), (:Fact)-[:ABOUT]->(:Entity), (:Fact)-[:SUPERSEDES]->(:Fact).
Nothing is deleted: a correction closes the old fact (validTo, closedAt) and the new fact SUPERSEDES it.
A `slot` holds one current fact at a time.
"""
from __future__ import annotations

from ..merge import Conflict
from ..store import Node, Rel, open_store, stable

INVARIANTS = {
    "one current fact per slot":
        "MATCH (f:Fact) WHERE f.closedAt IS NULL WITH f.slot AS s, count(*) AS n WHERE n > 1 RETURN count(*) AS bad",
    "a fact is superseded at most once":
        "MATCH (old:Fact)<-[:SUPERSEDES]-(:Fact) WITH old, count(*) AS c WHERE c > 1 RETURN count(*) AS bad",
    "every fact has provenance":
        "MATCH (f:Fact) WHERE NOT EXISTS { (f)-[:FROM]->(:Episode) } RETURN count(*) AS bad",
    "SUPERSEDES is acyclic":
        "MATCH p = (f:Fact)-[:SUPERSEDES]->+(f) RETURN count(p) AS bad",
}


# Relate's cosine score is (1 + cosine) / 2. shortcut: one threshold for every embedding model; a model whose
# paraphrases score lower needs its own value here.
SAME_QUESTION = 0.95


def _is_fact(node: Node) -> bool:
    return "Fact" in node.labels


def _fact_index(path: str):
    """The name of the store's vector index on Fact.embedding, if it has one (Relate's recall index)."""
    c = open_store(path)
    try:
        rows = c.execute("SHOW INDEXES YIELD name, type, labelsOrTypes AS l, properties AS p "
                         "WHERE type = 'VECTOR' RETURN name, l, p").fetchall()
    finally:
        c.close()
    return next((r["name"] for r in rows if r["l"] == ["Fact"] and r["p"][0] == "embedding"), None)   # then any WITH props


def same_question(nodes: dict, rels: dict, base_nodes: dict, stores: tuple, decide, notes: list) -> None:
    """Two facts written on different branches, in different slots, that answer the same question by meaning.
    Each branch alone is valid; merged, recall would return two current answers. Found with Relate's vector search
    over ours, and settled by a decision: "same" closes the older fact and links the newer one to it with
    SUPERSEDES, as a correction would; "different" keeps both."""
    _, ours, theirs = stores
    index = _fact_index(ours)
    if index is None:
        notes.append(("same-question check skipped: no vector index on Fact.embedding",))
        return
    current = lambda k: k in nodes and _is_fact(nodes[k]) and nodes[k].props.get("closedAt") is None
    theirs_new = [k for k, n in nodes.items() if k not in base_nodes and current(k)]
    c_ours, c_theirs = open_store(ours), open_store(theirs)
    try:
        in_theirs = {("Fact", str(r["id"])) for r in c_theirs.execute("MATCH (f:Fact) RETURN f.id AS id").fetchall()}
        for t in [k for k in theirs_new if k in in_theirs]:
            hits = c_ours.execute(f"MATCH (f:Fact) SEARCH f IN (VECTOR INDEX `{index}` FOR $v LIMIT 10) SCORE AS score "
                                  "RETURN f.id AS id, score", {"v": list(nodes[t].props["embedding"].values)}).fetchall()
            for h in hits:
                o = ("Fact", str(h["id"]))
                if (h["score"] < SAME_QUESTION or o in base_nodes or o == t or not current(o)
                        or o in in_theirs or nodes[o].props.get("slot") == nodes[t].props.get("slot")):
                    continue
                if decide(Conflict("same question", t, o[1]), {"same": True, "different": False}, False):
                    older, newer = sorted((o, t), key=lambda k: str(nodes[k].props.get("recordedAt")))
                    nodes[older] = nodes[older]._replace(props=dict(nodes[older].props,
                        validTo=nodes[newer].props.get("validFrom"), closedAt=nodes[newer].props.get("recordedAt")))
                    rels[("SUPERSEDES", newer, older)] = Rel((nodes[newer].eid, nodes[older].eid), {})
                    notes.append(("same question", nodes[newer].props.get("slot"), nodes[older].props.get("slot")))
    finally:
        c_ours.close(); c_theirs.close()


def resolve(conflicts: list, nodes: dict, rels: dict, base_nodes: dict, base_rels: dict, stores=None, decide=None):
    """For every slot the merge touched, rebuild its fact chain in recordedAt order, as one agent that saw every
    episode in time order would have written it: each fact closes its predecessor and SUPERSEDES it."""
    touched = {n.props.get("slot") for k, n in nodes.items()
               if _is_fact(n) and (k not in base_nodes or stable(base_nodes[k].props) != stable(n.props))}
    touched |= {nodes[c.key].props.get("slot") for c in conflicts
                if c.kind == "property" and c.key in nodes and _is_fact(nodes[c.key])}
    touched.discard(None)                             # a fact with no slot is in no correction chain
    notes = []
    for slot in sorted(touched):
        chain = sorted((k for k, n in nodes.items() if _is_fact(n) and n.props.get("slot") == slot),
                       key=lambda k: str(nodes[k].props.get("recordedAt")))
        for k in [k for k in rels if k[0] == "SUPERSEDES" and k[1] in chain]:
            del rels[k]
        for older, newer in zip(chain, chain[1:]):
            props = dict(nodes[older].props,
                         validTo=nodes[newer].props.get("validFrom"),
                         closedAt=nodes[newer].props.get("recordedAt"))
            nodes[older] = nodes[older]._replace(props=props)
            rels[("SUPERSEDES", newer, older)] = Rel((nodes[newer].eid, nodes[older].eid), {})
        if chain:
            last = nodes[chain[-1]]
            nodes[chain[-1]] = last._replace(props={p: v for p, v in last.props.items() if p not in ("validTo", "closedAt")})
        notes.append(("chronological slot chain", slot, len(chain)))
    if stores and decide:
        same_question(nodes, rels, base_nodes, stores, decide, notes)
    remaining = [c for c in conflicts
                 if not (c.kind == "property" and c.detail in ("validTo", "closedAt")
                         and c.key in nodes and _is_fact(nodes[c.key]) and nodes[c.key].props.get("slot") in touched)]
    return remaining, nodes, rels, notes
