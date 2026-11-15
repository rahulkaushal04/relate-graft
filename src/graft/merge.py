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
"""
from __future__ import annotations

from typing import Callable, NamedTuple

from .store import Node, Rel, is_unkeyed, schema_keys, snapshot, stable


class Conflict(NamedTuple):
    kind: str
    key: tuple
    detail: str = ""


class MergeResult(NamedTuple):
    conflicts: list
    notes: list
    nodes: dict
    rels: dict


def _same(a, b) -> bool:
    return stable(a) == stable(b)


def _merge_props(base: dict, ours: dict, theirs: dict, key, conflicts: list) -> dict:
    merged = {}
    for p in set(base) | set(ours) | set(theirs):
        b, o, t = base.get(p), ours.get(p), theirs.get(p)
        if _same(o, t) or _same(t, b):
            v = o
        elif _same(o, b):
            v = t
        else:
            conflicts.append(Conflict("property", key, p))
            v = o
        if v is not None:
            merged[p] = v
    return merged


def _merge_nodes(bn, on, tn, conflicts, notes) -> dict:
    nodes = {}
    for k in bn:
        if is_unkeyed(k) and (k not in on or k not in tn):
            conflicts.append(Conflict("unkeyed node changed", k, "add a uniqueness constraint for this label"))
    for k in set(bn) | set(on) | set(tn):
        b, o, t = bn.get(k), on.get(k), tn.get(k)
        if _same(o, t) or _same(t, b):
            v = o
        elif _same(o, b):
            v = t
        elif b is None:
            conflicts.append(Conflict("add/add", k))
            v = o
        elif o is None or t is None:
            survivor = t if o is None else o
            if survivor.eid != b.eid:
                conflicts.append(Conflict("delete/replace", k))
                v = survivor
            else:
                notes.append(("delete wins over modify", k))
                v = None
        elif o.eid != b.eid or t.eid != b.eid:
            if _same(o.props, t.props):
                v = o if o.eid != b.eid else t
            else:
                conflicts.append(Conflict("replace/modify", k))
                v = o
        else:
            v = Node(b.eid, tuple(sorted(set(o.labels) | set(t.labels))),
                     _merge_props(b.props, o.props, t.props, k, conflicts))
        if v is not None:
            nodes[k] = v
    return nodes


def _merge_rels(br, orl, tr, nodes, conflicts, notes) -> dict:
    rels = {}
    for k in set(br) | set(orl) | set(tr):
        b, o, t = br.get(k), orl.get(k), tr.get(k)
        if _same(o, t) or _same(t, b):
            v = o
        elif _same(o, b):
            v = t
        elif b is None:
            conflicts.append(Conflict("add/add relationship", k))
            v = o
        elif o is None or t is None:
            v = None                                    # delete beats a property change on a relationship
        else:
            v = Rel(o.ends, _merge_props(b.props, o.props, t.props, k, conflicts))
        if v is None:
            continue
        _, start, end = k
        if start not in nodes or end not in nodes:
            notes.append(("edge to deleted node dropped", k))
            continue
        stale = [nk for nk, eid in ((start, v.ends[0]), (end, v.ends[1])) if nodes[nk].eid != eid]
        if stale and k not in br:
            conflicts.append(Conflict("edge to replaced node", k))
            continue
        rels[k] = v
    return rels


Resolver = Callable[[list, dict, dict, dict, dict], tuple]


def merge(base: str, ours: str, theirs: str, resolver: Resolver | None = None) -> MergeResult:
    """Merge three versions of a store (paths to store directories)."""
    keys = schema_keys(base)
    (bn, br), (on, orl), (tn, tr) = snapshot(base, keys), snapshot(ours, keys), snapshot(theirs, keys)
    conflicts, notes = [], []
    nodes = _merge_nodes(bn, on, tn, conflicts, notes)
    rels = _merge_rels(br, orl, tr, nodes, conflicts, notes)
    if resolver:
        conflicts, nodes, rels, more = resolver(conflicts, nodes, rels, bn, br)
        notes += more
    return MergeResult(conflicts, notes, nodes, rels)
