"""Interface language of a bot: Russian (the source) or English.

Every user-facing string is written in Russian in the bot's code and is the
lookup key of its own translation; the bot keeps its translations and
registers a loader for them. t() returns the text in the chosen language, and
a string without an entry falls back to Russian — each bot's tests render
every screen in English and fail on the first Cyrillic letter, so a key that
drifted from its entry is caught.

Module-level constants stay Russian and are translated where they are shown:
t() runs at render time, after set_language(). Usage: t("Сохранено");
t("Профиль: {url}").format(url=…) — the placeholders are part of the key;
for counts, plural(n, "сайт", "сайта", "сайтов") — the English forms are
looked up by the Russian singular.
"""

from __future__ import annotations

from collections.abc import Callable

Loader = Callable[[], tuple[dict[str, str], dict[str, tuple[str, str]]]]

DURATION_UNITS = {"ru": ("мин", "ч", "дн"), "en": ("min", "h", "d")}
_loaders: dict[str, Loader] = {"ru": lambda: ({}, {})}
_lang = "ru"
_strings: dict[str, str] = {}
_plurals: dict[str, tuple[str, str]] = {}


def register(lang: str, loader: Loader) -> None:
    """A language and where its strings come from: loader() returns
    (Russian text → translation, Russian singular → (singular, plural)). It is
    called only when the language is switched on."""
    _loaders[lang] = loader


def languages() -> tuple[str, ...]:
    return tuple(_loaders)


def set_language(lang: str) -> None:
    global _lang, _strings, _plurals
    if lang not in _loaders:
        raise ValueError(f"Unknown language: {lang}")
    _strings, _plurals = _loaders[lang]()
    _lang = lang


def language() -> str:
    return _lang


def t(text: str) -> str:
    """The text in the chat language; the Russian source when there is no translation."""
    return text if _lang == "ru" else _strings.get(text, text)


def plural_ru(n: int, one: str, few: str, many: str) -> str:
    """Russian numeral agreement: 1 символ, 2 символа, 5 символов."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def plural(n: int, one: str, few: str, many: str) -> str:
    """The noun form for n: Russian one/few/many, or the translation's
    singular/plural looked up by the Russian singular."""
    if _lang == "ru":
        return plural_ru(n, one, few, many)
    forms = _plurals.get(one)
    if forms:
        return forms[0] if abs(int(n)) == 1 else forms[1]
    return one if abs(int(n)) == 1 else many


def fmt_duration(minutes: float, units: tuple[str, str, str] | None = None) -> str:
    """'12 мин' · '3 ч 5 мин' · '2 дн 3 ч' — or '12 min' · '3 h 5 min' · '2 d 3 h'.
    units — the minute, hour and day words, when not the chat language's."""
    mins, hours, days = units or DURATION_UNITS.get(_lang, DURATION_UNITS["en"])
    m = max(0, round(minutes))
    if m < 60:
        return f"{m} {mins}"
    if m < 24 * 60:
        h, rest = divmod(m, 60)
        return f"{h} {hours} {rest} {mins}" if rest else f"{h} {hours}"
    d, rest = divmod(m, 24 * 60)
    h = rest // 60
    return f"{d} {days} {h} {hours}" if h else f"{d} {days}"
