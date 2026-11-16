"""Wrong or unusual input, through each real interface: a clear message, never a traceback, never a silent no-op."""
import json
import subprocess
import sys

import pytest

import graft
from graft.testing import copy_store, memory_base, run
from test_agents import conflicted
from test_git import ADA, LIN, graft as cli, sh


@pytest.fixture
def stores(tmp_path):
    b, o, t = (str(tmp_path / n) for n in ("base", "ours", "theirs"))
    run(b, memory_base())
    copy_store(b, o)
    copy_store(b, t)
    run(o, [ADA])
    run(t, [LIN])
    (tmp_path / "empty").mkdir()
    return tmp_path, b, o, t


def clear(r, says):
    out = r.stdout + r.stderr
    assert r.returncode == 1 and "Traceback" not in out, out[-400:]
    assert says in out, out[-400:]


@pytest.mark.parametrize("args, bad", [
    (["merge", "{missing}", "{o}", "{t}", "-o", "{tmp}/m"], "{missing}"),
    (["merge", "{empty}", "{o}", "{t}", "-o", "{tmp}/m"], "{empty}"),
    (["check", "{missing}"], "{missing}"),
    (["check", "{empty}"], "{empty}"),
    (["view", "{missing}", "{o}", "{t}", "-o", "{tmp}/v"], "{missing}"),
])
def test_a_path_that_is_not_a_store_is_named(stores, args, bad):
    tmp, b, o, t = stores
    fill = lambda s: s.format(missing=f"{tmp}/nope", empty=f"{tmp}/empty", o=o, t=t, tmp=tmp)
    clear(cli(*map(fill, args), cwd=tmp), f"not a Relate store: {fill(bad)}")


def test_merge_never_writes_into_an_existing_store(stores):
    tmp, b, o, t = stores
    copy_store(b, f"{tmp}/existing")
    clear(cli("merge", b, o, t, "-o", f"{tmp}/existing", cwd=tmp), "already exists")
    result = graft.merge(b, o, t)
    with pytest.raises(FileExistsError, match="already exists"):
        graft.write(f"{tmp}/existing", [b, o, t], result.nodes, result.rels)


@pytest.mark.parametrize("choose, says", [("abc", "--choose takes ID=CHOICE"),
                                          ("0000000000=ours", "no open conflict 0000000000"),
                                          ("{id}=both", "choice must be one of")])
def test_resolve_rejects_a_bad_choose(tmp_path, choose, says):
    repo = conflicted(tmp_path)
    cid = json.loads(cli("status", cwd=repo).stdout)["stores"][0]["conflicts"][0]["id"] if "{id}" in choose else ""
    if not cid:
        cli("resolve", "memory", cwd=repo)
        cid = json.loads(cli("status", cwd=repo).stdout)["stores"][0]["conflicts"][0]["id"]
    clear(cli("resolve", "memory", "--choose", choose.format(id=cid), cwd=repo), says)


def test_resolve_and_install_name_a_path_that_is_not_a_store(tmp_path):
    repo = conflicted(tmp_path)
    clear(cli("resolve", "nostore", cwd=repo), "not a Relate store: nostore")
    clear(cli("install", "nostore", cwd=repo), "not a Relate store: nostore")


def test_hook_stays_silent_in_a_directory_that_is_gone(tmp_path):
    payload = json.dumps({"cwd": str(tmp_path / "gone"), "hook_event_name": "PostToolUse"})
    r = subprocess.run([sys.executable, "-m", "graft.cli", "hook"], input=payload, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == "", r.stderr


def test_mcp_status_outside_a_repository_is_clear(tmp_path, monkeypatch):
    from test_agents import mcp_call
    monkeypatch.setenv("GRAFT_REPO", str(tmp_path))
    _, err = mcp_call("graft_status")
    assert err and "not a git repository" in err, err
