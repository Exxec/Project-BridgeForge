"""One order for releases of a mod: game version first, then the mod's own version (ROADMAP-3 106.3, review area 6 B1).

Four hand-written orders read versions by number alone: `corpus releases` put 0.8.2b (game 0.98) before V7d (0.7.2a) and 1.0
before 1.0-RC1, and `supersession` called 1.0 -> 1.0.0 a newer release and 1.66 (0.95.1a) newer than 1.6.6rc3 (0.98).
Version text is free text, so two releases can have no order a program knows: `compare_releases` then says UNCLEAR, and a
person decides.
"""
from __future__ import annotations

import re
from itertools import zip_longest

OLDER, SAME, NEWER, UNCLEAR = "OLDER", "SAME", "NEWER", "UNCLEAR"
# Within this module: the versions can be read both ways round (1.2 and 1.15). The game version does not settle that, for it may be
# a modpack's edit; it does settle UNCLEAR, where the texts name no order at all.
_TWO_READINGS = "TWO_READINGS"

_BF_SUFFIX = re.compile(r"\+bf[.\w]*$", re.IGNORECASE)
_OUR_EARLY_BUILD = re.compile(r"-0\.\d+[\w.-]*-revival(?:-r\d+)?$")
_DATE = re.compile(r"(?<![\d.])((?:19|20)\d\d)([-_.]?)(0\d|1[0-2])\2([0-3]\d)(?!\d)")  # 2025-07-06, 20260116
_BARE_DATE = re.compile(r"(?<![\d.])(\d{1,2})([-_./])(\d{1,2})\2((?:19|20)\d\d)(?!\d)")  # 15.03.2023, or 03/15/2023
_MONTHS = 12
_GAME_PREFIX = re.compile(r"\s*v?(0\.\d+(?:\.\d+)?)(a?)(?:-?RC\d+)?[-_ ]+v?(?=\d)", re.IGNORECASE)  # "0.95.1a-2.0"
_NUMBERS = re.compile(r"\d+(?:\.\d+)*")
# Runs of digits and of letters, a capital starting a new word: "fHijacked" is f and Hijacked, "BETA" and "SSS" stay whole.
_TOKEN = re.compile(r"\d+|[A-Z]{2,}(?![a-z])|[A-Z]?[a-z]+|[^\W\d_]")
# Before the release, in this order. "Pre-Alpha" is pre, then alpha: it stays before alpha and beta.
_PRE_RANK = {"dev": 0, "wip": 0, "pre": 1, "prerelease": 1, "alpha": 2, "beta": 3, "rc": 4}
_FIXES = frozenset({"hf", "hotfix", "fix", "patch"})
_NOISE = frozenset({"v", "ver", "version", "r", "rev", "release", "final", "initial", "public", "test", "in", "update"})
_END = (0,)  # sorts after a pre-release part (-1, ...) and before a letter (1, ...) or a hotfix (2, ...)
_NO_NUMBER = ((-1, 0),)


def is_our_build(version: str) -> bool:
    """A BridgeForge build, never an author's release: `+bf.N`, or an early build's "0.2.2-0.98a-revival-r13". An author
    may call a release "2.0 Revival"."""
    return any(pattern.search(str(version).strip()) for pattern in (_BF_SUFFIX, _OUR_EARLY_BUILD))


def _number(text: str) -> tuple[int, int]:
    """One part of a dotted version. "07" is a decimal place written out (1.07 comes before 1.1), "10" follows "9"."""
    return (0, int(text)) if len(text) > 1 and text.startswith("0") else (int(text), 0)


def _numbers(text: str) -> tuple[tuple[int, int], ...]:
    found = [_number(part) for part in text.split(".")]
    while len(found) > 1 and found[-1] == (0, 0):  # 1.0.0 is 1.0
        found.pop()
    return tuple(found)


def _is_letter(word: str, before: str) -> bool:
    """The letter of 6.9a, 1.0.b, 1.18.3af or 1.999999ggg: short, and joined to the number before it."""
    return (not before or before in "0123456789.") and word.isascii() and (len(word) <= 2 or len(set(word)) == 1)


def _date_readings(date: re.Match) -> set[bool]:
    """The ways a bare date can be read, as `month_first`: 15.03.2023 one way, 02.04.2023 both."""
    first, second = int(date.group(1)), int(date.group(3))
    return {month_first for month_first, month in ((False, second), (True, first)) if 1 <= month <= _MONTHS}


