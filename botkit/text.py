"""Someone else's text in a Telegram HTML message, and messages that fit.

clean() removes what redraws a line while staying invisible; esc() and
esc_attr() escape for the text and for an href; one_line() makes a stranger's
text one line; defang() keeps a quoted link readable but not clickable.
clip() cuts without breaking the HTML, chunks() splits without losing text.
"""

from __future__ import annotations

import html
import re

from botkit.i18n import t

TG_MESSAGE_LIMIT = 4096
SAFE_LIMIT = TG_MESSAGE_LIMIT - 100
# What clip() writes after a cut; Russian, the key of the bot's translation.
CLIPPED = "… (обрезано)"

# Characters that change how the rest of a line reads while staying invisible:
# direction overrides and isolates (U+202A–U+202E, U+2066–U+2069 — «exe.png»
# reads «gnp.exe»), zero-width and joiner marks (U+200B–U+200F, U+2060–U+2064),
# the byte-order mark and C0 controls other than newline and tab.
_INVISIBLE = dict.fromkeys([*range(0x202A, 0x202F), *range(0x2066, 0x206A), *range(0x200B, 0x2010),
                            *range(0x2060, 0x2065), 0xFEFF, 0x7F,
                            *(c for c in range(0x20) if c not in (0x09, 0x0A))])
# A URL, or a whole word of letters, digits, dots and hyphens (with what
# follows a slash); defang() breaks every dot of a word that holds a bare
# domain anywhere — Telegram links those too. A word is taken whole and
# never retried from inside: the time is linear in the length.
_LINKISH = re.compile(r"(?:https?://|www\.)\S+|(?<![\w.-])[\w.-]++(?:/\S*)?", re.IGNORECASE)
_SCHEME = re.compile(r"https?://|www\.", re.IGNORECASE)
_DOMAINISH = re.compile(r"[\w-]\.[a-z]{2,}+(?!\w)|www\.", re.IGNORECASE)
_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*+)[^>]*+>")
_HALF_ENTITY = re.compile(r"&#?\w*\Z")


def clean(value: object) -> str:
    """Someone else's text as it will be shown: no direction overrides, no
    zero-width marks, no control characters; None is empty."""
    return "" if value is None else str(value).translate(_INVISIBLE)


def esc(value: object) -> str:
    """For the text of a ParseMode.HTML message, cleaned first."""
    return html.escape(clean(value), quote=False)


def esc_attr(value: object) -> str:
    """esc() plus the double quote, for a value inside href="…"."""
    return esc(value).replace('"', "&quot;")


def one_line(value: object) -> str:
    """A stranger's text as ONE escaped line: it cannot draw lines that look
    like the bot's own."""
    text = "".join(ch if ch.isprintable() else " " for ch in clean(value))
    return esc(" ".join(text.split()))


def defang(text: object) -> str:
    """Quoted, untrusted text made safe to show: cleaned, and links readable
    but not clickable — https://evil.example/x → hxxps://evil[.]example/x.
    Telegram links every URL and bare domain whether or not previews are on."""

    def _one(match: re.Match) -> str:
        word = match.group(0)
        if _SCHEME.match(word):
            word = re.sub(r"^http", "hxxp", word, flags=re.IGNORECASE)
        elif not _DOMAINISH.search(word):
            return word
        return word.replace(".", "[.]")

    return _LINKISH.sub(_one, clean(text))


def err_text(e: BaseException) -> str:
    """Never empty: TimeoutError() and friends stringify to ''."""
    return str(e) or type(e).__name__


def clip(text: str, limit: int = SAFE_LIMIT) -> str:
    """Cut to the limit without breaking Telegram HTML: a tag or an entity
    cut in half is dropped and tags left open are closed — otherwise
    Telegram rejects the whole message («can't parse entities»)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if cut.rfind("<") > cut.rfind(">"):
        cut = cut[:cut.rfind("<")]
    cut = _HALF_ENTITY.sub("", cut)   # &amp or &#00000000 cut before its «;»
    open_tags: list[str] = []
    for m in _TAG.finditer(cut):
        name = m.group(2).lower()
        if not m.group(1):
            open_tags.append(name)
        elif name in open_tags:
            del open_tags[len(open_tags) - 1 - open_tags[::-1].index(name)]
    return cut.rstrip() + "".join(f"</{tag}>" for tag in reversed(open_tags)) + "\n" + t(CLIPPED)


def chunks(text: str, limit: int = SAFE_LIMIT) -> list[str]:
    """Split a long message on newlines into pieces of at most `limit`
    without losing any text (unlike clip). A newline where two pieces meet
    is not kept: Telegram trims every message and refuses an empty one."""
    if limit <= 0:
        raise ValueError(f"limit must be positive, got {limit}")
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    buf = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if buf:
                out.append(buf)
                buf = ""
            out.append(line[:limit])
            line = line[limit:]
        candidate = f"{buf}\n{line}" if buf else line
        if len(candidate) > limit:
            out.append(buf)
            buf = line
        else:
            buf = candidate
    if buf:
        out.append(buf)
    return out
