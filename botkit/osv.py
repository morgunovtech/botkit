"""Known vulnerabilities (OSV) in the packages a bot runs on: the question
and the answer. The request is the bot's: this package opens no connection."""

from __future__ import annotations

import re
from importlib import metadata

URL = "https://api.osv.dev/v1/querybatch"


INSTALLERS = {"pip", "setuptools", "wheel"}       # not what the bot runs on


def installed_versions() -> dict[str, str]:
    """Every installed distribution, name (as PEP 503 writes it) → version,
    transitive ones too: the image holds exactly the hashed lock. A name found
    twice on sys.path keeps the first, the one `import` loads."""
    out: dict[str, str] = {}
    for dist in metadata.distributions():
        name = re.sub(r"[-_.]+", "-", dist.metadata["Name"] or "").lower()
        if name and name not in INSTALLERS:
            out.setdefault(name, dist.version)
    return dict(sorted(out.items()))


def question(versions: dict[str, str]) -> dict:
    """The body of the POST to URL."""
    return {"queries": [{"package": {"name": name, "ecosystem": "PyPI"}, "version": version}
                        for name, version in versions.items()]}


def found(versions: dict[str, str], answer: object) -> dict[str, list[str]] | None:
    """{package: [ids]}. None — the answer does not say it for every package:
    «could not check» must not read as «no vulnerabilities»."""
    results = answer.get("results") if isinstance(answer, dict) else None
    if not isinstance(results, list) or len(results) != len(versions):
        return None
    ids = {name: sorted(v["id"] for v in (result or {}).get("vulns") or [] if v.get("id"))
           for name, result in zip(versions, results, strict=True)}
    return {name: known for name, known in ids.items() if known}
