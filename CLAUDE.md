# CLAUDE.md

General rules for every project (branches and PRs, worktrees, no twins, repos in `~`, secrets) live in `~/CLAUDE.md`; what the bots must do the same way is `~/BOT_PRINCIPLES.md`. This file holds only what is specific to this project.

## Commands

- Test / lint (the same as CI): `ruff check .`, `python -m botkit.loc --check`, `pytest -q`; the wheel: `python -m build --wheel`.

## Release

No deploy. An annotated tag `vX.Y.Z` on `main` (`git tag -a`, never a lightweight one) runs `.github/workflows/release.yml`, which attaches the wheel to a GitHub release. SocialBot and DevOps_Bot pin that wheel's URL and sha256 in `requirements.in` / `requirements.txt`: a published release is never rebuilt or replaced, a fix is a new version, and each bot takes it with a PR that bumps the pin.

## Conventions

- No dependencies and no Telegram library: the bots run on different ones (python-telegram-bot, aiogram). What needs Telegram stays in the bot until both are on one library.
- A module moves here only when both bots have it and it is deleted from both in the PRs that take the release (no twins).
- Behaviour here is a contract for two bots: a change that alters what a function returns is a new minor version and is named in the release notes.
- User-facing text is Russian in the bots' code; this package holds no translations, only the mechanism.

## Outside the repo

Nothing is created outside the repository; keep that section of README.md true.
