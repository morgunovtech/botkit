"""Logical lines: code counts, blank lines, comments and docstrings do not."""

import pytest

from botkit import loc

SOURCE = '''"""Module docstring,
two lines."""

import os  # a comment after code still counts as code


def f(x):
    """A docstring."""
    # a comment
    text = """a string
    over two lines"""
    return os.sep + text + x
'''


def test_logical_lines():
    assert loc.logical_lines(SOURCE) == 5


def test_groups_budget_and_the_exit_code(tmp_path, monkeypatch, capsys):
    (tmp_path / "app" / "locales").mkdir(parents=True)
    (tmp_path / "app" / "main.py").write_text("a = 1\nb = 2\n")
    (tmp_path / "app" / "locales" / "en.py").write_text("S = {}\n")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.loc.paths]\ncode = ["app"]\nlocales = ["app/locales"]\n[tool.loc.budget]\ncode = 1\nlocales = 1\n'
    )
    monkeypatch.setattr(loc, "ROOT", tmp_path)
    assert loc.main([]) == 0 and loc.main(["--check"]) == 1
    assert "code          2 / 1      OVER" in capsys.readouterr().out
    (tmp_path / "pyproject.toml").write_text(
        '[tool.loc.paths]\ncode = ["app"]\nlocales = ["app/locales"]\n[tool.loc.budget]\ncode = 2\nlocales = 1\n'
    )
    assert loc.main(["--check"]) == 0
    (tmp_path / "pyproject.toml").write_text('[tool.loc.paths]\ncode = ["ap"]\n[tool.loc.budget]\ncode = 9\n')
    with pytest.raises(SystemExit, match="no such path — ap"):
        loc.main(["--check"])
