"""The texts of a jar's classes beside those of a rebuild: what was lost, what was added, and whether a translation would be undone (104.74).
Used by `patch-jar-class`, `src-to-jar` and `rebuild-jar`."""
from __future__ import annotations

import re
from collections import Counter

from bridgeforge.translation_formats import _class_string_constants

_UNTRANSLATED = re.compile("[\u0400-\u04ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")  # Cyrillic, kana, Han, Hangul


def _texts(data: bytes) -> Counter:
    """A class's texts, each piece of a concatenation by itself: javac writes `"a " + n + " b"` as one recipe or as two strings.
    A damaged class is a ValueError, as half of a surrogate pair is."""
    try:
        constants = _class_string_constants(data)
    except (IndexError, KeyError) as exc:
        raise ValueError(f"its constant pool cannot be read: {exc}") from exc
    return Counter(piece for text in constants.values() for piece in re.split("[\x01\x02]", text) if piece.strip())


def text_changes(old: bytes, new: bytes) -> dict[str, list[str]]:
    """The texts of the jar's class that the rebuild lacks, and those it adds."""
    try:
        had, has = _texts(old), _texts(new)
    except ValueError as exc:  # half of a surrogate pair, as a regular expression over them holds
        return {"text_not_compared": [str(exc)]}
    return {key: texts for key, texts in (("text_lost", sorted((had - has).keys())), ("text_added", sorted((has - had).keys()))) if texts}


def _undone_translation(outer: str, old: list[bytes], new: list[bytes]) -> list[str]:
    """Why a class and its nested ones may not go in: the source would put the author's language back over a translation. Mirfak Parcel Service
    (2027-01-02): its `src/` is the author's Chinese, its jar the English translation, and a build of one corrected source passed every other
    check. Compared over the whole nest, as anonymous classes change places. An author's own edit of a Chinese text takes a Chinese one away,
    and an id that changes beside it is one word, so neither is refused."""
    try:
        had, has = (sum(map(_texts, side), Counter()) for side in (old, new))
    except ValueError:
        return []  # `text_changes` says so in the class's row
    foreign = sorted(text for text in has.keys() - had.keys() if _UNTRANSLATED.search(text))
    words = re.compile(r"[^\W\d_]" if not any(map(_UNTRANSLATED.search, had)) else r"[^\W\d_]\s+[^\W\d_]")  # a class with no such text: any word
    translated = sorted(text for text in had.keys() - has.keys() if not _UNTRANSLATED.search(text) and words.search(text))
    if not foreign or not translated:
        return []
    return [f"{outer}: the source brings back untranslated text ({foreign[0][:60]!r}) where the jar has {translated[0][:60]!r}: it would undo a "
            f"translation. Edit a source that holds the jar's text (or, if intended, name the class: --allow-untranslated {outer})"]


def undone_translations(old: dict[str, bytes], new: dict[str, bytes], allowed: list[str] | None = None) -> list[str]:
    """Why the classes of `new` may not replace those of `old` (both {class entry: bytes}), one line for each outer class whose translation
    would go. `allowed` names outer classes (path/Class or path.Class) that may."""
    nests: dict[str, list[str]] = {}
    for name in sorted(new):
        nests.setdefault(name.removesuffix(".class").partition("$")[0], []).append(name)
    named = {name.replace(".", "/") for name in allowed or []}
    return [why for outer, nest in nests.items() if outer not in named
            for why in _undone_translation(outer, [old[name] for name in nest if name in old], [new[name] for name in nest])]
