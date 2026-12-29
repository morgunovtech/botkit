"""Numbered steps, the copy before them, and the checks of a copy from the chat."""

import asyncio
import os
import sqlite3

import aiosqlite
import pytest

from botkit import schema


async def m01_a(db):
    await schema.script(db, "CREATE TABLE a (x);\nCREATE TABLE b (y);\n")


async def m02_column(db):
    assert await schema.add_columns(db, "a", {"x": "TEXT", "z": "TEXT"}) == {"z"}


async def m02_breaks(db):
    await db.execute("CREATE TABLE c (x)")
    raise RuntimeError("no")


def run(path, steps, **how):
    async def go():
        async with aiosqlite.connect(path) as db:
            try:
                return await schema.migrate(db, steps, **how), await schema.version_of(db)
            except RuntimeError as e:
                tables = {r[0] for r in await (await db.execute("SELECT name FROM sqlite_master")).fetchall()}
                return e, await schema.version_of(db), tables
    return asyncio.run(go())


def test_steps_run_once_and_whole(tmp_path):
    path = tmp_path / "x.db"
    assert run(path, [m01_a, m02_column], upto=1) == (1, 1)
    error, version, tables = run(path, [m01_a, m02_breaks])
    assert str(error) == "no" and version == 1 and tables == {"a", "b"}
    assert run(path, [m01_a, m02_column]) == (1, 2) and run(path, [m01_a, m02_column]) == (0, 2)
    error, version, _ = run(path, [m01_a])
    assert isinstance(error, schema.SchemaTooNew) and (error.found, error.known, version) == (2, 1, 2)
    assert "schema-v001" in str(error)


def test_two_builds_start_together(tmp_path):
    path, ran, other = tmp_path / "x.db", [], 1

    class Late:
        """Read the version before the other build made the step."""
        def __init__(self, db):
            self.db, self.first = db, True

        def __getattr__(self, name):
            return getattr(self.db, name)

        async def execute(self, sql, *args):
            if sql.startswith("BEGIN") and self.first:
                self.first = False
                sqlite3.connect(path).executescript(f"PRAGMA user_version = {other};")
            return await self.db.execute(sql, *args)

    async def step(db):
        ran.append(1)

    async def go():
        async with aiosqlite.connect(path) as db:
            return await schema.migrate(Late(db), [step])
    assert asyncio.run(go()) == 0 and ran == []
    other = 2
    sqlite3.connect(path).executescript("PRAGMA user_version = 0;")
    with pytest.raises(schema.SchemaTooNew):
        asyncio.run(go())
    assert ran == [], "the other build is newer: this one does not go on with its database"


def test_statements_end_where_they_end():
    async def go():
        async with aiosqlite.connect(":memory:") as db:
            await schema.script(db, "CREATE TABLE a (x DEFAULT 'a;b'); CREATE TABLE b (y); -- why; and so\n"
                                    "CREATE TRIGGER t AFTER INSERT ON a BEGIN DELETE FROM b; DELETE FROM a; END;\n/* end */")
            return [r[0] for r in await (await db.execute("SELECT name FROM sqlite_master ORDER BY name")).fetchall()]
    assert asyncio.run(go()) == ["a", "b", "t"]


def test_half_a_statement_is_an_error():
    with pytest.raises(ValueError, match="incomplete"):
        asyncio.run(schema.script(None, "CREATE TABLE a (x)"))


def test_the_copy_before_a_change(tmp_path):
    async def copy(path):
        with open(path, "w") as f:
            f.write("db")

    async def full(path):
        await copy(path)
        raise OSError("No space left on device")
    folder = tmp_path / "backups"
    folder.mkdir()
    for n in range(4):
        old = folder / f"schema-v{n:03d}-2020.db"
        old.write_text("")
        os.utime(old, (n, n))
    assert asyncio.run(schema.copy_before(7, folder, copy)) is None
    names = sorted(p.name for p in folder.iterdir())
    assert len(names) == 3 and names[:2] == ["schema-v002-2020.db", "schema-v003-2020.db"] and "v007" in names[2]
    assert "No space" in asyncio.run(schema.copy_before(8, folder, full))
    assert sorted(p.name for p in folder.iterdir()) == names, "half a copy does not stay"


def test_a_copy_from_the_chat(tmp_path):
    path = tmp_path / "copy #1.db"

    def make(sql):
        path.unlink(missing_ok=True)
        con = sqlite3.connect(path)
        con.executescript(sql)
        con.close()

    def check():
        return schema.probe(path, 2, "sites", lambda con, v: (v, con.execute("SELECT COUNT(*) FROM sites").fetchone()[0]))
    make("CREATE TABLE sites (x); INSERT INTO sites VALUES (1); PRAGMA user_version = 2;")
    assert check() == (2, 1)
    for sql, why in (("CREATE TABLE sites (x); PRAGMA user_version = 3;", "новая версия"),
                     ("CREATE TABLE other (x);", "нет таблицы sites"),
                     ("CREATE TABLE sites (x); CREATE VIEW v AS SELECT 1;", "view «v»"),
                     ("CREATE TABLE sites (x); CREATE TRIGGER g AFTER INSERT ON sites BEGIN SELECT 1; END;", "trigger")):
        make(sql)
        with pytest.raises(ValueError, match=why):
            check()
    path.write_bytes(b"not a database, just text that is long enough to look at" * 20)
    with pytest.raises(ValueError, match="не читается"):
        check()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy #1.db"]
