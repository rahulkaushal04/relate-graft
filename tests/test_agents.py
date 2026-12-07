"""The agent-facing pieces: decisions, explain, the Claude Code hook, setup-claude and the MCP server."""
import json
import os
import subprocess
import sys

import anyio
import pytest

from graft.store import open_store
from graft.testing import fact, run
from test_git import ADA, LIN, NOOR, graft, sh, store_name, two_branch_repo


def renamed(name, fact_id, at, session):
    """A branch that renames ada and records the episode it learned the new name from."""
    return [("MATCH (e:Entity {key: 'ada'}) SET e.name = $n", {"n": name}),
            fact(fact_id, fact_id.replace("f", "e"), session, at, "people/ada/name", ["ada"], f"Ada goes by {name}")]


def conflicted(tmp_path):
    repo = two_branch_repo(tmp_path, "json", renamed("Ada L.", "a-f9", "2026-03-10T09:00:00Z", "A"),
                           renamed("Ada Lovelace", "b-f9", "2026-03-14T09:00:00Z", "B"))
    sh("git merge --no-edit agent-b", repo, check=False)
    return repo


def name_in(store):
    c = open_store(store)
    try:
        return c.execute("MATCH (e:Entity {key: 'ada'}) RETURN e.name AS n").fetchall()[0]["n"]
    finally:
        c.close()


def test_explain_shows_each_branchs_evidence(tmp_path):
    repo = conflicted(tmp_path)
    assert graft("resolve", "memory", cwd=repo).returncode == 1
    (c,) = json.loads(graft("status", cwd=repo).stdout)["stores"][0]["conflicts"]
    assert c["values"] == {"base": "Ada", "ours": "Ada L.", "theirs": "Ada Lovelace"}
    ev = json.loads(graft("explain", c["id"], cwd=repo).stdout)["evidence_added_since_base"]
    texts = {side: {n["properties"].get("text") for n in ev[side]} for side in ev}
    assert "Ada goes by Ada L." in texts["ours"] and "Ada goes by Ada Lovelace" in texts["theirs"]
    assert "Ada goes by Ada Lovelace" not in texts["ours"]


def test_decision_resolves_and_survives_clone(tmp_path):
    repo = conflicted(tmp_path)
    graft("resolve", "memory", cwd=repo)
    cid = json.loads(graft("status", cwd=repo).stdout)["stores"][0]["conflicts"][0]["id"]
    r = graft("resolve", "memory", "--choose", f"{cid}=theirs", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    sh("git commit -qm merge --no-edit", repo)
    sh(f"git clone -q {repo} {tmp_path}/clone", tmp_path)
    assert name_in(str(tmp_path / "clone" / "memory")) == "Ada Lovelace"
    assert graft("check", str(tmp_path / "clone" / "memory"), cwd=tmp_path).returncode == 0


def hook(repo, event="PostToolUseFailure"):
    payload = {"hook_event_name": event, "cwd": str(repo), "tool_name": "Bash",
               "tool_input": {"command": "git merge agent-b"}}
    return subprocess.run([sys.executable, "-m", "graft.cli", "hook"], input=json.dumps(payload),
                          capture_output=True, text=True)


def test_hook_merges_clean_stores_and_reports_conflicts(tmp_path):
    (tmp_path / "clean").mkdir()
    clean = two_branch_repo(tmp_path / "clean", "json", [ADA], [LIN, NOOR])
    assert sh("git merge --no-edit agent-b", clean, check=False).returncode != 0
    ctx = json.loads(hook(clean).stdout)["hookSpecificOutput"]
    assert "merged the Relate store memory" in ctx["additionalContext"]
    assert sh("git diff --name-only --diff-filter=U", clean).stdout == ""     # staged: ready to commit

    repo = conflicted(tmp_path)
    out = hook(repo)
    assert out.returncode == 0, out.stderr
    ctx = json.loads(out.stdout)["hookSpecificOutput"]
    assert ctx["hookEventName"] == "PostToolUseFailure"
    assert "NOT merged" in ctx["additionalContext"] and "graft_resolve" in ctx["additionalContext"]

    sh("git merge --abort", repo)
    assert hook(repo).stdout == ""                     # no merge in progress: silent
    assert hook(tmp_path).stdout == ""                 # not a git repository: silent


def test_setup_claude_keeps_existing_config(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    sh("git init -q", repo)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}))
    (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}))
    env = {**os.environ, "PATH": f"{os.path.dirname(sys.executable)}{os.pathsep}{os.environ['PATH']}"}
    for _ in range(2):                                 # idempotent
        assert subprocess.run([sys.executable, "-m", "graft.cli", "setup-claude"], cwd=repo, env=env).returncode == 0
    settings = json.loads((repo / ".claude" / "settings.json").read_text())
    assert settings["permissions"] == {"allow": ["Bash(ls)"]}
    for event in ("PostToolUse", "PostToolUseFailure"):
        assert len(settings["hooks"][event]) == 1 and settings["hooks"][event][0]["matcher"] == "Bash"
        assert settings["hooks"][event][0]["hooks"][0]["command"] == "graft hook"      # portable: no machine path
    servers = json.loads((repo / ".mcp.json").read_text())["mcpServers"]
    assert set(servers) == {"other", "graft"} and servers["graft"] == {"command": "graft", "args": ["mcp"]}
    assert (repo / ".claude" / "skills" / "graft" / "SKILL.md").exists()


