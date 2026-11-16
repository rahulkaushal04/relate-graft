"""A merge session: the state Graft keeps while a git merge, rebase or cherry-pick of a Relate store is in progress.

State lives in <git dir>/graft/<store slug>/, so it is never committed:
  base/ ours/ theirs/   the three versions of the store, exported from git
  decisions.json        {conflict id: choice}, recorded by `graft resolve --choose` or the MCP graft_resolve tool
  report.json           the open conflicts and invariant violations
  conflicts/            the same report as a small Relate store: (:Merge)-[:HAS]->(:Conflict)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

from .. import invariants as inv
from ..merge import Conflict, describe, merge
from ..models import MODELS, detect
from ..store import copy, open_store, remove, schema_keys, stable, write


def git(*args: str, cwd: str | None = None) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True, cwd=cwd).stdout.strip()


# The git operations that stop on conflicts: the ref naming the other side, and the command that finishes it.
OPERATIONS = (("MERGE_HEAD", "git commit"), ("REBASE_HEAD", "git rebase --continue"),
              ("CHERRY_PICK_HEAD", "git cherry-pick --continue"))


def operation(repo: str):
    """(ref, finish command) of the git operation waiting on conflicts, or None."""
    git_dir = git("rev-parse", "--absolute-git-dir", cwd=repo)
    return next(((ref, finish) for ref, finish in OPERATIONS if os.path.exists(os.path.join(git_dir, ref))), None)


def merge_in_progress(repo: str) -> bool:
    return operation(repo) is not None


def is_store(path: str) -> bool:
    if path.endswith(".rl"):
        return os.path.isfile(path)
    return (os.path.exists(os.path.join(path, "manifest.json")) and os.path.isdir(os.path.join(path, "wal"))) or \
        os.path.exists(os.path.join(path, ".cypherlite", "manifest.json"))


def conflicted_stores(repo: str) -> list[str]:
    """Relate store directories (relative to the repo root) that have unmerged files."""
    out = git("diff", "--name-only", "--diff-filter=U", cwd=repo)
    roots = set()
    for path in filter(None, out.splitlines()):
        if path.endswith(".rl"):                       # a single-file store is its own root
            roots.add(path)
            continue
        parts = path.split("/")
        for i in range(len(parts) - 1, 0, -1):
            candidate = "/".join(parts[:i])
            if is_store(os.path.join(repo, candidate)) or _store_in(repo, operation(repo)[0], candidate):
                roots.add(candidate)
                break
    return sorted(roots)


def _store_in(repo: str, rev: str, path: str) -> bool:
    """Whether `path` is a Relate store at `rev` (it may not exist in the working tree)."""
    listed = git("ls-tree", "-r", "--name-only", rev, "--", f"{path}/manifest.json", f"{path}/.cypherlite/manifest.json",
                 cwd=repo)
    return bool(listed)


class Session:
    def __init__(self, repo: str, store: str, model_name: str | None = None):
        self.repo = git("rev-parse", "--show-toplevel", cwd=repo)
        self.store = os.path.relpath(os.path.join(self.repo, store) if not os.path.isabs(store) else store, self.repo)
        slug = self.store.replace(os.sep, "__").replace("/", "__")
        self.dir = os.path.join(git("rev-parse", "--absolute-git-dir", cwd=self.repo), "graft", slug)
        self.model_name = model_name
        self.ext = ".rl" if self.store.endswith(".rl") else ""

    # ------------------------------------------------------------- state
    def _path(self, *parts):
        return os.path.join(self.dir, *parts)

    def _v(self, version: str) -> str:
        """Where one version of the store (base, ours, theirs, merged) lives in the session."""
        return self._path(version + self.ext)

    def prepare(self) -> None:
        """Export base / ours / theirs once per operation (re-exported if HEAD or the other side moved). A merge's
        base is the merge base; a rebase or cherry-pick replays one commit, so its base is that commit's parent."""
        op = operation(self.repo)
        if op is None:
            raise RuntimeError("no git merge, rebase or cherry-pick is in progress")
        ref, self.finish = op
        revs = {"ours": git("rev-parse", "HEAD", cwd=self.repo), "theirs": git("rev-parse", ref, cwd=self.repo)}
        revs["base"] = (git("merge-base", revs["ours"], revs["theirs"], cwd=self.repo) if ref == "MERGE_HEAD"
                        else git("rev-parse", f"{revs['theirs']}^", cwd=self.repo))
        meta = self._path("meta.json")
        if os.path.exists(meta) and json.load(open(meta)) == revs:
            return
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        for side, rev in revs.items():
            tar = subprocess.run(["git", "archive", rev, "--", self.store], cwd=self.repo, capture_output=True, check=True).stdout
            tmp = self._path("_export")
            os.makedirs(tmp, exist_ok=True)
            subprocess.run(["tar", "-x", "-C", tmp], input=tar, check=True)
            shutil.move(os.path.join(tmp, self.store), self._v(side))
            shutil.rmtree(tmp)
        json.dump(revs, open(meta, "w"))

    def decisions(self) -> dict:
        path = self._path("decisions.json")
        return json.load(open(path)) if os.path.exists(path) else {}

    def decide(self, conflict_id: str, choice: str) -> None:
        d = self.decisions()
        d[conflict_id] = choice
        json.dump(d, open(self._path("decisions.json"), "w"), indent=2)

    def report(self) -> dict:
        path = self._path("report.json")
        return json.load(open(path)) if os.path.exists(path) else {}

    def model(self):
        return MODELS[self.model_name] if self.model_name else detect(self._v("base"))

    # ------------------------------------------------------------- merge
    def run(self) -> dict:
        """Merge with the recorded decisions. On success the merged store replaces the working copy and is staged."""
        self.prepare()
        model = self.model()
        result = merge(self._v("base"), self._v("ours"), self._v("theirs"),
                       resolver=model.resolver, decisions=self.decisions())
        violated = {}
        merged = self._v("merged")
        remove(merged)
        if not result.conflicts:
            write(merged, [self._v(v) for v in ("base", "ours", "theirs")], result.nodes, result.rels)
            violated = inv.check(merged, model.invariants)
        if result.conflicts or violated:
            report = {"store": self.store, "model": model.name, "invariant_violations": violated,
                      "conflicts": [self._describe(c) for c in result.conflicts]}
            json.dump(report, open(self._path("report.json"), "w"), indent=2, default=str)
            self._write_conflict_graph(report)
            return {"merged": False, **report}
        target = os.path.join(self.repo, self.store)
        remove(target)
        copy(merged, target)
        git("add", "-A", "--", self.store, cwd=self.repo)
        notes = [describe(n) for n in result.notes]
        shutil.rmtree(self.dir, ignore_errors=True)
        return {"merged": True, "store": self.store, "model": model.name, "nodes": len(result.nodes),
                "relationships": len(result.rels), "notes": notes, "next": self.finish}

    # ------------------------------------------------------------- explain
    def _describe(self, c) -> dict:
        if c.kind == "same question":                 # two facts: ours's is named by detail, theirs's by the key
            text = lambda side, key: self._value(side, Conflict("property", key, "text"))
            values = {"base": None, "ours": text("ours", ("Fact", c.detail)), "theirs": text("theirs", c.key)}
        else:
            values = {side: self._value(side, c) for side in ("base", "ours", "theirs")}
        return {"id": c.id, "kind": c.kind, "element": list(c.key), "detail": c.detail, "choices": list(c.choices),
                "values": values}

    def _match(self, side: str, key: list, var: str):
        """A MATCH clause binding `var` to the node with this key in one version, or None for unkeyed nodes."""
        label, value = key[0], key[1]
        prop = schema_keys(self._v(side)).get(label)
        if prop is None:
            return None
        return f"MATCH ({var}:`{label}`) WHERE toString({var}.`{prop}`) = ${var}_key", {f"{var}_key": value}

    def _value(self, side: str, c):
        """The conflicting value as it is in one version (a property, or a node's or relationship's properties)."""
        if len(c.key) >= 3 and isinstance(c.key[1], (tuple, list)):          # relationship: (type, start, end[, n])
            rtype, start, end = c.key[:3]
            a, b = self._match(side, list(start), "s"), self._match(side, list(end), "e")
            if not a or not b:
                return None
            query, params = f"{a[0]} {b[0]} MATCH (s)-[r:`{rtype}`]->(e) RETURN properties(r) AS p", {**a[1], **b[1]}
        else:
            m = self._match(side, list(c.key), "n")
            if not m:
                return None
            query, params = f"{m[0]} RETURN properties(n) AS p", m[1]
        conn = open_store(self._v(side))
        try:
            rows = conn.execute(query, params).fetchall()
        finally:
            conn.close()
        if not rows:
            return None
        props = rows[0]["p"]
        return json.loads(stable(props.get(c.detail) if c.kind == "property" else props))

    def explain(self, conflict_id: str) -> dict:
        """The conflict, each side's value, and the evidence each branch added around the element: neighbours that
        are new relative to the base (for agent memory: the episodes a fact came FROM, or that MENTION an entity)."""
        conflict = next((c for c in self.report().get("conflicts", []) if c["id"] == conflict_id), None)
        if conflict is None:
            raise KeyError(f"no open conflict {conflict_id}")
        element = conflict["element"]
        node_keys = [element[1], element[2]] if len(element) >= 3 and isinstance(element[1], list) else [element]
        if conflict["kind"] == "same question":
            node_keys.append(["Fact", conflict["detail"]])
        evidence = {}
        for side in ("ours", "theirs"):
            base_n = {json.dumps(n) for k in node_keys for n in self._neighbours("base", k)}
            evidence[side] = [n for k in node_keys for n in self._neighbours(side, k) if json.dumps(n) not in base_n]
        return {**conflict, "evidence_added_since_base": evidence}

    def _neighbours(self, side: str, key: list) -> list:
        m = self._match(side, key, "n")
        if not m:
            return []
        c = open_store(self._v(side))
        try:
            rows = c.execute(m[0] + " MATCH (n)-[r]-(x) RETURN type(r) AS rel, startNode(r) = n AS out, "
                                    "labels(x) AS labels, properties(x) AS props", m[1]).fetchall()
        finally:
            c.close()
        out = []
        for r in rows:
            props = {k: v for k, v in r["props"].items() if not hasattr(v, "dimension") and k != "embedding"}
            out.append(json.loads(stable({"relationship": r["rel"], "direction": "out" if r["out"] else "in",
                                          "labels": sorted(r["labels"]), "properties": props})))
        return sorted(out, key=json.dumps)

    def _write_conflict_graph(self, report: dict) -> None:
        path = self._path("conflicts")
        shutil.rmtree(path, ignore_errors=True)
        os.environ["RELATE_SNAPSHOT_FORMAT"] = "json"
        c = open_store(path, read_only=False)
        try:
            meta = json.load(open(self._path("meta.json")))
            c.execute("CREATE (:Merge {store: $s, model: $m, base: $b, ours: $o, theirs: $t})",
                      {"s": report["store"], "m": report["model"], "b": meta["base"], "o": meta["ours"], "t": meta["theirs"]})
            for x in report["conflicts"]:
                c.execute("MATCH (m:Merge) CREATE (m)-[:HAS]->(:Conflict {id: $id, kind: $kind, element: $el, "
                          "detail: $detail, choices: $choices, base: $b, ours: $o, theirs: $t})",
                          {"id": x["id"], "kind": x["kind"], "el": json.dumps(x["element"]), "detail": x["detail"],
                           "choices": x["choices"], "b": json.dumps(x["values"]["base"], default=str),
                           "o": json.dumps(x["values"]["ours"], default=str), "t": json.dumps(x["values"]["theirs"], default=str)})
            for name, n in report["invariant_violations"].items():
                c.execute("MATCH (m:Merge) CREATE (m)-[:HAS]->(:Violation {invariant: $n, count: $c})", {"n": name, "c": n})
        finally:
            c.close()
