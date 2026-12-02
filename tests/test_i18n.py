"""The language switch, the fallback to Russian, plurals and durations."""

import pytest

from botkit import i18n


@pytest.fixture(autouse=True)
def english():
    calls = []

    def load():
        calls.append(1)
        return {"Сохранено": "Saved", "Сайт {label} лёг": "{label} is down"}, {"сайт": ("site", "sites")}

    i18n.register("en", load)
    yield calls
    i18n.set_language("ru")


def test_russian_is_the_source_and_the_loader_waits(english):
    assert i18n.language() == "ru" and i18n.t("Сохранено") == "Сохранено" and english == []
    assert set(i18n.languages()) >= {"ru", "en"}


def test_english_with_a_fallback_to_russian(english):
    i18n.set_language("en")
    assert english == [1] and i18n.language() == "en"
    assert i18n.t("Сохранено") == "Saved" and i18n.t("Сайт {label} лёг").format(label="a.example") == "a.example is down"
    assert i18n.t("Без перевода") == "Без перевода"


def test_unknown_language_changes_nothing():
    with pytest.raises(ValueError):
        i18n.set_language("de")
    assert i18n.language() == "ru"


@pytest.mark.parametrize("n, word", [(1, "сайт"), (2, "сайта"), (5, "сайтов"), (11, "сайтов"), (21, "сайт"),
                                     (112, "сайтов"), (-3, "сайта")])
def test_russian_plurals(n, word):
    assert i18n.plural(n, "сайт", "сайта", "сайтов") == word


def test_english_plurals_by_the_russian_singular():
    i18n.set_language("en")
    assert [i18n.plural(n, "сайт", "сайта", "сайтов") for n in (1, 2, -1)] == ["site", "sites", "site"]
    assert i18n.plural(2, "кот", "кота", "котов") == "котов"      # no entry: the Russian many-form


def test_durations_in_both_languages():
    assert [i18n.fmt_duration(m) for m in (12, 185, 60, 3060, 1440)] == ["12 мин", "3 ч 5 мин", "1 ч", "2 дн 3 ч", "1 дн"]
    i18n.set_language("en")
    assert i18n.fmt_duration(185) == "3 h 5 min" and i18n.fmt_duration(-5) == "0 min"
    assert i18n.fmt_duration(185, ("мин", "ч", "дн")) == "3 ч 5 мин"
