"""Benchmark: Graft vs git's text merge vs a structural JSON merge vs Relate's documented 'replay' remedy.

Two suites, each on real Relate JSON-codec stores built from a common base, with random concurrent edits:

  generic  People / Projects / WORKS_ON. Ground truth: apply branch A then B, and B then A. If both orders give
           the same graph, that graph is the correct merge ("clean"); otherwise it is a true conflict. A conflict is
           "visible" when the disagreeing element changed on both branches relative to the base; otherwise no
           snapshot-based merge (git included) can see it.
  memory   Relate's agent-memory model (Entity / Episode / Fact, SUPERSEDES, bitemporal, typed vectors), one or more
           agent assertions per branch. Ground truth: replay every episode of both branches in time order.

Usage: python bench/run.py [--generic N] [--memory N] [--seed S] [--out bench/RESULTS.md]
Seeds used in the README: generic 7 and 11, memory 202.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import random
import shutil
import subprocess
import tempfile

from graft import merge
from graft.invariants import check
from graft.models import MODELS
from graft.store import canonical, schema_keys, snapshot, stable, write
from graft.testing import copy_store, entity, fact, memory_base, run

PEOPLE = [f"p{i}" for i in range(12)]
PROJECTS = [f"j{i}" for i in range(6)]
ROLES = ["eng", "pm", "lead", "ops"]
SLOTS = ["relate/release-reviewer", "relate/triage", "docs/owner", "docs/reviewer"]


# ---------------------------------------------------------------- baselines
def git_text_merge(base, ours, theirs, out):
    copy_store(ours, out)
    ok = True
    for f in ("graph.json", "manifest.json"):
        r = subprocess.run(["git", "merge-file", "-p", f"{ours}/{f}", f"{base}/{f}", f"{theirs}/{f}"],
                           capture_output=True, text=True)
        ok &= r.returncode == 0
        open(f"{out}/{f}", "w").write(r.stdout)
    return ok


def json_merge(base, ours, theirs, out):
    """Strongest non-graph baseline: three-way merge of graph.json elements by internal id."""
    b, o, t = (json.load(open(f"{d}/graph.json")) for d in (base, ours, theirs))
    merged, ok = dict(o), True
    for part in ("nodes", "relationships"):
        eb, eo, et = ({e["id"]: e for e in x[part]} for x in (b, o, t))
        out_part = []
        for i in sorted(set(eb) | set(eo) | set(et)):
            vb, vo, vt = eb.get(i), eo.get(i), et.get(i)
            if vo == vt:
                v = vo
            elif vo == vb:
                v = vt
            elif vt == vb:
                v = vo
            else:
                ok, v = False, vo
            if v is not None:
                out_part.append(v)
        merged[part] = out_part
    copy_store(ours, out)
    json.dump(merged, open(f"{out}/graph.json", "w"))
    mo, mt = (json.load(open(f"{d}/manifest.json")) for d in (ours, theirs))
    for k in ("checkpoint_lsn", "commit_ts"):
        mo[k] = max(mo.get(k, 0), mt.get(k, 0))
    json.dump(mo, open(f"{out}/manifest.json", "w"))
    return ok


def outcome(path, truth):
    try:
        got = canonical(path)
    except Exception:
        return "corrupt"
    return "correct" if got == truth else "wrong"


# ---------------------------------------------------------------- generic suite
def generic_base(rnd):
    st = [("CREATE CONSTRAINT person_name IF NOT EXISTS FOR (p:Person) REQUIRE p.name IS UNIQUE", {}),
          ("CREATE CONSTRAINT project_name IF NOT EXISTS FOR (p:Project) REQUIRE p.name IS UNIQUE", {})]
    st += [("CREATE (:Person {name: $n, role: $r})", {"n": p, "r": rnd.choice(ROLES)}) for p in PEOPLE[:6]]
    st += [("CREATE (:Project {name: $n})", {"n": j}) for j in PROJECTS[:4]]
    for _ in range(6):
        st.append(("MATCH (a:Person {name: $a}), (b:Project {name: $b}) MERGE (a)-[w:WORKS_ON]->(b) ON CREATE SET w.since = $s",
                   {"a": rnd.choice(PEOPLE[:6]), "b": rnd.choice(PROJECTS[:4]), "s": rnd.randint(2020, 2026)}))
    return st


def generic_edits(rnd, k, hot):
    ops = []
    for _ in range(k):
        op = rnd.choice(["set_role", "set_role", "del_person", "add_rel", "del_rel", "set_since", "set_since", "add_person", "recreate"])
        a, b = rnd.choice(hot["people"]), rnd.choice(hot["projects"])
        if op == "add_person":
            ops.append(("MERGE (p:Person {name: $n}) ON CREATE SET p.role = $r", {"n": rnd.choice(PEOPLE[6:]), "r": rnd.choice(ROLES)}))
        elif op == "set_role":
            ops.append(("MATCH (p:Person {name: $n}) SET p.role = $r", {"n": a, "r": rnd.choice(ROLES)}))
        elif op == "del_person":
            ops.append(("MATCH (p:Person {name: $n}) DETACH DELETE p", {"n": a}))
        elif op == "recreate":
            ops += [("MATCH (p:Person {name: $n}) DETACH DELETE p", {"n": a}), ("CREATE (:Person {name: $n, role: $r})", {"n": a, "r": rnd.choice(ROLES)})]
        elif op == "add_rel":
            ops.append(("MATCH (a:Person {name: $a}), (b:Project {name: $b}) MERGE (a)-[w:WORKS_ON]->(b) ON CREATE SET w.since = $s",
                        {"a": a, "b": b, "s": rnd.randint(2020, 2026)}))
        elif op == "del_rel":
            ops.append(("MATCH (:Person {name: $a})-[w:WORKS_ON]->(:Project {name: $b}) DELETE w", {"a": a, "b": b}))
        else:
            ops.append(("MATCH (:Person {name: $a})-[w:WORKS_ON]->(:Project {name: $b}) SET w.since = $s", {"a": a, "b": b, "s": rnd.randint(2020, 2026)}))
    return ops


def changed(base, other):
    return {k for k in set(base) | set(other) if stable(base.get(k)) != stable(other.get(k))}


def generic_suite(n, seed, workdir):
    rnd = random.Random(seed)
    tally = collections.defaultdict(collections.Counter)
    for _ in range(n):
        w = tempfile.mkdtemp(dir=workdir)
        P = lambda name: os.path.join(w, name)
        run(P("base"), generic_base(rnd))
        hot = {"people": rnd.sample(PEOPLE[:6], 3), "projects": rnd.sample(PROJECTS[:4], 2)}
        A, B = generic_edits(rnd, rnd.randint(1, 3), hot), generic_edits(rnd, rnd.randint(1, 3), hot)
        for name, stmts in (("A", A), ("B", B), ("AB", A + B), ("BA", B + A)):
            copy_store(P("base"), P(name))
            run(P(name), stmts)
        g0, ga, gb, gab, gba = (canonical(P(x)) for x in ("base", "A", "B", "AB", "BA"))
        if ga == g0 or gb == g0:
            shutil.rmtree(w)
            continue
        if gab == gba:
            case = "clean"
        else:
            keys = schema_keys(P("base"))
            (bn, br), (an, ar), (tn, tr) = (snapshot(P(x), keys) for x in ("base", "A", "B"))
            sab = {e[0]: e for e in gab[0] + gab[1]}
            sba = {e[0]: e for e in gba[0] + gba[1]}
            disagree = {k for k in set(sab) | set(sba) if sab.get(k) != sba.get(k)}
            both = {str(k) for k in (changed(bn, an) & changed(bn, tn)) | (changed(br, ar) & changed(br, tr))}
            case = "visible conflict" if disagree & both else "invisible conflict"
        tally["_cases"][case] += 1
        for method in ("git text merge", "structural JSON merge", "replay remedy", "Graft"):
            out = P(method.replace(" ", "_"))
            if method == "replay remedy":
                res = "correct" if case == "clean" else "missed"          # replay = sequential application: last writer wins
            elif method == "Graft":
                r = merge(P("base"), P("A"), P("B"))
                if r.conflicts:
                    res = "flagged"
                else:
                    write(out, P("base"), r.nodes, r.rels)
                    res = outcome(out, gab) if case == "clean" else "missed"
            else:
                ok = (git_text_merge if method.startswith("git") else json_merge)(P("base"), P("A"), P("B"), out)
                res = "flagged" if not ok else (outcome(out, gab) if case == "clean" else "missed")
            tally[method][(case, res)] += 1
        shutil.rmtree(w)
    return tally


# ---------------------------------------------------------------- memory suite
def memory_session(rnd, branch, times):
    ops = []
    for i, t in enumerate(times):
        if rnd.random() < 0.15:
            ops.append((t, entity(rnd.choice(["kim", "lin"]))))
            continue
        who, slot = rnd.choice(["ada", "grace", "noor", "lin"]), rnd.choice(SLOTS)
        ts = t.strftime("%Y-%m-%dT%H:%M:%SZ")
        [rnd.random() for _ in range(4)]    # once the embedding; still drawn, so the seeds give the same scenarios
        ops.append((t, fact(f"{branch}-f{i}", f"{branch}-e{i}", branch, ts, slot, [who, slot.split("/")[0]],
                            f"{who.title()} holds {slot}.")))
    return ops


def memory_suite(n, seed, workdir):
    rnd = random.Random(seed)
    tally = collections.defaultdict(collections.Counter)
    model = MODELS["memory"]
    for _ in range(n):
        w = tempfile.mkdtemp(dir=workdir)
        P = lambda name: os.path.join(w, name)
        run(P("base"), memory_base())
        t0 = dt.datetime(2026, 3, 3, tzinfo=dt.timezone.utc)
        times = [t0 + dt.timedelta(minutes=m) for m in rnd.sample(range(1, 27 * 24 * 60), 6)]
        rnd.shuffle(times)
        A = memory_session(rnd, "A", sorted(times[:rnd.randint(1, 3)]))
        B = memory_session(rnd, "B", sorted(times[3:3 + rnd.randint(1, 3)]))
        for name, ops in (("A", A), ("B", B), ("oracle", sorted(A + B, key=lambda x: x[0]))):
            copy_store(P("base"), P(name))
            run(P(name), [o for _, o in ops])
        truth = canonical(P("oracle"))
        slots = lambda ops: {o[1]["f"]["slot"] for _, o in ops if "f" in o[1]}
        case = "same slot written on both branches" if slots(A) & slots(B) else "different slots"
        tally["_cases"][case] += 1
        for method in ("git text merge", "structural JSON merge", "Graft (structure + invariants)", "Graft + memory resolver"):
            out = P(method.replace(" ", "_").replace("+", "p").replace("(", "").replace(")", ""))
            if method.startswith("Graft"):
                r = merge(P("base"), P("A"), P("B"), resolver=model.resolver if "resolver" in method else None)
                if r.conflicts:
                    res = "flagged"
                else:
                    write(out, P("base"), r.nodes, r.rels)
                    res = "flagged" if check(out, model.invariants) else outcome(out, truth)
            else:
                ok = (git_text_merge if method.startswith("git") else json_merge)(P("base"), P("A"), P("B"), out)
                res = "flagged" if not ok else outcome(out, truth)
            tally[method][(case, res)] += 1
        shutil.rmtree(w)
    return tally


# ---------------------------------------------------------------- report
def table(title, tally, cases, columns):
    lines = [f"### {title}", "", "Cases: " + ", ".join(f"{c} **{tally['_cases'][c]}**" for c in cases), "",
             "| Method | " + " | ".join(h for h, _ in columns) + " |", "|---" * (len(columns) + 1) + "|"]
    for method, counts in tally.items():
        if method == "_cases":
            continue
        lines.append(f"| {method} | " + " | ".join(str(sum(counts[k] for k in keys)) for _, keys in columns) + " |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--generic", type=int, default=400)
    ap.add_argument("--memory", type=int, default=150)
    ap.add_argument("--seeds", default="7,11")
    ap.add_argument("--memory-seed", type=int, default=202)
    ap.add_argument("--out", default="bench/RESULTS.md")
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix="graft-bench-")
    parts = ["# Benchmark results", "",
             f"Generated by `python bench/run.py` ({dt.date.today()}). Method and ground truth: see the docstring of bench/run.py.", ""]
    for seed in [int(s) for s in a.seeds.split(",")] if a.generic else []:
        t = generic_suite(a.generic, seed, work)
        parts.append(table(f"Generic graph, seed {seed} ({a.generic} scenarios; those where a branch changed nothing are skipped)", t,
                           ["clean", "visible conflict", "invisible conflict"], [
            ("clean: correct", [("clean", "correct")]),
            ("clean: flagged (false alarm)", [("clean", "flagged")]),
            ("clean: wrong or corrupt", [("clean", "wrong"), ("clean", "corrupt")]),
            ("visible conflict: flagged", [("visible conflict", "flagged")]),
            ("visible conflict: silently merged", [("visible conflict", "missed")]),
            ("invisible conflict: flagged", [("invisible conflict", "flagged")])]))
    if a.memory:
        t = memory_suite(a.memory, a.memory_seed, work)
        cases = ["same slot written on both branches", "different slots"]
        parts.append(table(f"Agent memory (Relate's official model), seed {a.memory_seed} ({a.memory} scenarios)", t, cases, [
            ("equals chronological truth", [(c, "correct") for c in cases]),
            ("flagged (safe)", [(c, "flagged") for c in cases]),
            ("silently wrong", [(c, "wrong") for c in cases]),
            ("corrupt", [(c, "corrupt") for c in cases])]))
    shutil.rmtree(work, ignore_errors=True)
    open(a.out, "w").write("\n".join(parts))
    print("\n".join(parts))


if __name__ == "__main__":
    main()
