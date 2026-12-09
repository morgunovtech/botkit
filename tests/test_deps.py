"""Dependabot pull requests: what they bump and who opened them."""

import time

from botkit.deps import bumps, is_dependabot, is_digest_bump, is_major_bump, short_bump


def test_single_bumps():
    assert is_major_bump("Bump aiogram from 3.31.0 to 4.0.0")
    assert not is_major_bump("Bump aiohttp from 3.14.2 to 3.14.3")
    assert short_bump("Bump aiogram from 3.31.0 to 4.0.0") == "aiogram 3.31.0→4.0.0"
    assert short_bump("Something else entirely") == "Something else entirely"


def test_a_group_pr_is_read_from_its_text():
    body = "Updates `aiohttp` from 3.14.2 to 3.14.3\nUpdates `aiogram` from 3.31.0 to 4.0.0\nUpdates `x` from 1 to 2"
    title = "Bump the pip group with 3 updates"
    assert is_major_bump(title, body) and not is_major_bump(title)
    assert short_bump(title, body) == "aiogram 3.31.0→4.0.0, x 1→2…"
    assert len(bumps(title, body + "\n" + body)) == 3
    assert is_major_bump(title, "update-type: version-update:semver-major")


def test_a_new_build_of_the_same_base_image():
    assert is_digest_bump("Bump python from `9aaa474` to `22eafb3`")
    assert not is_major_bump("Bump python from `9aaa474` to `22eafb3`")
    assert not is_digest_bump("Bump python from 3.14-slim-trixie to 3.15-slim-trixie")
    assert short_bump("Bump python from `9aaa474abc` to `22eafb3def`") == "python 9aaa474→22eafb3"
    prefixed = "build(deps): bump python from `9aaa474` to `22eafb3` in /docker"
    assert is_digest_bump(prefixed) and short_bump(prefixed) == "python 9aaa474→22eafb3"
    assert not is_digest_bump("Bump python from `9aaa474` to `22eafb3` and something else")


def test_a_long_run_of_digits_does_not_stall_the_parser():
    assert not is_digest_bump("a" * 50_000 + ": bump x") and not is_digest_bump("bump " * 20_000)
    hostile = "bump x from " + "1" * 50_000 + "a to"
    started = time.monotonic()
    assert not is_major_bump(hostile, "Updates `x` from " + "2" * 50_000 + "b to")
    assert time.monotonic() - started < 1


def test_only_the_dependabot_app_is_dependabot():
    assert is_dependabot({"login": "dependabot[bot]", "type": "Bot"})
    for author in ({"login": "dependabot[bot]", "type": "User"}, {"login": "dependabot-preview", "type": "Bot"},
                   {"login": "dependabotx"}, None, "dependabot[bot]"):
        assert not is_dependabot(author)
