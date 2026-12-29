"""The log, the start, the broken jobs, the watchdog's answer, OSV."""

import asyncio
import logging

import pytest

from botkit import osv, run, watchdog


@pytest.mark.parametrize(("raw", "level"), [("debug", logging.DEBUG), ("", logging.INFO), ("loud", logging.INFO)])
def test_log_level(monkeypatch, raw, level):
    monkeypatch.setenv("LOG_LEVEL", raw)
    assert run.log_level() == level


def test_the_log_is_masked(monkeypatch, capsys):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [logging.StreamHandler()])       # somebody logged before the start
    monkeypatch.setattr(root, "level", root.level)
    run.setup_logging(lambda: ["hunter2-long"], quiet=["chatty"])
    logging.getLogger("x").warning("password is hunter2-long")
    logging.getLogger("chatty").info("noise")
    err = capsys.readouterr().err
    assert "password is" in err and "hunter2" not in err and "noise" not in err


def test_a_handler_of_a_named_logger_is_masked_too(monkeypatch, capsys):
    root, named = logging.getLogger(), logging.getLogger("library")
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr(named, "handlers", [logging.StreamHandler()])
    run.setup_logging(lambda: ["hunter2-long"])
    named.warning("password is hunter2-long")
    err = capsys.readouterr().err
    assert err.count("password is") == 2 and "hunter2" not in err


def test_quiet_loggers_are_not_louder_than_the_rest(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    run.setup_logging(list, quiet=["chatty2"])
    assert logging.getLogger("chatty2").level == logging.ERROR


def test_a_start_step_does_not_stop_the_start(caplog):
    async def bad():
        raise OSError("no")
    asyncio.run(run.step("меню", bad()))
    assert "меню" in caplog.text


def test_a_broken_job_is_told_once_per_streak():
    jobs = run.JobStreaks(often=["tick"])
    assert [jobs.failed("daily"), jobs.failed("daily")] == [True, False]
    assert [jobs.failed("tick") for _ in range(4)] == [False, False, True, False]
    assert jobs.broken == {"daily", "tick"}
    jobs.ok("daily")
    assert jobs.broken == {"tick"} and jobs.failed("daily")


@pytest.mark.parametrize(("answer", "code"), [
    ((200, "OK"), None), ((200, "OK (not found)"), "not_found"), ((404, ""), "rejected:404"), ((302, ""), "rejected:302"),
    (TimeoutError(), "timeout"), (ConnectionRefusedError(), "connect"), (RuntimeError("https://secret"), "error")])
def test_what_the_watchdog_says(answer, code, caplog):
    async def fetch():
        if isinstance(answer, Exception):
            raise answer
        return answer
    assert asyncio.run(watchdog.ping(fetch)) == code and "secret" not in caplog.text


def test_watchdog_words():
    assert watchdog.reason("rejected:403") == "отвечает ошибкой 403" and watchdog.reason("new") == "не отвечает"
    assert watchdog.name("https://hc-ping.com/uuid") == "healthchecks.io"
    assert watchdog.name("https://nothc-ping.com/x") == "nothc-ping.com" and watchdog.name("https://[bad") == ""


def test_osv():
    versions = {"a": "1", "b": "2"}
    assert osv.question(versions)["queries"][1] == {"package": {"name": "b", "ecosystem": "PyPI"}, "version": "2"}
    assert osv.found(versions, {"results": [{}, {"vulns": [{"id": "Z"}, {"id": "A"}]}]}) == {"b": ["A", "Z"]}
    assert osv.found(versions, {"results": [{}, {}]}) == {}
    for unknown in (None, [], {}, {"results": [{}]}, {"results": [{}, None]},
                    {"results": [{}, {"vulns": [{"id": "A"}], "next_page_token": "x"}]},
                    {"results": [{}, {"vulns": [{}]}]}, {"results": [{}, {"vulns": [None]}]}):
        assert osv.found(versions, unknown) is None, "could not check is not «none found»"
    names = osv.installed_versions()
    assert "pytest" in names and "pydantic-core" in names and "pip" not in names
