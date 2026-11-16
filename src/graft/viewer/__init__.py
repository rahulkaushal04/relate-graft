"""`graft view`: a static page that shows a merge. Each version of the store (base, ours, theirs, merged, and the
merge under each choice of each conflict) is exported to merge.json; the page loads every version into its own
in-memory Relate store (Relate's WebAssembly build, in a worker) and draws and queries it with Cypher.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil

from ..merge import describe, merge
from ..models import MODELS, detect
from ..store import schema_keys, snapshot

STATIC = os.path.join(os.path.dirname(__file__), "static")


def _value(v):
    if isinstance(v, dt.datetime):
        return {"$datetime": v.isoformat()}
    if isinstance(v, (list, tuple)):
        return [_value(x) for x in v]
    if hasattr(v, "dimension"):                    # shortcut: vectors (embeddings) are dropped; the page draws, it
        return None                                # does not search
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def _key(k) -> str:
    return json.dumps(list(k))


def _graph(nodes: dict, rels: dict) -> dict:
    clean = lambda props: {p: x for p, v in props.items() if (x := _value(v)) is not None}
    return {"nodes": [{"k": _key(k), "labels": list(n.labels), "props": clean(n.props)} for k, n in nodes.items()],
            "rels": [{"type": t, "s": _key(a), "e": _key(b), "props": clean(r.props)} for (t, a, b, *_), r in rels.items()]}


def _element(c) -> dict:
    if len(c.key) >= 3 and isinstance(c.key[1], (tuple, list)):
        return {"rel": {"type": c.key[0], "s": _key(c.key[1]), "e": _key(c.key[2])}}
    if c.kind == "same question":
        return {"node": _key(c.key), "other": _key(("Fact", c.detail))}
    return {"node": _key(c.key)}


def revisions(session) -> dict:
    """base / ours / theirs of an open merge: short SHA and branch name, for the viewer's header."""
    import subprocess
    meta = json.load(open(os.path.join(session.dir, "meta.json")))
    def name(sha):
        out = subprocess.run(["git", "name-rev", "--name-only", "--refs=refs/heads/*", sha], cwd=session.repo,
                             capture_output=True, text=True).stdout.strip()
        return None if out in ("", "undefined") else out.split("~")[0].split("^")[0]
    return {side: {"sha": sha[:7], "branch": name(sha)} for side, sha in meta.items()}


def _clashing_files(base: str, ours: str, theirs: str) -> list[str]:
    """The store files both branches changed differently: the ones `git merge` reports as conflicts."""
    if not os.path.isdir(base):
        return [""]
    read = lambda root, rel: open(os.path.join(root, rel), "rb").read() if os.path.isfile(os.path.join(root, rel)) else None
    files = {os.path.relpath(os.path.join(d, f), side) for side in (base, ours, theirs) for d, _, fs in os.walk(side) for f in fs}
    return sorted(f for f in files if len({read(base, f), read(ours, f), read(theirs, f)}) == 3)


def scenario(title: str, base: str, ours: str, theirs: str, model_name: str | None = None,
             decisions: dict | None = None, story: str = "", revs: dict | None = None, store: str = "memory") -> dict:
    """One merge, ready to draw: the three inputs, the merge, and the merge under every choice of every conflict."""
    model = MODELS[model_name] if model_name else detect(base)
    keys = schema_keys(base)
    run = lambda d: merge(base, ours, theirs, resolver=model.resolver, decisions=d)
    result = run(decisions or {})
    conflicts = []
    for c in result.conflicts:
        outcomes = {}
        for choice in c.choices:
            r = run({**(decisions or {}), c.id: choice})
            outcomes[choice] = {"graph": _graph(r.nodes, r.rels), "open": [x.id for x in r.conflicts]}
        conflicts.append({"id": c.id, "kind": c.kind, "detail": c.detail, "choices": list(c.choices),
                          **_element(c), "outcomes": outcomes})
    return {"title": title, "story": story, "model": model.name, "store": store, "revs": revs or {},
            "files": [os.path.join(store, f) if f else store for f in _clashing_files(base, ours, theirs)],
            "invariants": model.invariants,
            "versions": {"base": _graph(*snapshot(base, keys)), "ours": _graph(*snapshot(ours, keys)),
                         "theirs": _graph(*snapshot(theirs, keys)), "merged": _graph(result.nodes, result.rels)},
            "conflicts": conflicts, "notes": [describe(n) for n in result.notes],
            "chains": sum(n[0] == "chronological slot chain" for n in result.notes)}


def write_view(out: str, scenarios: list[dict]) -> str:
    os.makedirs(out, exist_ok=True)
    for name in os.listdir(STATIC):
        shutil.copy(os.path.join(STATIC, name), os.path.join(out, name))
    with open(os.path.join(out, "merge.json"), "w") as f:
        json.dump({"scenarios": scenarios}, f, indent=1)
    return os.path.join(out, "index.html")


def serve(directory: str, port: int = 8000) -> None:
    """Serve a written viewer on this machine, print its URL, open it in the browser; Ctrl+C stops."""
    import functools
    import http.server
    import sys
    import webbrowser

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # one line per request would bury the URL
            pass

    handler = functools.partial(Quiet, directory=directory)
    try:
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:  # the port is taken: any free one
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    url = f"http://127.0.0.1:{httpd.server_port}/"  # "localhost" may resolve to ::1 and reach another server
    print(f"\n  Graft merge viewer running at {url}\n  Press Ctrl+C to stop.\n", flush=True)
    if sys.stdout.isatty() and not os.environ.get("SSH_CONNECTION"):  # over SSH the browser is on another machine
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("  stopped")
    finally:
        httpd.server_close()
