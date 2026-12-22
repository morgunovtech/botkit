"""Secrets never reach a log line: the patterns, the known values, the
formatter over a message, its arguments and a traceback."""

import logging

from botkit.redact import MIN_SECRET_LEN, RedactingFormatter, redact, without_query

TOKEN = "123456789:AAFakeTokenValueForTestsOnly_abcdefghijk"


def test_bot_api_url_and_bare_token():
    assert redact(f"https://api.telegram.org/bot{TOKEN}/getMe") == "https://api.telegram.org/bot<token>/getMe"
    assert redact(f"token={TOKEN} rejected") == "token=<token> rejected"
    assert redact(f"bot{TOKEN} and id_{TOKEN}") == "bot<token> and id_<token>"


def test_query_keys_cookie_and_url_password():
    assert redact("GET https://www.googleapis.com/youtube/v3/channels?key=AIzaSyFake&part=stat") == (
        "GET https://www.googleapis.com/youtube/v3/channels?key=<redacted>&part=stat"
    )
    assert redact("https://graph.facebook.com/me?access_token=EAABfake") == (
        "https://graph.facebook.com/me?access_token=<redacted>"
    )
    assert redact("cookies={'li_at': 'x'}; li_at=AQEDAVeryLongCookie; other=1") == (
        "cookies={'li_at': '<redacted>'}; li_at=<cookie>; other=1"
    )
    assert redact("socks5://user:pa55word@proxy.example:1080") == "socks5://<user>:<pass>@proxy.example:1080"
    assert redact("clone https://ghp_Fake@github.com/a/b.git") == "clone https://<redacted>@github.com/a/b.git"
    for plain in ("see http://host:8080/@user and a@b.example", "https://example.test?email=alice@example.org"):
        assert redact(plain) == plain


def test_a_secret_under_its_name_in_a_dict_a_header_and_a_fragment():
    assert redact("""{"api_key": "abc123", 'page': '2'}""") == """{"api_key": "<redacted>", 'page': '2'}"""
    assert redact("""{"password": "it's \\"quoted\\"", "n": 1}""") == """{"password": "<redacted>", "n": 1}"""
    assert redact("Authorization: Bearer abc.def-123") == "Authorization: Bearer <redacted>"
    assert redact('Authorization: Digest username="alice", response="abc123"\nnext') == (
        "Authorization: Digest <redacted>\nnext"
    )
    assert redact("Authorization: abcdefgh\nnext line") == "Authorization: <redacted>\nnext line"
    assert redact("{'Authorization': 'Basic dXNlcjpwYXNz'}") == "{'Authorization': 'Basic <redacted>'}"
    assert redact("https://app.example/cb#access_token=abc&state=1") == (
        "https://app.example/cb#access_token=<redacted>&state=1"
    )


def test_known_values_are_masked_but_short_ones_are_not():
    assert redact("ping https://hc-ping.com/abcd-1234 ok", ["https://hc-ping.com/abcd-1234"]) == "ping <secret> ok"
    hook = "https://hooks.example/abc?token=s3cretvalue"
    assert redact(f"POST {hook} failed", [hook]) == "POST <secret> failed"
    assert redact("key abcdefgh-ijklmnop", ["abcdefgh", "abcdefgh-ijklmnop"]) == "key <secret>"
    assert redact(f"got {TOKEN}.", ["FakeTokenValue", TOKEN]) == "got <token>."
    short = "a" * (MIN_SECRET_LEN - 1)
    assert redact(f"word {short}", [short, ""]) == f"word {short}"


def test_formatter_masks_message_arguments_and_traceback():
    fmt = RedactingFormatter("%(levelname)s %(message)s", lambda: ["s3cret-value-123"])
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "sent to %s with %s", ("s3cret-value-123", TOKEN), None)
    assert fmt.format(record) == "INFO sent to <secret> with <token>"
    try:
        raise RuntimeError(f"bad token {TOKEN}")
    except RuntimeError:
        import sys

        exc = sys.exc_info()
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, "failed", (), exc)
    out = fmt.format(record)
    assert TOKEN not in out and "<token>" in out


def test_formatter_survives_a_broken_values_callable():
    def boom():
        raise RuntimeError("no config yet")

    fmt = RedactingFormatter("%(message)s", boom)
    record = logging.LogRecord("t", logging.INFO, __file__, 1, f"/bot{TOKEN}/getMe", (), None)
    assert fmt.format(record) == "/bot<token>/getMe"


def test_any_query_parameter_ending_in_a_secret_word():
    assert redact("https://api.example.com/shot?access_key=abc123&url=x") == (
        "https://api.example.com/shot?access_key=<redacted>&url=x"
    )
    assert redact("?x_api_key=1&auth=2&page=3") == "?x_api_key=<redacted>&auth=<redacted>&page=3"


def test_without_query_hides_the_whole_query():
    assert without_query("GET https://api.example.com/v1?anything=secret failed") == (
        "GET https://api.example.com/v1?… failed"
    )


def test_redact_takes_linear_time_on_text_anyone_can_send():
    import time
    started = time.perf_counter()
    for text in ("a." * 100_000, "://" + "a:" * 100_000, "'" + "key" * 60_000, "?" + "a" * 200_000,
                 "authorization: " + "a " * 100_000, "'key':'" + "\\" * 100_000, "a" * 200_000):
        redact(text, ["aaaaaaaa"])
    assert time.perf_counter() - started < 2


def test_a_query_as_it_stands_in_html_is_masked_too():
    assert redact('<a href="https://x.io/?a=1&amp;api_key=abc123&amp;b=2">') == (
        '<a href="https://x.io/?a=1&amp;api_key=<redacted>&amp;b=2">'
    )
    assert redact("https://x.io/?a=1&#38;token=abc123") == "https://x.io/?a=1&#38;token=<redacted>"


def test_a_line_that_does_not_format_is_still_masked(capsys):
    fmt = RedactingFormatter("%(message)s", lambda: ["s3cret-value-123"])
    record = logging.LogRecord("t", logging.WARNING, __file__, 1, "sent %d to %s", ("x", "s3cret-value-123"), None)
    out = fmt.format(record)
    assert "s3cret-value-123" not in out and "<secret>" in out and "did not format" in out
    handler = logging.StreamHandler()
    handler.setFormatter(fmt)
    handler.handle(record)
    assert "s3cret-value-123" not in capsys.readouterr().err
