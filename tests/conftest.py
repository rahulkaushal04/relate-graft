import os

import pytest

from graft.testing import copy_store, run


@pytest.fixture
def stores(tmp_path):
    """Build base, then 'ours' and 'theirs' by applying statements to copies of base."""
    def make(base_stmts, ours_stmts, theirs_stmts, codec="json"):
        p = {name: str(tmp_path / name) for name in ("base", "ours", "theirs", "out", "ab", "ba")}
        run(p["base"], base_stmts, codec)
        for name, stmts in (("ours", ours_stmts), ("theirs", theirs_stmts)):
            copy_store(p["base"], p[name])
            run(p[name], stmts, codec)
        return p
    return make


@pytest.fixture(autouse=True)
def _restore_codec_env():
    before = os.environ.get("RELATE_SNAPSHOT_FORMAT")
    yield
    if before is None:
        os.environ.pop("RELATE_SNAPSHOT_FORMAT", None)
    else:
        os.environ["RELATE_SNAPSHOT_FORMAT"] = before
