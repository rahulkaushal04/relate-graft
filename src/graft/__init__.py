"""Graft: semantic three-way merge for Relate graph stores.

    from graft import detect, merge, write, check

    model = detect(base)                                   # Relate's agent-memory model, or generic
    result = merge(base, ours, theirs, resolver=model.resolver)
    if not result.conflicts:
        write(out, [base, ours, theirs], result.nodes, result.rels)
        check(out, model.invariants)                       # {} when every rule holds

Integrations live in subpackages: graft.git (merges inside git), graft.agents (Claude Code hook, MCP server),
graft.viewer (the merge viewer).
"""
from .invariants import check
from .merge import Conflict, MergeResult, describe, merge
from .models import MODELS, Model, detect
from .store import write

__version__ = "0.1.0"
__all__ = ["merge", "write", "check", "detect", "describe", "MODELS", "Model", "Conflict", "MergeResult", "__version__"]
