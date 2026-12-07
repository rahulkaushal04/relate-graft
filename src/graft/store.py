"""Reading and writing Relate stores for merging.

Identity: a node's key is (label, value) for a label that has a single-property uniqueness constraint in the
store's schema. Nodes with no keyed label are identified by a content hash, which is only safe for nodes that
never change (the merge flags any change to them). Relationships are keyed by (type, start key, end key).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from contextlib import contextmanager
from typing import NamedTuple

import relate


class Node(NamedTuple):
    eid: str            # Relate element id: lineage (same key + new eid = the node was re-created)
    labels: tuple
    props: dict


class Rel(NamedTuple):
    ends: tuple         # (start eid, end eid) as seen in that version
    props: dict


def open_store(path: str, read_only: bool = True):
    return relate.connect(path, read_only=read_only)


@contextmanager
def snapshot_format(name: str | None):
    """Set the codec a new directory store is written in, for this block only. Left set, it would make every later
    open in the same process (the MCP server's, say) demand that codec of stores written in another one."""
    before = os.environ.get("RELATE_SNAPSHOT_FORMAT")
    if name:
        os.environ["RELATE_SNAPSHOT_FORMAT"] = name
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("RELATE_SNAPSHOT_FORMAT", None)
        else:
            os.environ["RELATE_SNAPSHOT_FORMAT"] = before


def codec(path: str) -> str:
    """The store's snapshot codec. JSON and Parquet stores keep manifest.json at the root; markdown stores keep it
    under .cypherlite/ (the root holds one note per node)."""
    for manifest in (os.path.join(path, "manifest.json"), os.path.join(path, ".cypherlite", "manifest.json")):
        if os.path.exists(manifest):
            return json.load(open(manifest)).get("codec", "parquet")
    return "parquet"


def stable(value) -> str:
    """Comparable form of any property value (datetimes and typed vectors included)."""
    return json.dumps(value, sort_keys=True, default=str)


def schema_keys(path: str) -> dict[str, str]:
    """label -> key property, from single-property uniqueness constraints."""
    c = open_store(path)
    try:
        rows = c.execute(
            "SHOW CONSTRAINTS YIELD labelsOrTypes, properties, type "
            "RETURN labelsOrTypes AS l, properties AS p, type AS t").fetchall()
    finally:
        c.close()
    return {r["l"][0]: r["p"][0] for r in rows if "UNIQUE" in str(r["t"]).upper() and len(r["p"]) == 1}


def node_key(labels, props, keys) -> tuple:
    keyed = sorted(label for label in labels if label in keys and props.get(keys[label]) is not None)
    if keyed:
        return (keyed[0], str(props[keys[keyed[0]]]))
    digest = hashlib.sha1(stable(props).encode()).hexdigest()[:16]
    return ("~" + "|".join(sorted(labels)), digest)


def is_unkeyed(key: tuple) -> bool:
    return key[0].startswith("~")


def snapshot(path: str, keys: dict[str, str]) -> tuple[dict, dict]:
    c = open_store(path)
    try:
        nodes, key_of = {}, {}
        for r in c.execute("MATCH (n) RETURN elementId(n) AS id, labels(n) AS l, properties(n) AS p").fetchall():
            k = node_key(r["l"], r["p"], keys)
            n = 0
            while (k if n == 0 else (k[0], f"{k[1]}#{n}")) in nodes:     # identical unkeyed nodes: count them
                n += 1
            k = k if n == 0 else (k[0], f"{k[1]}#{n}")
            nodes[k] = Node(r["id"], tuple(sorted(r["l"])), r["p"])
            key_of[r["id"]] = k
        groups = {}
        for r in c.execute("MATCH (a)-[x]->(b) RETURN type(x) AS t, elementId(a) AS a, "
                           "elementId(b) AS b, properties(x) AS p").fetchall():
            groups.setdefault((r["t"], key_of[r["a"]], key_of[r["b"]]), []).append(Rel((r["a"], r["b"]), r["p"]))
    finally:
        c.close()
    rels = {}
    for k, group in groups.items():
        rels.update({k: group[0]} if len(group) == 1 else parallel(k, group))
    return nodes, rels


def parallel(key: tuple, group: list) -> dict:
    """Keys for several relationships of one type between the same two nodes (a purchase history, say): each one is
    told apart by its content, and identical copies by a count, so they merge as a multiset."""
    out, seen = {}, {}
    for r in sorted(group, key=lambda r: stable(r.props)):
        digest = hashlib.sha1(stable(r.props).encode()).hexdigest()[:16]
        seen[digest] = seen.get(digest, -1) + 1
        out[(*key, f"~{digest}#{seen[digest]}")] = r
    return out


def is_store(path: str) -> bool:
    """A Relate store: a .rl file, or a directory with a manifest (at its root, or under .cypherlite/ for markdown)."""
    if path.endswith(".rl"):
        return os.path.isfile(path)
    return (os.path.exists(os.path.join(path, "manifest.json")) and os.path.isdir(os.path.join(path, "wal"))) or \
        os.path.exists(os.path.join(path, ".cypherlite", "manifest.json"))


def is_single_file(path: str) -> bool:
    return path.endswith(".rl")


def copy(src: str, dst: str) -> None:
    """Copy a closed store whole: a .rl file, or a directory with its marker files."""
    (shutil.copyfile if is_single_file(src) else shutil.copytree)(src, dst)


def remove(path: str) -> None:
    if os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)


