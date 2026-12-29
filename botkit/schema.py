"""The version of a bot's SQLite database: numbered steps, all or nothing; a
database of a newer version is refused, not used; a copy before every change;
and the checks of a copy somebody sent to the chat.

A step is `async def m07_what(db)`; its number is its place in the bot's list
and the value of PRAGMA user_version after it. A released step never changes:
a fix is the next step. `db` is an aiosqlite connection — the bot has it, this
package does not.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from botkit.i18n import t

logger = logging.getLogger(__name__)

COPIES_KEPT = 3
DAMAGED = "файл повреждён"
FOREIGN = "в файле есть {kind} «{name}» — я такого не создаю, это не моя копия"
NEWER = "копию сделала более новая версия бота — сначала обнови бота"
NO_TABLE = "в файле нет таблицы {name}"
UNREADABLE = "файл не читается как база: {e}"
PHRASES = (DAMAGED, FOREIGN, NEWER, NO_TABLE, UNREADABLE)


class StartRefused(RuntimeError):
    """The database cannot be used by this build as it is: said in one
    sentence, and the start stops before anything is changed."""


class SchemaTooNew(StartRefused):
    def __init__(self, found: int, known: int):
        super().__init__(
            f"База от более новой версии бота (схема v{found}, эта версия знает v{known}). "
            f"Верни версию поновее или восстанови копию data/backups/schema-v{known:03d}-….db, "
            f"сделанную перед обновлением, — раздел «Откат версии» в README.")
        self.found, self.known = found, known


async def version_of(db) -> int:
    return (await (await db.execute("PRAGMA user_version")).fetchone())[0]


async def script(db, sql: str) -> None:
    """executescript() commits whatever is open first — inside a step's
    transaction it must not: the statements go one by one."""
    statement = ""
    for part in re.split(r"(?<=;)", sql):
        statement += part
        if sqlite3.complete_statement(statement):
            await db.execute(statement)
            statement = ""
    if rest := re.sub(r"--[^\n]*|/\*.*?\*/", "", statement, flags=re.S).strip():
        raise ValueError(f"incomplete SQL in a migration: {rest[:60]}")


async def columns(db, table: str) -> set[str]:
    return {row[1] for row in await (await db.execute(f"PRAGMA table_info({table})")).fetchall()}


async def add_columns(db, table: str, wanted: dict[str, str]) -> set[str]:
    """{name: declaration}; the names that were not there before."""
    new = {name: kind for name, kind in wanted.items() if name not in await columns(db, table)}
    for name, kind in new.items():
        await db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    return set(new)


async def migrate(db, steps: Sequence[Callable[..., Awaitable[None]]], upto: int | None = None) -> int:
    """The steps the database has not had yet; how many ran. Each is one
    transaction with its number. `upto` stops after that step: a restore
    builds the copy's own version first, moves the rows in and only then
    catches up, so the steps that change data reach them too. The version is
    read again inside the transaction: at a deploy two builds may start together."""
    version = await version_of(db)
    if version > len(steps):
        raise SchemaTooNew(version, len(steps))
    todo = [(n, step) for n, step in enumerate(steps, 1) if version < n <= (len(steps) if upto is None else upto)]
    ran = 0
    for number, step in todo:
        if db.in_transaction:
            await db.commit()
        await db.execute("BEGIN IMMEDIATE")
        try:
            if (now := await version_of(db)) >= number:
                if now > len(steps):
                    raise SchemaTooNew(now, len(steps))
                await db.rollback()
                continue
            logger.info("DB migration %d: %s", number, step.__name__)
            await step(db)
            await db.execute(f"PRAGMA user_version = {number}")
            await db.commit()
            ran += 1
        except BaseException:
            await db.rollback()
            raise
    return ran


async def copy_before(version: int, folder: str | Path, copy: Callable[[str], Awaitable[None]]) -> str | None:
    """The way back: the database exactly as the previous version left it,
    named by the schema it holds; the newest COPIES_KEPT stay. copy(path)
    writes it. A copy that fails (no room on the volume) does not stop the
    start — a bot that does not run alerts nobody; the reason is returned and
    the owner hears it. None — the copy is there."""
    folder = Path(folder)
    path = folder / f"schema-v{version:03d}-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}.db"
    part = path.with_name(f"unfinished-{path.name}")       # half a copy must not pass for one
    try:
        folder.mkdir(parents=True, exist_ok=True)
        await copy(str(part))
        part.replace(path)
    except (OSError, sqlite3.Error) as e:
        with contextlib.suppress(OSError):
            part.unlink()
        logger.warning("No copy before the schema change (%s) — migrating without a way back", e)
        return str(e) or type(e).__name__
    logger.info("DB copy before the schema change: %s", path)
    for stale in sorted(folder.glob("schema-v*.db"), key=lambda p: p.stat().st_mtime)[:-COPIES_KEPT]:
        with contextlib.suppress(OSError):
            stale.unlink()
    return None


def read_only(path: str | Path) -> str:
    """The URI of somebody's file: nothing is written to it, no -wal or -shm
    next to it. resolve(): a file URI needs an absolute path."""
    return Path(path).resolve().as_uri() + "?mode=ro&immutable=1"


def harden(con: sqlite3.Connection) -> None:
    """Nothing in the file's own schema runs."""
    con.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    con.execute("PRAGMA trusted_schema = OFF")


def probe[T](path: str | Path, known: int, table: str, read: Callable[[sqlite3.Connection, int], T]) -> T:
    """The checks of a copy sent to the chat, then read(connection, its
    version) — blocking: call it in a worker thread. ValueError says why the
    file is refused, in words for the owner."""
    try:
        con = sqlite3.connect(read_only(path), uri=True)
        try:
            harden(con)
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError(t(DAMAGED))
            odd = con.execute("SELECT type, name FROM sqlite_master WHERE type IN ('trigger', 'view') "
                              "OR (type = 'table' AND sql LIKE 'CREATE VIRTUAL%')").fetchone()
            if odd:
                raise ValueError(t(FOREIGN).format(kind=odd[0], name=odd[1]))
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version > known:
                raise ValueError(t(NEWER))
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone():
                raise ValueError(t(NO_TABLE).format(name=table))
            return read(con, version)
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        raise ValueError(t(UNREADABLE).format(e=e)) from e
