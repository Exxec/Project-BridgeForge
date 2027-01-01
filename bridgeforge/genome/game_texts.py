"""The texts of `data/strings/strings.json` a gene's code shows (ROADMAP-3 106.3, second review of area 5).

`SettingsAPI.getString(category, id)` reads them. A text the carrier lacks stops nothing: the player reads "Missing string: [tip]"
where the text belongs (RC8-106). Each text is a need, not a member, like the sounds of combat_needs.py: other code of the donor may show the same text
and no scan would notice it gone.

Many mods read their texts through a helper, `txt("tip")`, whose call names no constant id. Then a text counts when its category
and its id are both literals of the gene's code, and a suspect says that the call was not followed.

Only the game's own `getString` counts. LunaLib's `LunaSettings` and MagicLib's `MagicSettings` have one with the same two arguments, which
reads a mod's settings (javap of LunaLib 2.1.0 and MagicLib 1.6.4, 2026-12-29).
A text nobody defines is a suspect, not a missing part: it stops nothing in the game, so it must not stop a composition.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

from bridgeforge.scan.scan_javatext import _blank_java_comments, _call_argument_count

STRINGS_FILE = "data/strings/strings.json"
_CALL = re.compile(r"\.\s*getString\s*(?=\()")
_GETTER_BEFORE = re.compile(r"\bgetSettings\s*\(\s*\)\s*\Z")
_NAME_BEFORE = re.compile(r"(\w+)\s*\Z")
_SETTINGS_VARIABLE = re.compile(r"\bSettingsAPI\s+(\w+)")
_SETTINGS_LIBRARIES = frozenset({"LunaSettings", "MagicSettings"})
_NEAR = 200  # characters before a call that are searched for its receiver
_CONSTANT_CALL = re.compile(r'\(\s*(?:"([^"\\]+)"|([A-Za-z_][\w.]*))\s*,\s*(?:"([^"\\]+)"|([A-Za-z_][\w.]*))\s*\)')
_DESCRIPTOR = "(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;"
Pair = tuple[str, str]


def settings_variables(code: str) -> set[str]:
    return set(_SETTINGS_VARIABLE.findall(code))


def settings_receiver(code: str, dot: int, variables: set[str]) -> bool | None:
    """Whether the call whose dot stands at `dot` is SettingsAPI's: False for a known settings library or the class's own
    method, None when the receiver is not known."""
    before = code[max(0, dot - _NEAR):dot]
    if _GETTER_BEFORE.search(before):
        return True
    name = _NAME_BEFORE.search(before)
    if name is None:
        return None
    if name.group(1) in variables:
        return True
    return False if name.group(1) in _SETTINGS_LIBRARIES or name.group(1) == "this" else None


def texts_read_by_source(text: str, constants) -> tuple[set[Pair], bool]:
    """({(category, id)} the source reads by constants (`constants.get(name)`), whether it reads others or may: a call on a receiver nobody knows)."""
    code = _blank_java_comments(text)
    pairs, computed = set(), False
    variables = settings_variables(code)
    for match in _CALL.finditer(code):
        ours = settings_receiver(code, match.start(), variables)
        if ours is False:
            continue
        call = _CONSTANT_CALL.match(code, match.end())
        if call is None:
            computed = computed or _call_argument_count(_blank_java_comments(text, strings=True), match.end()) == 2
            continue
        category = call.group(1) or constants.get(call.group(2))
        ident = call.group(3) or constants.get(call.group(4))
        if category and ident and ours:
            pairs.add((category, ident))
        else:
            computed = True
    return pairs, computed


def texts_read_by_class(data: bytes) -> tuple[set[Pair], bool]:
    """As `texts_read_by_source`, for a compiled class: the two constants pushed right before the call. Code that cannot be read
    counts as reading others: what it shows is not known."""
    from bridgeforge.atlas.atlas_classfile import ClassFormatError, instructions, iter_method_code, jump_targets

    pairs: set[Pair] = set()
    computed = False
    try:
        methods = iter_method_code(data)
    except ClassFormatError:
        return set(), True
    for _owner, _method, code, pool, _params in methods:
        try:
            steps, targets = instructions(code), jump_targets(code)
            for i, (pc, op, arg) in enumerate(steps):
                if op not in (0xb6, 0xb9) or pool.member(arg)[1:] != ("getString", _DESCRIPTOR) or not pool.member(arg)[0].endswith("SettingsAPI"):
                    continue
                pushed = [pool.string(step[2]) if step[1] in (0x12, 0x13) else None for step in steps[max(0, i - 2):i]]
                category, ident = pushed if len(pushed) == 2 else (None, None)
                if category and ident and pc not in targets and steps[i - 1][0] not in targets:
                    pairs.add((category, ident))
                else:
                    computed = True
        except (ClassFormatError, struct.error, IndexError, KeyError):
            computed = True
    return pairs, computed


def _texts(root: Path | None) -> dict[Pair, str]:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    path = Path(root) / STRINGS_FILE if root else None
    data = _load_lenient_json_file(path) if path is not None and path.is_file() else None
    return {(category, ident): value for category, block in (data.items() if isinstance(data, dict) else ())
            if isinstance(block, dict) for ident, value in block.items() if isinstance(value, str)}


def text_needs(root: Path, pairs: set[Pair], computed: list[str], literals: set[str], vanilla_core: Path | None) -> dict:
    """{"donor", "vanilla", "suspects"}. `computed`: the members with a call whose texts are built at run time."""
    from bridgeforge.genome.closure import pointer

    result: dict[str, list] = {"donor": [], "vanilla": [], "suspects": []}
    if not pairs and not computed:
        return result
    own, core = _texts(root), _texts(vanilla_core)
    guessed = {pair for pair in own if pair[0] in literals and pair[1] in literals} if computed else set()
    for category, ident in sorted(pairs | guessed):
        if (category, ident) in own:
            result["donor"].append(f"{STRINGS_FILE}#{pointer(category)}{pointer(ident)}")
        elif (category, ident) in core:
            result["vanilla"].append(f"string:{category}/{ident}")
        else:
            where = "in neither the mod's nor the core's" if vanilla_core is not None else "not in the mod's own (without the core, the game's cannot be read)"
            result["suspects"].append({"path": f"{STRINGS_FILE}#{pointer(category)}{pointer(ident)}", "mentions": [ident], "reason":
                                       f"a text a member script shows, {where} strings.json: undefined, the player reads \"Missing string: "
                                       f"[{ident}]\" and nothing stops (RC8-106)"})
    if own:
        result["suspects"] += [{"path": path, "mentions": [], "reason": "shows texts of strings.json whose category or id it builds at run time, or calls a getString that may not be the game's, or its code could not be read: "
                               f"the {len(guessed)} whose category and id both stand in the gene's code are carried, any other is not"}
                              for path in computed]
    return result


__all__ = ["STRINGS_FILE", "settings_receiver", "settings_variables", "text_needs", "texts_read_by_class", "texts_read_by_source"]
