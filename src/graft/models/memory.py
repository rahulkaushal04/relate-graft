"""Relate's agent-memory model (https://relatedb.ai/docs/guides/agents/model-agent-memory/).

Entity / Episode / Fact; (:Fact)-[:FROM]->(:Episode), (:Fact)-[:ABOUT]->(:Entity), (:Fact)-[:SUPERSEDES]->(:Fact).
Nothing is deleted: a correction closes the old fact (validTo, closedAt) and the new fact SUPERSEDES it.
A `slot` holds one current fact at a time.
"""
from __future__ import annotations

from ..merge import Conflict
from ..store import Node, Rel, stable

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


def _is_fact(node: Node) -> bool:
    return "Fact" in node.labels


def resolve(conflicts: list, nodes: dict, rels: dict, base_nodes: dict, base_rels: dict):
    """For every slot the merge touched, rebuild its fact chain in recordedAt order, as one agent that saw every
    episode in time order would have written it: each fact closes its predecessor and SUPERSEDES it."""
    touched = {n.props.get("slot") for k, n in nodes.items()
               if _is_fact(n) and (k not in base_nodes or stable(base_nodes[k].props) != stable(n.props))}
    touched |= {nodes[c.key].props.get("slot") for c in conflicts
                if c.kind == "property" and c.key in nodes and _is_fact(nodes[c.key])}
    notes = []
    for slot in touched:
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
    remaining = [c for c in conflicts
                 if not (c.kind == "property" and c.detail in ("validTo", "closedAt")
                         and c.key in nodes and _is_fact(nodes[c.key]) and nodes[c.key].props.get("slot") in touched)]
    return remaining, nodes, rels, notes