def _year_first(date: re.Match, month_first: bool) -> str:
    first, second = date.group(1).zfill(2), date.group(3).zfill(2)
    readings = _date_readings(date)
    month_first = month_first if month_first in readings else True in readings
    return f"{date.group(4)}.{first}.{second}" if month_first else f"{date.group(4)}.{second}.{first}"


def _read(version: str, month_first: bool = False) -> tuple[tuple, tuple, tuple]:
    """(numbers, the parts after them, the rest): the first two have a known order, a word in the rest ("Gramada") has none."""
    text = _DATE.sub(r"\1.\3.\4", _BF_SUFFIX.sub("", str(version).strip()))
    text = _BARE_DATE.sub(lambda date: _year_first(date, month_first), text)
    main = _NUMBERS.search(text)
    if main is None:
        return _NO_NUMBER, (_END,), tuple((1, (0, 0), w.lower()) for w in _TOKEN.findall(text))
    lead = [w.lower() for w in _TOKEN.findall(text[:main.start()])]
    parts: list[tuple[int, int, str, list]] = [(-1, _PRE_RANK[w], "", []) for w in lead if w in _PRE_RANK]  # "Alpha 0.08"
    rest: list = [w for w in lead if w not in _PRE_RANK and w not in _NOISE]
    tail, numbers = text[main.end():], None  # `numbers`: the list a number belongs to, that of the part it follows ("rc4.8")
    for token in _TOKEN.finditer(tail):
        word = token.group().lower()
        if word.isdigit():
            numbers = rest if numbers is None else numbers
            numbers.append(_number(word))
        elif word in _PRE_RANK or word in _FIXES or (numbers is not rest and _is_letter(word, tail[:token.start()][-1:])):
            parts.append((-1, _PRE_RANK[word], "", []) if word in _PRE_RANK else (2, 0, "", []) if word in _FIXES
                         else (1, len(word), word, []))
            numbers = parts[-1][3]
        elif word not in _NOISE:
            rest.append(word)
            numbers = rest
    return (_numbers(main.group()), (*((*part[:3], tuple(part[3])) for part in parts), _END),
            tuple((1, (0, 0), item) if isinstance(item, str) else (0, item, "") for item in rest))


def mod_version_key(text: str) -> tuple:
    """A sort key: 1.9 < 1.10, 1.0-RC1 < 1.0 == v1.0.0 < 1.0a < 1.0b, `+bf.N` dropped; a text without a number comes first.
    Good for sorting a list. Words are put in some fixed order; whether that order means anything `compare_releases` says."""
    return _read(text)


def has_number(text: str) -> bool:
    return _read(text)[0] != _NO_NUMBER


def game_version_key(text: str) -> tuple[int, str] | None:
    """The game release a mod declares, None when it names none. Read as a decimal, for that is how the game was numbered:
    0.51a, 0.54.1a, 0.6a, 0.62a (0.6.2a), 0.65a, 0.9.1a (also written 0.91a), 0.95a, 0.98a, 0.98.5a. The RC is left out: the
    launcher matches the base version (`game_version.base_version`), and 0.98 names no RC at all."""
    found = re.search(r"(\d+)((?:\s*\.\s*\d+)+)", str(text or ""))
    return (int(found.group(1)), re.sub(r"\D", "", found.group(2)).rstrip("0")) if found else None


def _compare(a, b) -> str:
    return SAME if a == b else OLDER if a < b else NEWER


def _compare_dates(a: str, b: str) -> str | None:
    """The order of two texts of which one or both hold a bare date, or _TWO_READINGS; None when an ordinary comparison will do."""
    a_date, b_date = _BARE_DATE.search(a), _BARE_DATE.search(b)
    if a_date is None and b_date is None:
        return None
    if a_date is None or b_date is None:
        return _TWO_READINGS if any(date and len(_date_readings(date)) != 1 for date in (a_date, b_date)) else None
    common = _date_readings(a_date) & _date_readings(b_date)
    if not common:
        return None  # 15.03.2023 and 03.15.2023: each can be read in one way only
    orders = {month_first: _compare(_read(a, month_first), _read(b, month_first)) for month_first in common}
    if "." in (a_date.group(2), b_date.group(2)):  # with dots the day comes first; 05-01-2024 is written both ways
        return orders.get(False, orders.get(True))
    return next(iter(orders.values())) if len(set(orders.values())) == 1 else _TWO_READINGS


def _is_date(read: tuple) -> bool:
    return len(read[0]) >= 3 and 1990 <= read[0][0][0] <= 2099


