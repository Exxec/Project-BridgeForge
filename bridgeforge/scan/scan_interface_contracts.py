"""Source classes that implement a game interface without a method the target requires (split out of scan_sources.py, 106.3)."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..models import ScanResult
from .scan_common import CUSTOM_DIALOG_DELEGATE_PATTERN, CUSTOM_UI_PLUGIN_PATTERN, TARGET_INTERFACE_CONTRACTS, _INTERFACE_BASE_CLASSES
from .scan_javatext import _blank_java_comments
from .scan_supertypes import SourceType, own_members, source_supertypes, source_types, types_in, unseen_superclass


_BUTTON_PRESSED = re.compile(r"\bbuttonPressed\s*\(")
_PANEL_BASE = "BaseCustomUIPanelPlugin"  # has every method of CustomUIPanelPlugin (javap of RC10, 2026-12-28)
Types = Mapping[str, list[SourceType]]


def _inherits(one: SourceType, method: re.Pattern, base: str | None, types: Types) -> bool:
    """A supertype has the method: the game's `base` class, or a class of the mod in its own body."""
    parents = source_supertypes(one, types)
    return base in parents or any(method.search(own_members(other)) for name in parents for other in types.get(name, []))


def _left_without(one: SourceType, name: str, method: re.Pattern, base: str | None, types: Types) -> list[str]:
    """The concrete classes that lack the method because abstract `one` does: `class Sub extends Base {}` names no interface, so no
    other check reads it. `one` itself when it still has the method in its old form and the mod shows no concrete subclass."""
    subclasses = [other for others in types.values() for other in others
                  if other.kind == "class" and not other.abstract and one.name in source_supertypes(other, types)]
    lacking = [sub.name for sub in subclasses if not method.search(own_members(sub)) and not _inherits(sub, method, base, types)]
    if not subclasses and name and re.search(rf"\b{name}\s*\(", own_members(one)):
        return [one.name]
    return sorted(set(lacking))


def _lacking(one: SourceType, name: str, method: re.Pattern, base: str | None, types: Types) -> list[str]:
    """The names of the classes left without the method by this implementer: itself, or an abstract class's subclasses."""
    if _inherits(one, method, base, types):
        return []
    return _left_without(one, name, method, base, types) if one.abstract else [one.name]


def _has_itself(one: SourceType) -> str:
    """Where a type may have the method: its own members, and for an enum the bodies of its constants."""
    return one.text[one.body:_closing_brace(one.text, one.body - 1)] if one.kind == "enum" else own_members(one)


_ANONYMOUS = re.compile(r"\bnew\s+[\w.]+\s*\(\s*\)\s*\{")


def _anonymous_without(blank: str, interface: str, method: re.Pattern) -> int:
    """How many `new Interface() { ... }` bodies of the source lack the method."""
    bodies = (match.end() - 1 for match in re.finditer(rf"\bnew\s+(?:[\w.]+\.)?{interface}\s*\(\s*\)\s*\{{", blank))
    return sum(1 for opening in bodies if not method.search(blank, opening, _closing_brace(blank, opening) + 1 or len(blank)))


