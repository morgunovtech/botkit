# CLAUDE.md

General rules for every project (branches and PRs, worktrees, no twins, repos in `~`, secrets) live in `~/CLAUDE.md`; what the bots must do the same way is `~/BOT_PRINCIPLES.md`. This file holds only what is specific to this project.

## Commands

- Test / lint (the same as CI): `ruff check .`, `python -m botkit.loc --check`, `pytest -q`; the sdist and the wheel: `python -m build`.

## Release

No deploy. An annotated tag `vX.Y.Z` on `main` (`git tag -a`, never a lightweight one) runs `.github/workflows/release.yml`: it refuses a tag that is not on `main` or differs from `__version__`, attaches the wheel and the sdist with their `SHA256SUMS` to a GitHub Release and publishes the same files to PyPI as `morgunov-botkit`. SocialTracker and TofsDevOps pin `morgunov-botkit==X.Y.Z` in `requirements.in` and its hashes in `requirements.txt`: a published release is never rebuilt or replaced, a fix is a new version, and each bot takes it with a PR that bumps the pin (Dependabot opens it).

## Conventions

- Anyone can write the text these functions read (a log line, a PR title, a message): every pattern takes time linear in its length, and a test says so.
- The `secrets` job of CI is `morgunovtech/ci/secrets`, pinned by commit — no copy of its steps here.
- No dependencies and no Telegram library: the bots run on different ones (python-telegram-bot, aiogram). What needs Telegram stays in the bot until both are on one library.
- A module moves here only when both bots have it and it is deleted from both in the PRs that take the release (no twins).
- Behaviour here is a contract for two bots: a change that alters what a function returns is a new minor version and is named in the release notes.
- User-facing text is Russian in the bots' code; this package holds no translations, only the mechanism.

## Outside the repo

README.md, «What it creates outside the repo», lists what exists outside the repository: the PyPI project `morgunov-botkit` with its trusted publisher, the GitHub environment `pypi` and the SonarQube Cloud project. Keep that section current whenever the project gains a key, a service or a hosted project.
