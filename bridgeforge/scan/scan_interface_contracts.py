"""Source classes that implement a game interface without a method the target requires (split out of scan_sources.py, 106.3)."""
from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from ..models import ScanResult
from .scan_common import CUSTOM_DIALOG_DELEGATE_PATTERN, CUSTOM_UI_PLUGIN_PATTERN, TARGET_INTERFACE_CONTRACTS, _INTERFACE_BASE_CLASSES
from .scan_javatext import _blank_java_comments
from .scan_supertypes import SourceType, source_supertypes, source_types, types_in


def _own_parent_supplies(declared: list[SourceType], method: re.Pattern, types: Mapping[str, list[SourceType]]) -> bool:
    """A supertype of the mod's own, in another file, has the method: the class inherits it."""
    parents = {name for one in declared for name in source_supertypes(one, types)}
    return any(method.search(other.text) for name in parents for other in types.get(name, []))


def _scan_interface_contracts(root: Path, text: str, relative: str, result: ScanResult) -> None:
    """The three contract findings of one source. A commented-out method is not there, an interface may stand anywhere in the
    `implements` list, and an abstract class may leave a method to its subclasses (RC8-67; review 106.3 area 3, 2026-12-28)."""
    if not re.search(r"\bimplements\b|\bCustomUIPanelPlugin\b", text):
        return
    blank = _blank_java_comments(text, strings=True)
    declared = types_in(text)
    for contract_id, contract in TARGET_INTERFACE_CONTRACTS.items():
        if not contract["implements"].search(blank) or contract["method"].search(blank):
            continue
        interface = contract.get("interface", contract_id)
        implementers = [one for one in declared if interface in one.interfaces]
        if implementers and all(one.abstract for one in implementers):
            continue
        # A class extending RC8's base class inherits the method (javap 2026-10-05: BaseHullMod has
        # showInRefitScreenModPickerFor/isSModEffectAPenalty, BaseShipSystemScript all six overrides).
        # Grytpype & Moriarty's hull mods "extends BaseHullMod implements HullModEffect" were flagged.
        base = _INTERFACE_BASE_CLASSES.get(interface)
        if base and re.search(r"\bextends\s+(?:[\w.]+\.)?" + base + r"\b", blank):
            continue
        types = source_types(root)
        if base and any(base in source_supertypes(one, types) for one in implementers):
            continue
        if _own_parent_supplies(implementers, contract["method"], types):
            continue
        result.add(
            id="target-interface-method-missing",
            category="source-api",
            severity="critical",
            classification="MANUAL",
            confidence="DETERMINISTIC",
            explanation=f"This source implements Starsector's {interface} but lacks the 0.98a-required {contract['signature']}. It will fail Janino/Javac loading before the mod can start. {contract['suggestion']}",
            file=relative,
            evidence=[interface, contract["signature"]],
        )
    missing_callbacks = _custom_ui_plugins_missing_button_callback(blank)
    if missing_callbacks:
        result.add(
            id="missing-custom-ui-button-pressed-callback",
            category="source-api",
            severity="high",
            classification="REVIEW",
            confidence="HIGH",
            explanation="CustomUIPanelPlugin implementations in 0.98a require buttonPressed(Object). Add a no-op callback when the panel has no button handling, then runtime-test the UI.",
            file=relative,
            evidence=[f"{missing_callbacks} plugin block(s) missing buttonPressed(Object)"],
        )
    if CUSTOM_DIALOG_DELEGATE_PATTERN.search(blank) and re.search(r"\bcreateCustomDialog\s*\(\s*CustomPanelAPI\s+\w+\s*\)", blank):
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


def _custom_ui_plugins_missing_button_callback(text: str) -> int:
    """Return plugin blocks that lack the 0.98a button callback.

    This is deliberately brace-aware rather than file-wide: an anonymous
    plugin can be missing the callback even when another implementation in the
    same source file defines one. `text` has comments and strings blanked. Java parsing is not required for this narrow
    structural check, and an unmatched brace simply leaves that block for
    manual review.
    """
    missing = 0
    for match in CUSTOM_UI_PLUGIN_PATTERN.finditer(text):
        opening = match.end() - 1 if text[match.end() - 1] == "{" else text.find("{", match.end())
        if opening < 0:
            missing += 1
            continue
        depth = 0
        closing = -1
        for index in range(opening, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    closing = index
                    break
        block = text[opening: closing + 1] if closing >= 0 else text[opening:]
        if not re.search(r"\bbuttonPressed\s*\(", block):
            missing += 1
    return missing
