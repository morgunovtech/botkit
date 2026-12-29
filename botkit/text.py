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
TG_CAPTION_LIMIT = 1024      # under a picture
SAFE_LIMIT = TG_MESSAGE_LIMIT - 100
# What clip() writes after a cut; Russian, the key of the bot's translation.
CLIPPED = "… (обрезано)"

# Characters that change how the rest of a line reads while staying invisible:
# direction overrides, isolates and marks (U+202A–U+202E, U+2066–U+2069,
# U+200E, U+200F, U+061C — «exe.png» reads «gnp.exe»), zero-width marks
# (U+200B, U+200C, U+2060–U+2064), the byte-order mark, and the C0 and C1
# controls other than newline and tab. The line and paragraph separators
# become a newline. The joiner (U+200D) is _LONE_ZWJ's.
_INVISIBLE = {**dict.fromkeys([*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200B, 0x200C, 0x200E, 0x200F,
                               0x061C, *range(0x2060, 0x2065), 0xFEFF, *range(0x7F, 0xA0),
                               *(c for c in range(0x20) if c not in (0x09, 0x0A))]),
              0x2028: "\n", 0x2029: "\n"}
# The joiner stays only between two emoji, where it draws one picture out of
# several (a family, a flag); anywhere else it is one more invisible mark.
_EMOJI = "\u2190-\u2bff\U0001f000-\U0001faff"
_LONE_ZWJ = re.compile(f"(?<![{_EMOJI}\ufe0f])\u200d|\u200d(?![{_EMOJI}])")
# A URL, or a whole word of letters, digits, dots and hyphens with what
# follows a slash (a URL glued on included): defang() breaks every dot and
# scheme of a word that holds a URL or a bare domain anywhere — Telegram
# links those too. A word is taken whole and never retried from inside: the
# time is linear in the length. A bare domain ends in Latin letters or in one
# of the Cyrillic zones Telegram links without a scheme (the common TLDs of
# tdlib's MessageEntity.cpp): «выигрыш.рф» is a link, «ок.Как дела» is not.
_LINKISH = re.compile(r"(?:https?://|www\.)\S+|(?<![\w.-])[\w.-]++(?::?/\S*)?", re.IGNORECASE)
_DOMAINISH = re.compile(r"[\w-]\.(?:[a-z]{2,}+|бг|бел|дети|ею|католик|ком|мкд|мон|москва|онлайн|орг|рус|рф|сайт|срб"
                        r"|укр|қаз)(?!\w)|www\.|https?://", re.IGNORECASE)
_SCHEME = re.compile(r"http(?=s?://)", re.IGNORECASE)
_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*+)[^>]*+>")
_HREF = re.compile(r"""\bhref\s*=\s*(["'])(.*?)\1""", re.I | re.S)
_HALF_ENTITY = re.compile(r"&#?\w*\Z")


