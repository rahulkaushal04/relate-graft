"""The public API, used exactly as the README's example shows it."""
import re
from pathlib import Path

import graft


def test_readme_example_prints_what_the_readme_shows(tmp_path, monkeypatch, capsys):
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    code = re.search(r"```python\n(.*?)```", readme, re.S).group(1)
    expected = [line[3:] for line in code.splitlines() if line.startswith("#> ")]
    monkeypatch.chdir(tmp_path)                       # the example writes its stores in the current folder
    exec(compile(code, "README.md", "exec"), {})
    assert capsys.readouterr().out.splitlines() == expected


def test_public_names():
    assert set(graft.__all__) == {"merge", "write", "check", "detect", "describe", "MODELS", "Model", "Conflict",
                                  "MergeResult", "__version__"}
    for name in graft.__all__:
        assert hasattr(graft, name)
