"""Graft in git: merge Relate stores while a git merge, rebase or cherry-pick waits on conflicts.

State lives in .git/graft/<store>/ and is never committed (see session.py).
"""
from .ops import install, open_sessions, resolve, session_for, status
from .session import Session, merge_in_progress, operation

__all__ = ["install", "open_sessions", "resolve", "session_for", "status", "Session", "merge_in_progress", "operation"]
