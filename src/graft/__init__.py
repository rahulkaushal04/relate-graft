"""Graft: semantic three-way merge for Relate graph stores."""
from .merge import Conflict, MergeResult, merge

__version__ = "0.1.0"
__all__ = ["merge", "Conflict", "MergeResult"]
