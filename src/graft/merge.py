"""Three-way merge of Relate stores, element by element and property by property.

Rules (each one exercised by tests/test_merge.py):
  - a change on one side only is taken; identical changes on both sides are taken once;
  - the same property changed differently on both sides is a conflict;
  - a node added on both sides with different content is a conflict (add/add);
  - delete beats a concurrent modify (a note), because either application order ends with the node deleted;
  - same key + new element id = the node was replaced (deleted and re-created): replace vs modify is a conflict;
  - an edge whose endpoint ends up deleted is dropped (a note); an edge created against the old element of a
    replaced node is a conflict;
  - any change to an unkeyed node is a conflict: its identity is a content hash, so a change cannot be told apart
    from delete + add. Add a uniqueness constraint for that label.

Every conflict has a stable id. Passing decisions {conflict id: choice} re-runs the merge with those conflicts
settled: "ours" or "theirs" for most kinds, "keep" or "drop" for an edge to a replaced node.
"""
from __future__ import annotations

import hashlib
from typing import Callable, NamedTuple

from .store import Node, Rel, is_unkeyed, schema_keys, snapshot, stable

SIDES = ("ours", "theirs")


class Conflict(NamedTuple):
    kind: str
    key: tuple
    detail: str = ""
    choices: tuple = SIDES

    @property
    def id(self) -> str:
        return hashlib.sha1(stable([self.kind, list(self.key), self.detail]).encode()).hexdigest()[:10]


class MergeResult(NamedTuple):
    conflicts: list
    notes: list
    nodes: dict
    rels: dict


def _same(a, b) -> bool:
    return stable(a) == stable(b)


class _Decisions:
    """Records conflicts, or settles them from earlier decisions."""

    def __init__(self, decisions: dict | None):
        self.decisions = decisions or {}
        self.conflicts: list[Conflict] = []
        self.applied: list = []

    def settle(self, conflict: Conflict, options: dict, default):
        choice = self.decisions.get(conflict.id)
        if choice in options:
            self.applied.append(("decision applied", conflict.id, conflict.kind, conflict.key, choice))
            return options[choice]
        self.conflicts.append(conflict._replace(choices=tuple(options)))
        return default


def _merge_props(base: dict, ours: dict, theirs: dict, key, d: _Decisions) -> dict:
    merged = {}
    for p in set(base) | set(ours) | set(theirs):
        b, o, t = base.get(p), ours.get(p), theirs.get(p)
        if _same(o, t) or _same(t, b):
            v = o
        elif _same(o, b):
            v = t
        else:
            v = d.settle(Conflict("property", key, p), {"ours": o, "theirs": t}, o)
        if v is not None:
            merged[p] = v
    return merged


def _merge_nodes(bn, on, tn, d: _Decisions, notes) -> dict:
    nodes = {}
    for k in bn:
        if is_unkeyed(k) and (k not in on or k not in tn):
            d.conflicts.append(Conflict("unkeyed node changed", k, "add a uniqueness constraint for this label", ()))
    for k in set(bn) | set(on) | set(tn):
        b, o, t = bn.get(k), on.get(k), tn.get(k)
        if _same(o, t) or _same(t, b):
            v = o
        elif _same(o, b):
            v = t
        elif b is None:
            v = d.settle(Conflict("add/add", k), {"ours": o, "theirs": t}, o)
        elif o is None or t is None:
            survivor = t if o is None else o
            if survivor.eid != b.eid:
                v = d.settle(Conflict("delete/replace", k), {"ours": o, "theirs": t}, survivor)
            else:
                notes.append(("delete wins over modify", k))
                v = None
        elif o.eid != b.eid or t.eid != b.eid:
            if _same(o.props, t.props):
                v = o if o.eid != b.eid else t
            else:
                v = d.settle(Conflict("replace/modify", k), {"ours": o, "theirs": t}, o)
        else:
            v = Node(b.eid, tuple(sorted(set(o.labels) | set(t.labels))), _merge_props(b.props, o.props, t.props, k, d))
        if v is not None:
            nodes[k] = v
    return nodes


def _merge_rels(br, orl, tr, nodes, d: _Decisions, notes) -> dict:
    rels = {}
    for k in set(br) | set(orl) | set(tr):
        b, o, t = br.get(k), orl.get(k), tr.get(k)
        if _same(o, t) or _same(t, b):
            v = o
        elif _same(o, b):
            v = t
        elif b is None:
            v = d.settle(Conflict("add/add relationship", k), {"ours": o, "theirs": t}, o)
        elif o is None or t is None:
            v = None                                    # delete beats a property change on a relationship
        else:
            v = Rel(o.ends, _merge_props(b.props, o.props, t.props, k, d))
        if v is None:
            continue
        _, start, end = k
        if start not in nodes or end not in nodes:
            notes.append(("edge to deleted node dropped", k))
            continue
        stale = [nk for nk, eid in ((start, v.ends[0]), (end, v.ends[1])) if nodes[nk].eid != eid]
        if stale and k not in br:
            if not d.settle(Conflict("edge to replaced node", k), {"keep": True, "drop": False}, False):
                continue
            v = Rel((nodes[start].eid, nodes[end].eid), v.props)
        rels[k] = v
    return rels


Resolver = Callable[[list, dict, dict, dict, dict], tuple]


def merge(base: str, ours: str, theirs: str, resolver: Resolver | None = None,
          decisions: dict | None = None) -> MergeResult:
    """Merge three versions of a store (paths to store directories)."""
    keys = schema_keys(base)
    (bn, br), (on, orl), (tn, tr) = snapshot(base, keys), snapshot(ours, keys), snapshot(theirs, keys)
    d, notes = _Decisions(decisions), []
    nodes = _merge_nodes(bn, on, tn, d, notes)
    rels = _merge_rels(br, orl, tr, nodes, d, notes)
    conflicts = d.conflicts
    if resolver:
        conflicts, nodes, rels, more = resolver(conflicts, nodes, rels, bn, br)
        notes += more
    return MergeResult(conflicts, notes + d.applied, nodes, rels)