def _decimal_or_count(a: str, b: str) -> bool:
    """1.2 and 1.15: 15 follows 2, or .15 comes before .2. Only two-part versions of one major version can be read both ways, and
    the plain next number (1.9, 1.10) is a count."""
    parts = [found.group().split(".") if (found := _NUMBERS.search(text)) else [] for text in (a, b)]
    if [len(one) for one in parts] != [2, 2] or int(parts[0][0]) != int(parts[1][0]):
        return False
    low, high = sorted((one[1] for one in parts), key=int)
    if low.startswith("0") or high.startswith("0") or int(high) <= int(low) + 1:
        return False
    return low.rstrip("0") >= high.rstrip("0")


def _maybe_beta(read: tuple, other: tuple) -> bool:
    """1.0b2 beside 1.0 or 1.0-RC1: beta 2 of it, or a later fix. Beside 1.0a or 1.0b4 the letters order."""
    first, against = read[1][0], other[1][0]
    return first[0] == 1 and first[2] in ("a", "b") and bool(first[3]) and against[0] != 1


def _compare_mod_versions(a: str, b: str) -> str:
    a, b = _BF_SUFFIX.sub("", str(a).strip()), _BF_SUFFIX.sub("", str(b).strip())
    a_key, b_key = _read(a), _read(b)
    if _NO_NUMBER in (a_key[0], b_key[0]):
        return UNCLEAR  # "final" beside "final", or no version at all: nothing says it is the same release
    if a.lower() == b.lower():
        return SAME
    by_date = _compare_dates(a, b)
    if by_date is not None:
        return by_date
    if a_key == b_key:
        return SAME
    if _is_date(a_key) != _is_date(b_key):
        return UNCLEAR
    if _decimal_or_count(a, b) or (a_key[0] == b_key[0] and (_maybe_beta(a_key, b_key) or _maybe_beta(b_key, a_key))):
        return _TWO_READINGS
    if a_key[:2] == b_key[:2]:  # only the rest differs: "0.9 C-4-2" and "0.9 C-4-3" have an order, "2.5" and "2.5 Gramada" none
        differing = [pair for pair in zip_longest(a_key[2], b_key[2]) if pair[0] != pair[1]]
        compared = differing if None in differing[0] else differing[:1]  # a longer rest must go on in numbers alone
        if any(item is not None and item[0] == 1 for pair in compared for item in pair):
            return UNCLEAR
    return _compare(a_key, b_key)


def _compare_without_game(a_version: str, a_game: str, b_version: str, b_game: str) -> str:
    """The mod versions' order, a game version written before one ("0.95.1a-2.0") left out. A prefix that names another game than
    the copy declares could be either."""
    texts, games = [str(a_version), str(b_version)], [game_version_key(a_game), game_version_key(b_game)]
    found = [_GAME_PREFIX.match(text) for text in texts]
    prefixes = [game_version_key(match.group(1)) if match else None for match in found]
    if prefixes[0] != prefixes[1]:
        for own, match in enumerate(found):
            if match and prefixes[own] == games[own]:
                texts[own] = texts[own][match.end():]
            elif match and (match.group(2) or prefixes[own] == games[1 - own]):
                return _TWO_READINGS
    elif found[0] and found[1]:
        texts = [text[match.end():] for text, match in zip(texts, found) if match]
    return _compare_mod_versions(*texts)


def compare_releases(a_version: str, a_game: str, b_version: str, b_game: str) -> str:
    """How release a stands to release b: OLDER, SAME, NEWER or UNCLEAR.

    The game version orders first; where both declare the same one, or one declares none, the mod version decides. UNCLEAR when
    the two orders disagree (a modpack edited `gameVersion`, or the author restarted the numbering), or when neither knows. The
    same mod version is the same release, whatever game version a copy of it declares."""
    by_mod = _compare_without_game(a_version, a_game, b_version, b_game)
    if by_mod == _TWO_READINGS:
        return UNCLEAR
    a_key, b_key = game_version_key(a_game), game_version_key(b_game)
    if a_key is not None and a_key == b_key and str(a_version).strip().lower() == str(b_version).strip().lower() not in ("", "unversioned"):
        return SAME  # "tupac fan club" twice for one game: two copies of one download
    if a_key is None or b_key is None or a_key == b_key or by_mod == SAME:
        return by_mod
    by_game = _compare(a_key, b_key)
    return by_game if by_mod in (by_game, UNCLEAR) else UNCLEAR