def test_mcp_tools_resolve_a_conflict(tmp_path, monkeypatch):
    from graft.agents import mcp_server
    repo = conflicted(tmp_path)
    monkeypatch.setenv("GRAFT_REPO", str(repo))
    status = mcp_server.graft_status()
    (c,) = status["stores"][0]["conflicts"]
    assert mcp_server.graft_explain(c["id"])["evidence_added_since_base"]["theirs"]

    async def call():
        return await mcp_server.server.call_tool("graft_resolve", {"conflict_id": c["id"], "choice": "ours"})
    anyio.run(call)                                    # through the MCP layer, as an agent would call it
    assert name_in(str(repo / "memory")) == "Ada L."
    assert sh("git diff --name-only --diff-filter=U", repo).stdout == ""
    assert mcp_server.graft_status()["stores"] == []


def test_status_forgets_an_aborted_merge(tmp_path):
    """After `git merge --abort` and a different merge, status must describe the new merge, not the old one."""
    repo = conflicted(tmp_path)
    graft("resolve", "memory", cwd=repo)                                 # records the conflict on ada.name
    sh("git merge --abort", repo)
    sh("git checkout -q -b agent-e main", repo)
    run(str(repo / "memory"), [ADA])
    sh("git add -A && git commit -qm e && git checkout -q agent-a", repo)
    sh("git merge --no-edit agent-e", repo, check=False)
    stores = json.loads(graft("status", cwd=repo).stdout)["stores"]
    assert all(not s.get("conflicts") for s in stores), stores


def mcp_call(tool, **args):
    """Call a tool through the MCP layer, as an agent's client would; returns (result, error text)."""
    from graft.agents import mcp_server

    async def call():
        return await mcp_server.server.call_tool(tool, args)
    try:
        return anyio.run(call), None
    except Exception as e:                             # the MCP layer reports a tool's error to the client
        return None, str(e)


def test_mcp_tools_during_a_rebase(tmp_path, monkeypatch):
    from graft.agents import mcp_server
    repo = two_branch_repo(tmp_path, "json", renamed("Ada L.", "a-f9", "2026-03-10T09:00:00Z", "A"),
                           renamed("Ada Lovelace", "b-f9", "2026-03-14T09:00:00Z", "B"))
    assert sh("git checkout -q agent-b && git rebase agent-a", repo, check=False).returncode != 0
    monkeypatch.setenv("GRAFT_REPO", str(repo))
    status = mcp_server.graft_status()
    assert status["merge_in_progress"]
    (c,) = status["stores"][0]["conflicts"]
    assert c["values"]["theirs"] == "Ada Lovelace"                    # in a rebase, theirs is the replayed commit
    out = mcp_server.graft_resolve(c["id"], "theirs")
    assert out["merged"] and out["next"] == "git rebase --continue"
    sh("GIT_EDITOR=true git rebase --continue", repo)
    assert name_in(str(repo / "memory")) == "Ada Lovelace" and mcp_server.graft_status()["stores"] == []


