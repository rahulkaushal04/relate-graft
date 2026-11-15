"""graft: semantic three-way merge for Relate stores.

  graft install <store>                      prepare a git repo (store files marked binary)
  graft resolve <store> [--model M]          during a conflicted `git merge`: merge the store and stage it
  graft merge <base> <ours> <theirs> -o OUT  merge three store directories outside git
  graft check <store> [--model M]            run a model's invariants on a store
"""
from __future__ import annotations

import argparse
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
    p = sub.add_parser("merge"); p.add_argument("base"); p.add_argument("ours"); p.add_argument("theirs")
    p.add_argument("-o", "--out", required=True); p.add_argument("--model", choices=sorted(MODELS))
    p = sub.add_parser("check"); p.add_argument("store"); p.add_argument("--model", choices=sorted(MODELS))
    a = ap.parse_args(argv)

    if a.cmd == "install":
        gitops.install(a.store)
        return 0
    if a.cmd == "resolve":
        return gitops.resolve(a.store, a.model)
    if a.cmd == "check":
        model = MODELS[a.model] if a.model else detect(a.store)
        bad = invariants.check(a.store, model.invariants)
        print(f"{model.name} model: " + ("all invariants hold" if not bad else f"violations {bad}"))
        return 1 if bad else 0
    model = MODELS[a.model] if a.model else detect(a.base)
    result = merge(a.base, a.ours, a.theirs, resolver=model.resolver)
    if result.conflicts:
        for c in result.conflicts:
            print(f"conflict {c.kind:24} {c.key} {c.detail}")
        return 1
    write(a.out, a.base, result.nodes, result.rels)
    bad = invariants.check(a.out, model.invariants)
    if bad:
        print(f"invariant violations {bad}: output written to {a.out} for inspection, not trustworthy")
        return 1
    print(f"merged into {a.out}: {len(result.nodes)} nodes, {len(result.rels)} relationships")
    return 0


if __name__ == "__main__":
    sys.exit(main())
