"""Dependabot pull requests read for the weekly «waiting for you» list: what a
PR bumps, whether the major version moves (auto-merge will not take it), and
whether GitHub's Dependabot app opened it at all. The titles and texts come
from a public repository where anyone may open a PR, so every pattern here
runs in linear time on hostile input."""

from __future__ import annotations

import re

DEPENDABOT_LOGIN = "dependabot[bot]"

# The first number is possessive (\d++): the tail after it is \S*, which takes
# digits too, so a plain \d+ retried every split of a long run of digits — a
# second per 20 000 of them.
_BUMP = re.compile(r"bump (\S+) from (\d++)(\S*) to (\d+)(\S*)", re.I)
# A group PR («Bump the python-deps group with 2 updates») names each update
# in its text: «Updates `aiogram` from 3.31.0 to 4.0.0».
_UPDATES = re.compile(r"Updates `([^`]+)` from (\d++)(\S*) to (\d+)(\S*)")
_MAJOR_MARK = re.compile(r"update-type:\s*version-update:semver-major")
# A new build of the same base image: the tag stays, the digest moves —
# «Bump python from `9aaa474` to `22eafb3`», with the commit prefix and the
# directory Dependabot may add («build(deps): … in /docker») and nothing else:
# a title that says more is not only a digest.
_DIGEST_BUMP = re.compile(r"(?:[\w()!-]++: )?bump (\S+) from `([0-9a-f]{7,64})` to `([0-9a-f]{7,64})`"
                          r"(?: in /\S*)?", re.I)


def is_dependabot(author: object) -> bool:
    """The PR was opened by GitHub's Dependabot app itself: «dependabot[bot]»
    cannot be registered by a person (no brackets in a login), while
    «dependabot-preview» can; GitHub marks the app's account as «Bot»."""
    return isinstance(author, dict) and author.get("login") == DEPENDABOT_LOGIN and author.get("type") == "Bot"


def is_digest_bump(title: str) -> bool:
    """Only the base image's digest changed (same tag, same Python minor)."""
    return bool(_DIGEST_BUMP.fullmatch(title.strip()))


def bumps(title: str, body: str = "") -> list[tuple[str, str, str, bool]]:
    """[(name, old, new, major)] from a Dependabot title and its text."""
    found = [(m.group(1), m.group(2) + m.group(3), m.group(4) + m.group(5), m.group(2) != m.group(4))
             for m in (*_BUMP.finditer(title), *_UPDATES.finditer(body or ""))]
    return list(dict.fromkeys(found))


def is_major_bump(title: str, body: str = "") -> bool:
    """«Bump aiogram from 3.31.0 to 4.0.0», or a group PR with such an update
    inside → the major version changed."""
    return any(b[3] for b in bumps(title, body)) or bool(_MAJOR_MARK.search(body or ""))


def short_bump(title: str, body: str = "") -> str:
    """«aiogram 3.31.0→4.0.0»; a group PR lists its updates, majors first."""
    found = sorted(bumps(title, body), key=lambda b: not b[3])
    if not found and (m := _DIGEST_BUMP.fullmatch(title.strip())):
        return f"{m.group(1)} {m.group(2)[:7]}→{m.group(3)[:7]}"
    if not found:
        return title[:60]
    return ", ".join(f"{name} {old}→{new}" for name, old, new, _ in found[:2]) + ("…" if len(found) > 2 else "")