def test_mcp_settles_a_same_question_conflict(tmp_path, monkeypatch):
    from graft.agents import mcp_server
    repo = two_branch_repo(
        tmp_path, "json",
        [fact("a-f9", "a-e9", "A", "2026-03-10T09:00:00Z", "relate/release-reviewer", ["ada", "relate"],
              "Ada reviews each relate release.")],
        [fact("b-f9", "b-e9", "B", "2026-03-12T09:00:00Z", "release/approver", ["lin", "relate"],
              "Lin approves relate releases.", meaning="relate/release-reviewer")])
    sh("git merge --no-edit agent-b", repo, check=False)
    monkeypatch.setenv("GRAFT_REPO", str(repo))
    (c,) = mcp_server.graft_status()["stores"][0]["conflicts"]
    assert c["kind"] == "same question" and c["choices"] == ["same", "different"]
    ex = mcp_server.graft_explain(c["id"])
    assert ex["values"]["ours"] == "Ada reviews each relate release." and ex["values"]["theirs"] == "Lin approves relate releases."
    episodes = {side: {n["properties"]["id"] for n in ev if "Episode" in n["labels"]}
                for side, ev in ex["evidence_added_since_base"].items()}
    assert episodes == {"ours": {"a-e9"}, "theirs": {"b-e9"}}            # each fact's own episode, as evidence
    result, err = mcp_call("graft_resolve", conflict_id=c["id"], choice="same")
    assert err is None
    sh("git commit -qm merge --no-edit", repo)
    current = open_store(str(repo / "memory"))
    try:
        rows = current.execute("MATCH (f:Fact) WHERE f.closedAt IS NULL AND f.text CONTAINS 'releases' RETURN f.text AS t").fetchall()
    finally:
        current.close()
    assert [r["t"] for r in rows] == ["Lin approves relate releases."]


def test_mcp_errors_are_clear(tmp_path, monkeypatch):
    repo = conflicted(tmp_path)
    monkeypatch.setenv("GRAFT_REPO", str(repo))
    from graft.agents import mcp_server
    (c,) = mcp_server.graft_status()["stores"][0]["conflicts"]
    _, err = mcp_call("graft_resolve", conflict_id=c["id"], choice="both")
    assert err and "choice must be one of" in err and "ours" in err, err
    _, err = mcp_call("graft_explain", conflict_id="0000000000")
    assert err and "no open conflict 0000000000" in err, err
    _, err = mcp_call("graft_resolve", conflict_id="0000000000", choice="ours")
    assert err and "no open conflict" in err, err


def test_leftover_state_never_touches_a_store_git_did_not_flag(tmp_path):
    """State left by an aborted merge must not make a later, unrelated merge rewrite and stage the store."""
    repo = conflicted(tmp_path)
    graft("resolve", "memory", cwd=repo)                                 # leaves .git/graft/memory/ with a report
    sh("git merge --abort", repo)
    (repo / "notes.txt").write_text("a\n")
    sh("git add -A && git commit -qm a && git checkout -q -b other HEAD~1", repo)
    (repo / "notes.txt").write_text("b\n")
    sh("git add -A && git commit -qm b", repo)
    sh("git merge --no-edit agent-a", repo, check=False)                 # conflicts in notes.txt only
    assert json.loads(graft("status", cwd=repo).stdout)["stores"] == []
    assert "memory" not in sh("git diff --cached --name-only", repo).stdout


@pytest.mark.parametrize("codec", ["json", "markdown", "parquet", "rl"])
def test_mcp_finds_explains_and_resolves_in_every_store_format(tmp_path, monkeypatch, codec):
    """One long-lived MCP server process: status, explain and resolve, with no store named by the agent."""
    from graft.agents import mcp_server
    repo = two_branch_repo(tmp_path, codec, renamed("Ada L.", "a-f9", "2026-03-10T09:00:00Z", "A"),
                           renamed("Ada Lovelace", "b-f9", "2026-03-14T09:00:00Z", "B"))
    sh("git merge --no-edit agent-b", repo, check=False)
    monkeypatch.delenv("RELATE_SNAPSHOT_FORMAT", raising=False)          # a fresh server process sets nothing
    monkeypatch.setenv("GRAFT_REPO", str(repo))
    ((store,),) = [[s["store"] for s in mcp_server.graft_status()["stores"]]]
    assert store == store_name(codec)
    (c,) = mcp_server.graft_status()["stores"][0]["conflicts"]
    assert mcp_server.graft_explain(c["id"])["evidence_added_since_base"]["theirs"]
    assert mcp_server.graft_resolve(c["id"], "theirs")["merged"]
    assert name_in(str(repo / store)) == "Ada Lovelace"
