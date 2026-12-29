"""Someone else's text in a Telegram HTML message, and messages that fit."""

import time

import pytest

from botkit import i18n
from botkit.text import (
    CLIPPED,
    SAFE_LIMIT,
    chunks,
    clean,
    clip,
    defang,
    err_text,
    esc,
    esc_attr,
    one_line,
    plain,
)


def test_clean_removes_what_redraws_a_line_and_keeps_the_text():
    assert clean("exe\u202egnp.\u200bpng\x00") == "exegnp.png"
    assert clean("строка\n\tдальше") == "строка\n\tдальше"
    assert clean(None) == "" and clean(5) == "5"
    assert clean("a\u200db\u061c\x85c\u2028d") == "abc\nd"
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467 \U0001f3f3\ufe0f\u200d\U0001f308"
    assert clean(family) == family and clean("\u200d" + family + "\u200d") == family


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
    assert defang("выигрыш.рф/приз и сайт.москва") == "выигрыш[.]рф/приз и сайт[.]москва"
    assert defang("Всё ок.Как дела") == "Всё ок.Как дела"


def test_defang_takes_linear_time_on_text_anyone_can_send():
    import time
    started = time.perf_counter()
    for text in ("a-" * 20_000 + "!", "a." * 20_000, "x" * 40_000 + ".com"):
        defang(text)
    assert time.perf_counter() - started < 2


def test_err_text_is_never_empty():
    assert err_text(TimeoutError()) == "TimeoutError" and err_text(ValueError("bad")) == "bad"


def test_clip_and_chunks():
    assert clip("short") == "short"
    assert clip("x" * 5000).endswith("\n" + CLIPPED)
    assert all(len(clip("x" * 5000, limit)) == limit for limit in (SAFE_LIMIT, 4096, 1024, 20))
    parts = chunks("\n".join(f"line {i}" for i in range(2000)), limit=500)
    assert all(len(p) <= 500 for p in parts) and "\n".join(parts).count("line ") == 2000
    assert chunks("y" * 1200, limit=500) == ["y" * 500, "y" * 500, "y" * 200]
    assert chunks("x" * 198 + "&amp;" + "y" * 10, limit=200) == ["x" * 198, "&amp;" + "y" * 10]
    assert chunks("x" * 198 + "<b>y</b>", limit=200) == ["x" * 198, "<b>y</b>"]
    assert chunks("a\n     \nb", limit=3) == ["a", "b"] and chunks("&amp;", limit=3) == ["&am", "p;"]


def test_clip_drops_an_entity_cut_before_its_semicolon_whatever_its_length():
    room = SAFE_LIMIT - len("\n" + CLIPPED)
    body = clip("x" * (room - 10) + "&#0000000065;" + "y" * 100).removesuffix("\n" + CLIPPED)
    assert body == "x" * (room - 10)
    assert clip("x" * (room - 6) + "&amp;" + "y" * 100).removesuffix("\n" + CLIPPED).endswith("x&amp;y")


def test_chunks_refuses_a_limit_that_would_never_finish():
    for limit in (0, -1):
        with pytest.raises(ValueError):
            chunks("a", limit=limit)
    assert chunks("ab", limit=1) == ["a", "b"]


def test_clip_never_cuts_telegram_html_in_half():
    text = "<b>" + "x" * 50 + '</b> <a href="https://ex.com/a">ссылка</a> Tom &amp; Jerry'
    for limit in range(40, len(text)):
        assert len(clip(text, limit)) <= limit
        body = clip(text, limit).removesuffix("\n" + CLIPPED)
        assert body.count("<b>") == body.count("</b>") and body.count("<a ") == body.count("</a>")
        assert not body.rstrip().endswith(("<", "&", "&amp"))


def test_clip_reads_the_tags_in_linear_time():
    import time
    started = time.perf_counter()
    for text in ("<a" * 60_000, "<i>" * 10_000 + "</b>" * 10_000):
        clip(text, len(text) - 1)
    assert time.perf_counter() - started < 1
    assert clip("<i>x<b>y<i>z</i>" + "w" * 30, 45) == "<i>x<b>y<i>z</i>" + "w" * 8 + "</b></i>\n" + CLIPPED


def test_the_clip_mark_is_in_the_chat_language():
    i18n.register("en", lambda: ({CLIPPED: "… (clipped)"}, {}))
    try:
        i18n.set_language("en")
        assert clip("z" * 5000).endswith("\n… (clipped)")
    finally:
        i18n.set_language("ru")


def test_clip_keeps_the_longest_cut_however_deep_the_tags():
    text = "<b>x" * 20_000
    body = clip(text, 40_000).removesuffix("\n" + CLIPPED)
    assert len(body) > 39_900 and body.count("<b>") == body.count("</b>")
    assert clip("xx<i>" * 50, 120) == "xx<i>" * 11 + "xx" + "</i>" * 11 + "\n" + CLIPPED


def test_plain():
    assert plain("<b>a</b> &lt;b&gt; &amp;amp;") == "a <b> &amp;"
    assert plain('<a href="https://x.y/?a=1&amp;b">тут</a>') == "тут (https://x.y/?a=1&b)"
    assert plain('<a href="https://x.y">https://x.y</a>') == "https://x.y"
    assert plain('<a href="https://x.y">тут</a>', links=False) == "тут"
    assert plain("<a href='https://x.y'>тут</a>") == plain('<a href = "https://x.y">тут</a>') == "тут (https://x.y)"
    assert plain("a < b <b>", False) == "a < b <b>" and plain("a < b") == "a < b"


def test_plain_is_linear():
    for hostile in ("<a" * 100_000, "<a>" * 100_000, '<a href="' * 100_000 + ">", "<" * 200_000, "&#" * 100_000,
                    "<a " + "href='" * 100_001 + ">", "<a" + " href" * 100_000 + ">"):
        started = time.perf_counter()
        plain(hostile)
        assert time.perf_counter() - started < 2
