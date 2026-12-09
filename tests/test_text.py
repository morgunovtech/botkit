"""Someone else's text in a Telegram HTML message, and messages that fit."""

import pytest

from botkit import i18n
from botkit.text import CLIPPED, chunks, clean, clip, defang, err_text, esc, esc_attr, one_line


def test_clean_removes_what_redraws_a_line_and_keeps_the_text():
    assert clean("exe\u202egnp.\u200bpng\x00") == "exegnp.png"
    assert clean("строка\n\tдальше") == "строка\n\tдальше"
    assert clean(None) == "" and clean(5) == "5"


def test_escaping_for_the_text_an_attribute_and_one_line():
    assert esc("<b>Tom & \u202eJerry</b>") == "&lt;b&gt;Tom &amp; Jerry&lt;/b&gt;"
    assert esc_attr('https://x.com/?a="b"') == "https://x.com/?a=&quot;b&quot;"
    assert one_line("  первая\nвторая <i>  ") == "первая вторая &lt;i&gt;"


def test_defang_keeps_links_readable_but_not_clickable():
    assert defang("see https://evil.example/x and www.bad.com") == "see hxxps://evil[.]example/x and www[.]bad[.]com"
    assert defang("write to paypal.com\u202e") == "write to paypal[.]com"
    assert defang("no link here.") == "no link here."
    assert defang("(-paypal.com-)") == "(-paypal[.]com-)" and defang("ok.ру") == "ok.ру"
    assert defang("xhttps://1.2.3.4 evil.com.https://x") == "xhxxps://1[.]2[.]3[.]4 evil[.]com[.]hxxps://x"


def test_defang_takes_linear_time_on_text_anyone_can_send():
    import time
    started = time.perf_counter()
    for text in ("a-" * 20_000 + "!", "a." * 20_000, "x" * 40_000 + ".com"):
        defang(text)
    assert time.perf_counter() - started < 0.5


def test_err_text_is_never_empty():
    assert err_text(TimeoutError()) == "TimeoutError" and err_text(ValueError("bad")) == "bad"


def test_clip_and_chunks():
    assert clip("short") == "short"
    assert clip("x" * 5000).endswith("\n" + CLIPPED) and len(clip("x" * 5000)) <= 4096
    parts = chunks("\n".join(f"line {i}" for i in range(2000)), limit=500)
    assert all(len(p) <= 500 for p in parts) and "\n".join(parts).count("line ") == 2000
    assert chunks("y" * 1200, limit=500) == ["y" * 500, "y" * 500, "y" * 200]


def test_clip_drops_an_entity_cut_before_its_semicolon_whatever_its_length():
    body = clip("x" * 3986 + "&#0000000065;" + "y" * 100).removesuffix("\n" + CLIPPED)
    assert body == "x" * 3986
    assert clip("x" * 3990 + "&amp;" + "y" * 100).removesuffix("\n" + CLIPPED).endswith("x&amp;y")


def test_chunks_refuses_a_limit_that_would_never_finish():
    for limit in (0, -1):
        with pytest.raises(ValueError):
            chunks("a", limit=limit)
    assert chunks("ab", limit=1) == ["a", "b"]


def test_clip_never_cuts_telegram_html_in_half():
    text = "<b>" + "x" * 50 + '</b> <a href="https://ex.com/a">ссылка</a> Tom &amp; Jerry'
    for limit in range(40, len(text)):
        body = clip(text, limit).removesuffix("\n" + CLIPPED)
        assert body.count("<b>") == body.count("</b>") and body.count("<a ") == body.count("</a>")
        assert not body.rstrip().endswith(("<", "&", "&amp"))


def test_the_clip_mark_is_in_the_chat_language():
    i18n.register("en", lambda: ({CLIPPED: "… (clipped)"}, {}))
    try:
        i18n.set_language("en")
        assert clip("z" * 5000).endswith("\n… (clipped)")
    finally:
        i18n.set_language("ru")
