"""graft: semantic three-way merge for Relate stores.

  graft install <store>                          prepare a git repo (store files marked binary)
  graft resolve <store> [--choose ID=CHOICE]...  during a conflicted merge, rebase or cherry-pick: merge and stage it
  graft status                                   open merges and their conflicts (JSON)
  graft explain <conflict id>                    one conflict: each side's value and the evidence each branch added
  graft merge <base> <ours> <theirs> -o OUT      merge three store directories outside git
  graft check <store> [--model M]                run a model's invariants on a store
  graft view [BASE OURS THEIRS] -o DIR           a static page that draws the merge (the open merge if no paths)
  graft setup-claude                             register the Claude Code hook, MCP server and skill in this repo
  graft hook                                     (Claude Code hook entry point; reads hook JSON on stdin)
  graft mcp                                      run the MCP server on stdio
"""
from __future__ import annotations

import argparse
import json
import sys

from . import gitops, invariants
from .merge import merge
from .models import MODELS, detect
from .store import write


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="graft", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("install"); p.add_argument("store")
    p = sub.add_parser("resolve"); p.add_argument("store"); p.add_argument("--model", choices=sorted(MODELS))
    p.add_argument("--choose", action="append", default=[], metavar="ID=CHOICE")
    sub.add_parser("status")
    p = sub.add_parser("explain"); p.add_argument("conflict_id")
    p = sub.add_parser("merge"); p.add_argument("base"); p.add_argument("ours"); p.add_argument("theirs")
    p.add_argument("-o", "--out", required=True); p.add_argument("--model", choices=sorted(MODELS))
    p = sub.add_parser("check"); p.add_argument("store"); p.add_argument("--model", choices=sorted(MODELS))
    p = sub.add_parser("view"); p.add_argument("stores", nargs="*", metavar="STORE")
    p.add_argument("-o", "--out", required=True); p.add_argument("--model", choices=sorted(MODELS))
    sub.add_parser("setup-claude"); sub.add_parser("hook"); sub.add_parser("mcp")
    a = ap.parse_args(argv)

    if a.cmd == "install":
        print(f"{gitops.install(a.store)} marked binary in .gitattributes; commit it with the store")
        return 0
    if a.cmd == "resolve":
        from .hook import summarize
        outcome = gitops.resolve(a.store, a.model, a.choose)
        print(summarize([outcome]))
        return 0 if outcome["merged"] else 1
    if a.cmd == "status":
        print(json.dumps(gitops.status(), indent=2, default=str))
        return 0
    if a.cmd == "explain":
        try:
            print(json.dumps(gitops.session_for(a.conflict_id).explain(a.conflict_id), indent=2, default=str))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if a.cmd == "view":
        from .view import revisions, scenario, write_view
        if len(a.stores) == 3:
            scenarios = [scenario("merge", *a.stores, model_name=a.model)]
        elif not a.stores:
            scenarios = []
            for s in gitops.open_sessions():
                s.prepare()
                scenarios.append(scenario(s.store, s._v("base"), s._v("ours"), s._v("theirs"), a.model or s.model_name,
                                          s.decisions(), revs=revisions(s), store=s.store))
        else:
            ap.error("view takes BASE OURS THEIRS, or no paths during a merge")
        if not scenarios:
            print("no merge in progress", file=sys.stderr)
            return 1
        print(f"wrote {write_view(a.out, scenarios)}; serve the directory over HTTP (python -m http.server -d {a.out})")
        return 0
    if a.cmd == "setup-claude":
        from .claude import setup
        files, portable = setup()
        print("wrote " + ", ".join(files) + "; restart Claude Code to load the hook and MCP server")
        if not portable:
            print("note: `graft` is not on PATH, so the config names this machine's Python; install graft on PATH "
                  "(pipx or uv tool) and run setup-claude again to make it portable")
        return 0
    if a.cmd == "hook":
        from .hook import main as hook
        return hook()
    if a.cmd == "mcp":
        from .mcp_server import main as serve
        serve()
        return 0
    if a.cmd == "check":
        model = MODELS[a.model] if a.model else detect(a.store)
        bad = invariants.check(a.store, model.invariants)
        print(f"{model.name} model: " + ("all invariants hold" if not bad else f"violations {bad}"))
        return 1 if bad else 0
    model = MODELS[a.model] if a.model else detect(a.base)
    result = merge(a.base, a.ours, a.theirs, resolver=model.resolver)
    if result.conflicts:
        for c in result.conflicts:
            print(f"conflict {c.id} {c.kind:24} {c.key} {c.detail}")
        return 1
    write(a.out, [a.base, a.ours, a.theirs], result.nodes, result.rels)
    bad = invariants.check(a.out, model.invariants)
    if bad:
        print(f"invariant violations {bad}: output written to {a.out} for inspection, not trustworthy")
        return 1
    print(f"merged into {a.out}: {len(result.nodes)} nodes, {len(result.rels)} relationships")
    return 0


if __name__ == "__main__":
    sys.exit(main())
