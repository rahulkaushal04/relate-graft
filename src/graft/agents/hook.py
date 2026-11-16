"""Claude Code hook: after any Bash call, merge conflicted Relate stores and tell the agent what happened.

Registered on both PostToolUse and PostToolUseFailure (a conflicted `git merge` exits non-zero, which Claude Code
reports as a failed tool call). It reads the hook JSON from stdin, does nothing unless a git merge, rebase or
cherry-pick is in progress
with a conflicted Relate store, and answers through hookSpecificOutput.additionalContext.
"""
from __future__ import annotations

import json
import subprocess
import sys

from ..git import status


def summarize(outcomes: list[dict]) -> str:
    lines = []
    for o in outcomes:
        if o.get("merged"):
            lines.append(f"graft merged the Relate store {o['store']} ({o['model']} model, {o['nodes']} nodes, "
                         f"{o['relationships']} relationships) and staged it. Run `{o['next']}` to finish.")
            lines += [f"  {n}." for n in o["notes"]]
        else:
            lines.append(f"graft: Relate store {o['store']} NOT merged automatically: "
                         f"{len(o['conflicts'])} conflict(s), {len(o['invariant_violations'])} invariant violation(s).")
            for c in o["conflicts"]:
                what = (f"{c['values']['ours']!r} and {c['values']['theirs']!r} answer the same question in two slots"
                        if c["kind"] == "same question" else f"{c['kind']} on {c['element']} {c['detail']}")
                lines.append(f"  - conflict {c['id']}: {what} (choices: {', '.join(c['choices']) or 'none: fix the schema'})")
            lines.append("  Use the graft MCP tools: graft_explain(conflict_id) shows each side's value and the evidence "
                         "each branch added (for example the episodes behind a fact); graft_resolve(conflict_id, choice) "
                         "records a decision and re-runs the merge. Do not edit the store's files by hand.")
    return "\n".join(lines)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    cwd = payload.get("cwd") or "."
    try:
        outcomes = status(cwd)["stores"]              # reuses a merge's saved report, so `ls` does not re-merge
    except (subprocess.CalledProcessError, OSError):
        return 0                                    # not a git repository, a directory that is gone, nothing to merge
    if not outcomes:
        return 0
    event = payload.get("hook_event_name", "PostToolUse")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": summarize(outcomes)}}))
    return 0
