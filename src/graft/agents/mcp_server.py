"""MCP server: lets an agent finish a merge of Relate memory it cannot merge automatically.

  graft_status()                         is a merge in progress, and which conflicts are open
  graft_explain(conflict_id)             each side's value, and the evidence each branch added around the element
  graft_resolve(conflict_id, choice)     record a decision and re-run the merge

Run with: graft mcp   (stdio). Requires the `mcp` extra: pip install 'relate-graft[mcp]'.
"""
from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ..git import session_for, status

INSTRUCTIONS = """Graft merges Relate graph stores (for example an agent's memory kept in git) during a git merge, rebase or
cherry-pick.
When a merge leaves conflicts, call graft_status to list them, graft_explain to see each side's value and the evidence
each branch added (such as the episodes a fact came FROM), then graft_resolve with one of the conflict's choices.
Prefer the side backed by more recent or more authoritative evidence, and say why. Never edit store files by hand."""

server = MCPServer("graft", instructions=INSTRUCTIONS)


def _repo() -> str:
    return os.environ.get("GRAFT_REPO", os.getcwd())


@contextmanager
def _errors_for_the_agent():
    """Expected failures reach the agent as their message (a ToolError); anything else stays an unexpected error."""
    try:
        yield
    except (ValueError, RuntimeError) as e:
        raise ToolError(str(e)) from None
    except subprocess.CalledProcessError as e:
        raise ToolError(((e.stderr or "").strip().splitlines() or ["git failed"])[-1]) from None


@server.tool()
def graft_status() -> dict:
    """Whether a git merge, rebase or cherry-pick is in progress, and for each Relate store: merged, or its open
    conflicts."""
    with _errors_for_the_agent():
        return status(_repo())


@server.tool()
def graft_explain(conflict_id: str) -> dict:
    """One conflict in detail: base, ours and theirs values, plus the neighbours each branch added since the base."""
    with _errors_for_the_agent():
        return session_for(conflict_id, _repo()).explain(conflict_id)


@server.tool()
def graft_resolve(conflict_id: str, choice: str) -> dict:
    """Record a decision and re-run the merge. The choice is one of the conflict's `choices`: 'ours' or 'theirs';
    'same' or 'different' for two facts that may answer the same question; 'keep' or 'drop' for an edge to a
    replaced node. If no conflicts remain, the merged store is written and staged; then run the command in `next`."""
    with _errors_for_the_agent():
        s = session_for(conflict_id, _repo())
        allowed = next(c["choices"] for c in s.report()["conflicts"] if c["id"] == conflict_id)
        if choice not in allowed:
            raise ValueError(f"choice must be one of {allowed}")
        s.decide(conflict_id, choice)
        return s.run()


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
