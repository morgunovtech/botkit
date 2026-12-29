# botkit

The internal library of two bots — [SocialTracker](https://github.com/morgunovtech/social-tracker-bot) and [TofsDevOps](https://github.com/morgunovtech/Tofs_DevOps_bot): the parts both had twice, written once. It is public — on GitHub and on PyPI as [`morgunov-botkit`](https://pypi.org/project/morgunov-botkit/) — only so that the bots can install it. No support and no promise of stability: it changes whenever the bots need it to, issues are closed, and nothing here is offered for use elsewhere.

**License:** [MIT](LICENSE) · plain Python 3.12.4+, no dependencies; only `botkit.tg` imports a Telegram library (aiogram), which the bot brings itself

## What it does

| Module | What it does |
|---|---|
| `botkit.i18n` | The interface language. Text is written in Russian in the bot's code and is the key of its translation; `t()`, `plural()` and `fmt_duration()` return it in the chat language, and a string without an entry falls back to Russian. The bot registers where its translations come from. |
| `botkit.redact` | Secrets out of log lines and error texts: the Bot API token, keys in a URL query or fragment and under such a name in a dict or JSON, an `Authorization` header, a password or a token in a URL, a session cookie, and the secret values the bot knows; every mask is laid over the text as it came, so one cannot uncover what another hides. One logging formatter covers every logger; `without_query` drops a URL's whole query from a text the owner sees. |
| `botkit.text` | Someone else's text in a Telegram HTML message: `clean` drops invisible direction and control characters (the joiner stays inside an emoji), `esc` / `esc_attr` / `one_line` escape, `defang` keeps a quoted link readable but not clickable — a Latin domain and the Cyrillic zones Telegram links (`.рф`, `.москва`…); `clip` cuts without breaking the HTML and never past the limit, `chunks` splits without losing text and not inside a tag or an entity (one longer than the limit aside); `err_text` names an exception whose text is empty. |
| `botkit.notify` | When a notification goes out: the three priorities (`CRITICAL` rings, `NORMAL` waits through quiet hours and a mute, `DIGEST` waits only for a mute) and `held()`, the one rule; quiet hours and mute durations parsed from the chat as people type them (`23–8`, `2ч`, `30 мин`). Storage and sending stay with each bot. |
| `botkit.delivery` | One way out for a message the bot sends by itself. A letter held by quiet hours becomes a line of one digest (headlines, the important first, the whole behind a button); a letter Telegram did not take waits in a queue, is retried every minute and says that it is late; one whose answer was lost comes again marked as a possible repeat; one Telegram refuses goes out simpler, and a letter refused in every form is named to the owner. The end of a trouble that did not ring is written into the message about its beginning. The queues live in the bot's own database, the settings and buttons in the bot. |
| `botkit.tg` | What each answer of Telegram means for a message, over aiogram. The only module that needs a Telegram library. |
| `botkit.noise` | How many messages the bot sent by itself, how many asked for something and how many were answered by a press; 35 days, in one value of the bot's database. |
| `botkit.schema` | Numbered migrations of a bot's SQLite database, each one a transaction; a database of a newer version is refused; a copy before every change; the checks of a copy sent to the chat, opened read-only and with nothing in its schema run. |
| `botkit.run` | The log with its mask and `LOG_LEVEL`, a start step that must not stop the start, and which scheduled jobs keep failing. |
| `botkit.watchdog` | What the answer to a healthchecks.io ping means: a deleted check answers 200. |
| `botkit.osv` | Known vulnerabilities of the installed packages: the question to OSV and its answer. |
| `botkit.testing` | For tests: a Telegram that answers as told, a store in memory, and `check_store()`, which a bot runs against its own database. |
| `botkit.deps` | Dependabot pull requests: what a PR bumps (a group PR is read from its text), whether the major version moves, a new build of the same base image, and whether GitHub's Dependabot app opened it. Linear time on hostile titles. |
| `botkit.net` | Where a bot may connect when the address came from someone else: `is_public_ip` / `is_public` tell an address of the public internet from loopback, private and link-local ones, a cloud's `169.254.169.254` among them (an IPv4 address wrapped into IPv6 included); it judges the range alone, so the server's own public address counts as public; `PublicOnly`, mixed into a bot's aiohttp connector, judges the very addresses a connection is about to use (not behind a proxy: there it sees only the proxy); `refused_private` tells its refusal from a network error. aiohttp itself, and what the owner may point inside, stay with each bot. |
| `botkit.loc` | A ceiling on logical lines of code (`python -m botkit.loc --check`): blank lines, comments and docstrings are free, the ceiling per group lives in the project's `pyproject.toml` and only goes down; a path that does not exist is an error. Today only botkit's own CI runs it; both bots have dropped it (TofsDevOps in 3.20.0, SocialTracker in 1.31.0). |

## Privacy

A library: it opens no connection of its own. `botkit.delivery` sends messages to the owner through the bot's own Telegram client and keeps the waiting ones in the bot's own database; `botkit.schema` puts a copy of that database into the folder the bot names. Nothing goes anywhere else.

## Use

A release goes to PyPI as `morgunov-botkit` (the name `botkit` is too close to an existing project there); the import stays `botkit`. A bot pins it like every other dependency, and its hashed lock, `pip-audit` and Dependabot treat it like one:

```text
morgunov-botkit==0.6.0
```

```python
from botkit import i18n

i18n.register("en", lambda: (STRINGS, PLURALS))   # called only when English is switched on
i18n.set_language("en")
i18n.t("Сохранено")                               # "Saved"
```

## Tests

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/python -m botkit.loc --check && .venv/bin/pytest -q
```

## Release

Bump `__version__` in `botkit/__init__.py` in a PR; after the merge, tag `main` with an annotated tag and push it: `git tag -a vX.Y.Z -m "botkit vX.Y.Z" && git push origin vX.Y.Z` (an annotated tag, never a lightweight one). The release workflow refuses a tag that is not a commit of `main` or differs from `__version__`; then it tests, builds, and attaches the wheel and the sdist with their `SHA256SUMS` to the GitHub Release. A second job — the only one PyPI's permission is given to, and one that runs none of the project's code — publishes the same files to PyPI. A version is never rebuilt or uploaded twice: the bots pin its hash. Dependabot then opens the bump in each bot.

## What it creates outside the repo

- PyPI: the project [`morgunov-botkit`](https://pypi.org/project/morgunov-botkit/) on the owner's PyPI account, with a trusted publisher — this repository, `release.yml`, environment `pypi` — so no PyPI token exists anywhere; the GitHub environment `pypi` is created by the first release. Teardown: after both bots stop depending on it, delete the project on pypi.org and the environment in the repository settings.
- SonarQube Cloud: the GitHub App on this repository and the project `morgunovtech_botkit` (automatic analysis, no config or token in the repo). Teardown: delete the project on sonarcloud.io and remove the repository from the app's installation.

Nothing else: no bot, key, server or hosted project. Removing it means deleting the repository — after both bots stop depending on it.

---

Built by [Semyon Morgunov](https://s.morgunov.tech) with Claude Code as pair programmer.
