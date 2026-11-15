"""`graft setup-claude`: wire Graft into Claude Code for this repository.

Writes (merging with what is already there):
  .claude/settings.json          PostToolUse and PostToolUseFailure hooks on Bash -> graft hook
  .mcp.json                      the graft MCP server (project scope)
  .claude/skills/graft/SKILL.md  when and how to use it
"""
from __future__ import annotations

import json
import os
import sys

from .session import git

SKILL = """---
name: graft
description: Merge Relate graph stores (agent memory kept in git) during a git merge. Use when a git merge, pull or
  rebase reports a conflict in a Relate store directory, or when the graft hook reports open conflicts.
---

# Merging Relate memory with Graft

A Relate store is a directory (graph.json or graph notes, manifest, WAL). git cannot merge it as text; Graft merges it
as a graph. A hook runs Graft after every Bash call while a merge is in progress.

1. If the hook says the store was merged and staged: review `git diff --cached`, then commit.
2. If it reports conflicts: call `graft_status`, then `graft_explain(conflict_id)` for each one. Compare the values
   and the evidence each branch added (episodes, provenance). Choose the side backed by more recent or more
   authoritative evidence and explain the choice to the user.
3. Call `graft_resolve(conflict_id, choice)`. When no conflicts remain, the store is staged: commit.
4. Never edit the store's files by hand, and never `git checkout --ours/--theirs` a store directory.
"""


def _merge_json(path: str, update) -> None:
    data = json.load(open(path)) if os.path.exists(path) else {}
    update(data)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def setup(repo: str = ".") -> list[str]:
    root = git("rev-parse", "--show-toplevel", cwd=repo)
    command = f"{sys.executable} -m graft.cli hook"

    def hooks(settings):
        h = settings.setdefault("hooks", {})
        for event in ("PostToolUse", "PostToolUseFailure"):
            entries = h.setdefault(event, [])
            if not any(any(x.get("command") == command for x in e.get("hooks", [])) for e in entries):
                entries.append({"matcher": "Bash", "hooks": [{"type": "command", "command": command}]})

    def mcp(config):
        config.setdefault("mcpServers", {})["graft"] = {"command": sys.executable, "args": ["-m", "graft.mcp_server"]}

    _merge_json(os.path.join(root, ".claude", "settings.json"), hooks)
    _merge_json(os.path.join(root, ".mcp.json"), mcp)
    skill = os.path.join(root, ".claude", "skills", "graft", "SKILL.md")
    os.makedirs(os.path.dirname(skill), exist_ok=True)
    open(skill, "w").write(SKILL)
    return [".claude/settings.json", ".mcp.json", ".claude/skills/graft/SKILL.md"]
