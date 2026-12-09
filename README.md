# botkit

The internal library of two bots — [SocialTracker](https://github.com/morgunovtech/social-tracker-bot) and [TofsDevOps](https://github.com/morgunovtech/Tofs_DevOps_bot): the parts both had twice, written once. It is public only so that the bots can install it. No support and no promise of stability: it changes whenever the bots need it to, issues are closed, and nothing here is offered for use elsewhere.

**License:** [MIT](LICENSE) · plain Python 3.12+, no dependencies, no Telegram library inside — each bot keeps its own

## What it does

| Module | What it does |
|---|---|
| `botkit.i18n` | The interface language. Text is written in Russian in the bot's code and is the key of its translation; `t()`, `plural()` and `fmt_duration()` return it in the chat language, and a string without an entry falls back to Russian. The bot registers where its translations come from. |
| `botkit.redact` | Secrets out of log lines and error texts: the Bot API token, keys in a URL query, a password in a URL, a session cookie and the secret values the bot knows. One logging formatter covers every logger. |
| `botkit.text` | Someone else's text in a Telegram HTML message: `clean` drops invisible direction and control characters, `esc` / `esc_attr` / `one_line` escape, `defang` keeps a quoted link readable but not clickable; `clip` cuts without breaking the HTML, `chunks` splits without losing text. |
| `botkit.notify` | When a notification goes out: the three priorities (`CRITICAL` rings, `NORMAL` waits through quiet hours and a mute, `DIGEST` waits only for a mute) and `held()`, the one rule; quiet hours and mute durations parsed from the chat. Storage and sending stay with each bot. |
| `botkit.deps` | Dependabot pull requests: what a PR bumps (a group PR is read from its text), whether the major version moves, a new build of the same base image, and whether GitHub's Dependabot app opened it. Linear time on hostile titles. |
| `botkit.loc` | A ceiling on logical lines of code (`python -m botkit.loc --check`): blank lines, comments and docstrings are free, the ceiling per group lives in the project's `pyproject.toml` and only goes down. Today only botkit's own CI runs it; the bots have dropped it (TofsDevOps in 3.20.0) or are dropping it (SocialTracker in 1.31.0). |

## Privacy

A library: it opens no connection, writes no file and sends nothing anywhere. `botkit.redact` only removes text from log lines.

## Use

A release is a wheel attached to a tag; a bot pins its URL and hash in `requirements.in`, like every other dependency:

```text
botkit @ https://github.com/morgunovtech/botkit/releases/download/v0.2.0/botkit-0.2.0-py3-none-any.whl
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

Bump `__version__` in `botkit/__init__.py` in a PR; after the merge, tag `main` with an annotated tag and push it: `git tag -a vX.Y.Z -m "botkit vX.Y.Z" && git push origin vX.Y.Z` (an annotated tag, never a lightweight one). The release workflow tests, builds and attaches the wheel with its `SHA256SUMS`. A release is never rebuilt: the bots pin its hash. Then bump the pin in each bot.

## What it creates outside the repo

- SonarQube Cloud: the GitHub App on this repository and the project `morgunovtech_botkit` (automatic analysis, no config or token in the repo). Teardown: delete the project on sonarcloud.io and remove the repository from the app's installation.

Nothing else: no bot, key, server or hosted project. Removing it means deleting the repository — after both bots stop depending on it.

---

Built by [Semyon Morgunov](https://s.morgunov.tech) with Claude Code as pair programmer.