def schema_statements(path: str) -> list[str]:
    """The store's schema as Cypher: Relate's own CREATE statement for every constraint and index (lookup indexes
    and the indexes a constraint owns come back with the store and its constraints)."""
    c = open_store(path)
    try:
        constraints = c.execute("SHOW CONSTRAINTS YIELD createStatement AS s RETURN s").fetchall()
        indexes = c.execute("SHOW INDEXES YIELD type, owningConstraint, createStatement AS s "
                            "WHERE type <> 'LOOKUP' AND owningConstraint IS NULL RETURN s").fetchall()
    finally:
        c.close()
    return [r["s"] for r in constraints + indexes]


def write(out: str, schema_from, nodes: dict, rels: dict) -> None:
    """Write a fresh store through Relate. Layout and codec come from the first store in `schema_from` (the base);
    the schema is the union of every store's, so an index or constraint one branch added is kept. `out` must not
    exist: writing into a store would mix the merge with what is already there."""
    if os.path.exists(out):
        raise FileExistsError(f"{out} already exists; write the merge to a new path")
    sources = [schema_from] if isinstance(schema_from, str) else list(schema_from)
    schema = list(dict.fromkeys(stmt for src in sources for stmt in schema_statements(src)))
    with snapshot_format(None if is_single_file(sources[0]) else codec(sources[0])):
        c = open_store(out, read_only=False)
        try:
            for stmt in schema:
                c.execute(stmt)
            eid = {}
            for k, n in nodes.items():
                labels = "".join(f":`{label}`" for label in n.labels)
                eid[k] = c.execute(f"CREATE (n{labels}) SET n = $p RETURN elementId(n) AS id", {"p": n.props}).fetchall()[0]["id"]
            for (rtype, a, b, *_), r in rels.items():
                c.execute(f"MATCH (a), (b) WHERE elementId(a) = $a AND elementId(b) = $b "
                          f"CREATE (a)-[r:`{rtype}`]->(b) SET r = $p", {"a": eid[a], "b": eid[b], "p": r.props})
        finally:
            c.close()


def canonical(path: str) -> tuple:
    """Order- and id-independent view of a store, for comparing merge results."""
    nodes, rels = snapshot(path, schema_keys(path))
    return (tuple(sorted((str(k), stable(sorted(n.labels)), stable(n.props)) for k, n in nodes.items())),
            tuple(sorted((str(k), stable(r.props)) for k, r in rels.items())))