def _scan_interface_contracts(root: Path, text: str, relative: str, result: ScanResult) -> None:
    """The three contract findings of one source. A commented-out method is not there, an interface may stand anywhere in the
    `implements` list, and an abstract class may leave a method to its subclasses, if they have it (RC8-67; review 106.3 area 3,
    2026-12-28)."""
    if not re.search(r"\bimplements\b|\bCustomUIPanelPlugin\b", text) and not _ANONYMOUS.search(text):
        return
    blank = _blank_java_comments(text, strings=True)
    declared = types_in(text)
    for contract_id, contract in TARGET_INTERFACE_CONTRACTS.items():
        interface, method = contract.get("interface", contract_id), contract["method"]
        anonymous = _anonymous_without(blank, interface, method)
        named = contract["implements"].search(blank) is not None
        if not named and not anonymous:
            continue
        # Each class by its own body: one with the method says nothing of another in the same file (106.3, 2026-12-31).
        implementers = [one for one in declared if interface in one.interfaces and not method.search(_has_itself(one))]
        if method.search(blank) and not implementers and not anonymous:
            continue
        # A class extending RC8's base class inherits the method (javap 2026-10-05: BaseHullMod has
        # showInRefitScreenModPickerFor/isSModEffectAPenalty, BaseShipSystemScript all six overrides).
        # Grytpype & Moriarty's hull mods "extends BaseHullMod implements HullModEffect" were flagged.
        base = _INTERFACE_BASE_CLASSES.get(interface)
        if not implementers and not anonymous and base and re.search(r"\bextends\s+(?:[\w.]+\.)?" + base + r"\b", blank):
            continue
        types = source_types(root) if implementers else {}
        old_name = contract_id.partition(".")[2]
        lacking = [name for one in implementers for name in _lacking(one, old_name, method, base, types)]
        if implementers and not lacking and not anonymous:
            continue
        inheriting = sorted(set(lacking) - {one.name for one in implementers})
        # A class the mod holds no source of may have the method, as in `custom_ui_blocks_without_callback`; until 106.3 the fixer then
        # wrote a default over what a library's hull mod base returns.
        judged = [(one, _lacking(one, old_name, method, base, types)) for one in implementers]
        unseen = sorted({parent for one, names in judged if names and (parent := unseen_superclass(one, types, base))})
        sure = anonymous > 0 or any(names and not unseen_superclass(one, types, base) for one, names in judged)
        result.add(
            id="target-interface-method-missing",
            category="source-api",
            severity="critical" if sure else "medium",
            classification="MANUAL" if sure else "UNKNOWN",
            confidence="DETERMINISTIC" if sure else "LOW",
            explanation=(f"This source implements Starsector's {interface} but lacks the 0.98a-required {contract['signature']}. It will fail Janino/Javac loading before the mod can start. {contract['suggestion']}" if sure
                         else f"This source implements Starsector's {interface} and does not show the 0.98a-required {contract['signature']}, but it extends {', '.join(unseen)}, whose source the mod does not hold and which may have it. Read that class, or compile against it."),
            file=relative,
            evidence=[interface, contract["signature"], *first_items([f"subclass:{name}" for name in inheriting], 5), *([f"anonymous:{anonymous}"] if anonymous else []), *[f"superclass-not-seen:{name}" for name in unseen]],
        )
    panels = custom_ui_blocks_without_callback(root, blank)
    if panels:
        unseen = sorted({panel.superclass for panel in panels if panel.superclass})
        result.add(
            id="missing-custom-ui-button-pressed-callback",
            category="source-api",
            severity="high",
            classification="REVIEW",
            confidence="HIGH",
            explanation="CustomUIPanelPlugin implementations in 0.98a require buttonPressed(Object). Add a no-op callback when the panel has no button handling, then runtime-test the UI.",
            file=relative,
            evidence=[f"{len(panels)} plugin block(s) missing buttonPressed(Object)", *[f"superclass-not-seen:{name}" for name in unseen]],
        )
    if CUSTOM_DIALOG_DELEGATE_PATTERN.search(blank) and re.search(r"\bcreateCustomDialog\s*\(\s*(?:final\s+)?(?:[\w.]+\.)?CustomPanelAPI\s+\w+\s*\)", blank):
        result.add(
            id="legacy-custom-dialog-delegate-signature",
            category="source-api",
            severity="high",
            classification="REVIEW",
            confidence="HIGH",
            explanation="CustomDialogDelegate#createCustomDialog now receives CustomDialogCallback in 0.98a. Update the signature and preserve any required callback behavior before runtime-testing the dialog.",
            file=relative,
            evidence=["createCustomDialog(CustomPanelAPI)"],
        )


@dataclass(frozen=True)
class PanelBlock:
    opening: int  # the offset of its `{`, or -1
    closing: int  # that of its `}`, or -1 when the braces do not balance
    superclass: str | None  # a class it extends that the mod holds no source of: it may have the method


def custom_ui_blocks_without_callback(root: Path, blank: str) -> list[PanelBlock]:
    """The CustomUIPanelPlugin blocks of one source that lack the 0.98a button callback, for the scan and its fixer.

    A block is judged by itself, not by its file: an anonymous plugin can lack the callback another one in the file defines. A
    named class that inherits it (`BaseCustomUIPanelPlugin`, or a class of the mod) lacks nothing: an empty one added there would
    replace a working handler (review 106.3 area 3, 2026-12-28). `blank` has comments and strings blanked."""
    found = []
    declared = {one.body - 1: one for one in types_in(blank)}
    for match in CUSTOM_UI_PLUGIN_PATTERN.finditer(blank):
        opening = match.end() - 1 if blank[match.end() - 1] == "{" else blank.find("{", match.end())
        closing = _closing_brace(blank, opening)
        if opening >= 0 and _BUTTON_PRESSED.search(blank[opening:closing + 1] if closing >= 0 else blank[opening:]):
            continue
        one = declared.get(opening)
        types = source_types(root) if one else {}
        if one and not _lacking(one, "", _BUTTON_PRESSED, _PANEL_BASE, types):
            continue
        found.append(PanelBlock(opening, closing, unseen_superclass(one, types, _PANEL_BASE) if one else None))
    return found


def _closing_brace(blank: str, opening: int) -> int:
    depth = 0
    for index in range(opening, len(blank)) if opening >= 0 else ():
        depth += {"{": 1, "}": -1}.get(blank[index], 0)
        if depth == 0:
            return index
    return -1
