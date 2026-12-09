"""When a notification goes out: priorities, quiet hours, a mute."""

from datetime import timedelta

from botkit.notify import Priority, held, in_hours, parse_duration, parse_hour_range


def test_what_waits():
    for muted, quiet in ((False, False), (True, False), (False, True), (True, True)):
        assert not held(Priority.CRITICAL, muted, quiet)
        assert held(Priority.NORMAL, muted, quiet) is (muted or quiet)
        assert held(Priority.DIGEST, muted, quiet) is muted


def test_the_priority_is_stored_by_its_value():
    assert Priority("normal") is Priority.NORMAL and Priority.DIGEST.value == "digest"


def test_hour_ranges():
    assert parse_hour_range("23-8") == (23, 8) and parse_hour_range("0-9") == (0, 9)
    assert parse_hour_range("23–8") == parse_hour_range("23 — 8") == (23, 8)
    for bad in (None, "", "off", "8-8", "x", "24-8", "-1-5", "a-b"):
        assert parse_hour_range(bad) is None
    assert [h for h in range(24) if in_hours((23, 8), h)] == [0, 1, 2, 3, 4, 5, 6, 7, 23]
    assert [h for h in range(24) if in_hours((1, 4), h)] == [1, 2, 3]
    assert not in_hours(None, 3)


def test_durations():
    assert parse_duration("8h") == timedelta(hours=8) and parse_duration(" 30M ") == timedelta(minutes=30)
    assert parse_duration("1d") == timedelta(days=1) and parse_duration("45") == timedelta(minutes=45)
    assert parse_duration("2ч") == timedelta(hours=2) and parse_duration("30 мин") == timedelta(minutes=30)
    assert parse_duration("1 Дн") == parse_duration("1д") == timedelta(days=1)
    for bad in (None, "", "   ", "0h", "-5", "h", "1.5h", "abc", "99999999999d", "999999999999", "367d", "5x", "ч"):
        assert parse_duration(bad) is None
    assert parse_duration("366d") == timedelta(days=366)