def clean(value: object) -> str:
    """Someone else's text as it will be shown: no direction overrides, no
    zero-width marks, no control characters; None is empty."""
    return "" if value is None else _LONE_ZWJ.sub("", str(value).translate(_INVISIBLE))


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
    Telegram links every URL and bare domain whether or not previews are on.
    Not escaped: esc() comes after. A @mention stays a mention."""

    def _one(match: re.Match) -> str:
        word = match.group(0)
        if not _DOMAINISH.search(word):
            return word
        return _SCHEME.sub("hxxp", word).replace(".", "[.]")

    return _LINKISH.sub(_one, clean(text))


def err_text(e: BaseException) -> str:
    """Never empty: TimeoutError() and friends stringify to ''."""
    return str(e) or type(e).__name__


def plain(text: str, is_html: bool = True, links: bool = True) -> str:
    """A Telegram HTML message as plain text: no tags, entities read back, and
    the address of a link after its words («сайт (https://…)») unless links is
    False or the words are the address. Not HTML — as it is."""
    if not is_html:
        return text
    out, at, url, words = [], 0, "", 0
    for m in _TAG.finditer(text, 0, text.rfind(">") + 1):
        out.append(text[at:m.start()])
        at = m.end()
        if m.group(2).lower() != "a":
            continue
        if not m.group(1):
            href = _HREF.search(m.group(0))
            url, words = href.group(2) if href else "", len(out)
        elif url:
            if links and "".join(out[words:]) != url:
                out.append(f" ({url})")
            url = ""
    return html.unescape("".join([*out, text[at:]]))


def _whole(cut: str) -> str:
    """Without the tag or the entity cut in half at its end."""
    if cut.rfind("<") > cut.rfind(">"):
        cut = cut[:cut.rfind("<")]
    return _HALF_ENTITY.sub("", cut)   # &amp or &#00000000 cut before its «;»


def _closers(cut: str) -> str:
    """The closing tags of what is left open, innermost first. Linear in the
    text: no tag can end past the last «>», so _TAG is not tried there (every
    «<» after it would scan to the end), and a closing tag takes the last open
    tag of its name from that name's own list, not by searching them all."""
    where: dict[str, list[int]] = {}   # a name → where each of its open tags starts
    for m in _TAG.finditer(cut, 0, cut.rfind(">") + 1):
        name = m.group(2).lower()
        if not m.group(1):
            where.setdefault(name, []).append(m.start())
        elif where.get(name):
            where[name].pop()
    return "".join(f"</{n}>" for _, n in sorted(((at, n) for n, ats in where.items() for at in ats), reverse=True))


def clip(text: str, limit: int = SAFE_LIMIT) -> str:
    """Cut to the limit without breaking Telegram HTML: a tag or an entity
    cut in half is dropped and tags left open are closed — otherwise
    Telegram rejects the whole message («can't parse entities»). The result,
    with the closing tags and the mark, is never longer than the limit
    (unless the limit is shorter than the mark alone). Linear in the text,
    however deep the tags: one pass notes what the closing tags cost after
    each tag, and the longest cut that pays for them is taken from the end."""
    if len(text) <= limit:
        return text
    mark = "\n" + t(CLIPPED)
    room = max(limit - len(mark), 0)
    head = text[:room]
    # The runs of text between whole tags: (start, end, length of the closing
    # tags a cut inside the run needs), counted as _closers() writes them.
    runs, start, need, open_tags = [], 0, 0, {}     # open_tags: a name → how many of it are open
    for m in _TAG.finditer(head, 0, head.rfind(">") + 1):
        runs.append((start, m.start(), need))
        name, start = m.group(2).lower(), m.end()
        step = 1 if not m.group(1) else -1 if open_tags.get(name) else 0   # a stray closing tag closes nothing
        open_tags[name] = open_tags.get(name, 0) + step
        need += step * (len(name) + 3)
    runs.append((start, len(head), need))
    # The last run that has room for its closing tags; run 0 needs none, so there
    # is one. _whole() and rstrip() only shorten a cut within its run: neither
    # goes back past a tag's «>», so the closing tags stay what was counted.
    end = next(min(end, room - need) for start, end, need in reversed(runs) if min(end, room - need) >= start)
    cut = _whole(head[:end]).rstrip()
    return cut + _closers(cut) + mark


def chunks(text: str, limit: int = SAFE_LIMIT) -> list[str]:
    """Split a long message on newlines into pieces of at most `limit`
    without losing any text (unlike clip). A newline where two pieces meet
    is not kept, and neither is a piece of nothing but spaces: Telegram trims
    every message and refuses an empty one. A line longer than the limit is
    cut, but not inside a tag or an entity — unless that tag or entity alone
    is longer than the limit: then it is cut, for no text is ever dropped. A
    tag that spans lines is not carried from one piece to the next — keep a
    tag on its line."""
    if limit <= 0:
        raise ValueError(f"limit must be positive, got {limit}")
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    buf = ""
    for line in text.split("\n"):
        while len(line) > limit:
            piece = _whole(line[:limit]) or line[:limit]
            out += [buf, piece]
            buf, line = "", line[len(piece):]
        candidate = f"{buf}\n{line}" if buf else line
        if len(candidate) > limit:
            out.append(buf)
            buf = line
        else:
            buf = candidate
    return [part for part in [*out, buf] if part.strip()]
