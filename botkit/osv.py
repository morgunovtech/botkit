"""Known vulnerabilities (OSV) in the packages a bot runs on: the question
and the answer. The request is the bot's: this package opens no connection."""

from __future__ import annotations

import re
from importlib import metadata

URL = "https://api.osv.dev/v1/querybatch"


INSTALLERS = {"pip", "setuptools", "wheel"}       # not what the bot runs on


def canonical(name: str) -> str:
    """PEP 503: «APScheduler», «python_dotenv» → «apscheduler», «python-dotenv»."""
    return re.sub(r"[-_.]+", "-", name).lower()


def installed_versions() -> dict[str, str]:
    """Every installed distribution, canonical name → version,
    transitive ones too: the image holds exactly the hashed lock. A name found
    twice on sys.path keeps the first, the one `import` loads."""
    out: dict[str, str] = {}
    for dist in metadata.distributions():
        name = canonical(dist.metadata["Name"] or "")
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
    if not isinstance(results, list) or len(results) != len(versions) \
            or any(not isinstance(result, dict) or result.get("next_page_token") for result in results):
        return None
    try:
        ids = {name: sorted(v["id"] for v in result.get("vulns") or [])
               for name, result in zip(versions, results, strict=True)}
    except (KeyError, TypeError):
        return None
    return {name: known for name, known in ids.items() if known}
