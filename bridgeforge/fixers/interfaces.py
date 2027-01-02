from __future__ import annotations
import re
from pathlib import Path
from bridgeforge.scan.scan_interface_contracts import custom_ui_blocks_without_callback
from bridgeforge.scan.scanner import _blank_java_comments
from .common import FileChange, FixerError, _decode, _encode, _findings_of


# ---------------------------------------------------------------------------
# Fixer: target-interface-method-missing (loose scripts only)
# ---------------------------------------------------------------------------

# RC8 defaults, read from starfarer.api.jar with javap (2026-09-14): BaseShipSystemScript returns -1f /
# -1 / null ("no override", i.e. what a pre-0.95 script did implicitly). Fully qualified types avoid
# touching imports.
_SHIP_SYSTEM_DEFAULTS = (
    ("getActiveOverride", "public float getActiveOverride(com.fs.starfarer.api.combat.ShipAPI ship) { return -1f; }"),
    ("getInOverride", "public float getInOverride(com.fs.starfarer.api.combat.ShipAPI ship) { return -1f; }"),
    ("getOutOverride", "public float getOutOverride(com.fs.starfarer.api.combat.ShipAPI ship) { return -1f; }"),
    ("getRegenOverride", "public float getRegenOverride(com.fs.starfarer.api.combat.ShipAPI ship) { return -1f; }"),
    ("getUsesOverride", "public int getUsesOverride(com.fs.starfarer.api.combat.ShipAPI ship) { return -1; }"),
    ("getDisplayNameOverride", "public String getDisplayNameOverride(com.fs.starfarer.api.plugins.ShipSystemStatsScript.State state, float effectLevel) { return null; }"),
)
# RC8 defaults for HullModEffect, read from starfarer.api.jar/BaseHullMod with javap (2026-09-14,
# 2026-09-22): showInRefitScreenModPickerFor defaults to visible; isSModEffectAPenalty defaults to
# false (an S-mod of this hullmod is a bonus, not a penalty).
_HULL_MOD_EFFECT_DEFAULTS = (
    ("showInRefitScreenModPickerFor", "public boolean showInRefitScreenModPickerFor(com.fs.starfarer.api.combat.ShipAPI ship) { return true; }"),
    ("isSModEffectAPenalty", "public boolean isSModEffectAPenalty() { return false; }"),
)


def _body_span(blank: str, header_at: int) -> tuple[int, int] | None:
    """(opening brace, closing brace) of the type whose header starts at `header_at`, in text with comments and strings blanked."""
    opening = blank.find("{", header_at)
    depth = 0
    for index in range(opening, len(blank)) if opening >= 0 else ():
        depth += {"{": 1, "}": -1}.get(blank[index], 0)
        if depth == 0:
            return opening, index
    return None


def _top_level_ends(blank: str, calls: re.Pattern[str]) -> list[int]:
    """The closing brace of each top-level type that holds a match of `calls`, last first (comments and strings blanked)."""
    used = [match.start() for match in calls.finditer(blank)]
    ends, depth, opened = [], 0, 0
    for index, char in enumerate(blank):
        if char == "{":
            opened = index if depth == 0 else opened
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and any(opened < at < index for at in used):
                ends.append(index)
    return ends[::-1]


def _insert_before_class_end(text: str, header: re.Pattern[str], stubs: tuple[tuple[str, str], ...], note: str) -> str:
    """`text` with the stubs the type matching `header` lacks added before that type's own closing brace. The last `}` of the file
    can close a second class or sit in a comment (106.3 A13)."""
    blank = _blank_java_comments(text, strings=True)
    found = header.search(blank)
    span = _body_span(blank, found.end()) if found else None
    if span is None:
        return text
    body = blank[span[0]:span[1]]
    return _insert_members(text, span[1], [stub for name, stub in stubs if not re.search(rf"\b{name}\s*\(", body)], note)


def _insert_members(text: str, end: int, members: list[str], note: str) -> str:
    if not members:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    block = newline + f"    // BridgeForge: {note}" + newline + newline.join(f"    {member}" for member in members) + newline
    return text[:end] + block + text[end:]




def _fix_target_interface_method_missing(root: Path, options: dict) -> list[FileChange]:
    """Bring loose scripts up to RC8's callback signatures (they fail to compile at load otherwise).

    - ShipSystemStatsScript: add the six *Override methods with BaseShipSystemScript's defaults.
    - OnHitEffectPlugin.onHit: insert the ApplyDamageResultAPI parameter before CombatEngineAPI.
    - HullModEffect: add showInRefitScreenModPickerFor/isSModEffectAPenalty, BaseHullMod's defaults.
    Bodies are untouched. Classes compiled into a jar need the jar rebuilt, so those are refused.
    """

    found = [f for f in _findings_of(root, options, "target-interface-method-missing") if f.file]
    # Each interface of a file by itself: one class with an unseen base says nothing of the others (106.3). An old `onHit` is rewritten
    # where it stands, so there only a finding that is not sure is left.
    unseen = {(f.file, (f.evidence or [""])[0]): line.partition(":")[2] for f in found for line in f.evidence or []
              if line.startswith("superclass-not-seen:") and (f.evidence[0] != "OnHitEffectPlugin" or f.classification == "UNKNOWN")}
    left = [f"{file} ({interface}) extends {name}, whose source the mod does not hold and which may have the method" for (file, interface), name in sorted(unseen.items())]
    sure = {(f.file, (f.evidence or [""])[0]) for f in found} - unseen.keys()
    if unseen and not sure:
        raise FixerError("Nothing was written: " + "; ".join(left[:5]) + ".")
    options.setdefault("partial_refusals", []).extend(left)
    files = sorted({file for file, _interface in sure})
    loose = [rel for rel in files if rel.startswith("data/")]
    if not loose:
        detail = f" (jar sources need a rebuild: {', '.join(files[:5])})" if files else ""
        raise FixerError(f"No loose data/ script has a missing RC8 interface method{detail}.")
    changes: list[FileChange] = []
    for rel in loose:
        path = root / rel
        raw = path.read_bytes()
        text, had_bom = _decode(raw)
        new = text
        # Only what the scan found missing: a base class of the mod's own may have some of the six (fourth review, 2027-01-01).
        missing = " ".join(f.evidence[1] for f in found if f.file == rel and len(f.evidence or []) > 1)
        system, effect = ([one for one in stubs if re.search(rf"\b{one[0]}\b", missing)] for stubs in (_SHIP_SYSTEM_DEFAULTS, _HULL_MOD_EFFECT_DEFAULTS))
        if (rel, "ShipSystemStatsScript") not in unseen:
            new = _insert_before_class_end(new, re.compile(r"\bimplements\s+(?:[^{]*?\b)?ShipSystemStatsScript\b"), tuple(system),
                                           "RC8 ShipSystemStatsScript overrides, BaseShipSystemScript defaults (no override)")
        if (rel, "OnHitEffectPlugin") not in unseen and re.search(r"\bimplements\s+(?:[^{]*?\b)?OnHitEffectPlugin\b", new) and not re.search(r"\bonHit\s*\([^)]*\bApplyDamageResultAPI\b", new):
            new = re.sub(
                r"(\bonHit\s*\([^)]*?,)(\s*)((?:final\s+)?(?:[\w.]+\.)?CombatEngineAPI\s+\w+\s*\))",
                r"\1\2com.fs.starfarer.api.combat.listeners.ApplyDamageResultAPI damageResult,\2\3",
                new,
                count=1,
            )
        if (rel, "HullModEffect") not in unseen:
            new = _insert_before_class_end(new, re.compile(r"\bimplements\s+(?:[^{]*?\b)?HullModEffect\b"), tuple(effect),
                                           "RC8 HullModEffect method(s), BaseHullMod defaults")
        if new != text:
            changes.append(FileChange(path=path, before=raw, after=_encode(new, had_bom)))
    if not changes:
        raise FixerError("The flagged loose scripts could not be rewritten mechanically; fix them by hand.")
    return changes


def _fix_missing_custom_ui_button_pressed_callback(root: Path, options: dict) -> list[FileChange]:
    """Add a no-op `buttonPressed(Object)` to CustomUIPanelPlugin blocks that lack it (P15, 2026-09-26).

    RC8's CustomUIPanelPlugin declares buttonPressed(Object) (the scanner's evidence), so an
    implementation without it fails to compile and the panel never opens. A panel with no buttons
    never receives the call, so an empty body keeps behaviour; a panel that has buttons needed a
    handler the old API didn't have, and the live test says whether it matters. The blocks are the
    scanner's own (`custom_ui_blocks_without_callback`); an unbalanced one is refused, and one whose
    superclass is not in the mod's sources is left, since that class may have the method. Loose data/ scripts
    only: jar sources need the jar rebuilt.
    """

    files = sorted({f.file for f in _findings_of(root, options, "missing-custom-ui-button-pressed-callback") if f.file})
    loose = [rel for rel in files if rel.startswith("data/")]
    if not loose:
        raise FixerError("No loose data/ script lacks buttonPressed(Object)" + (f" (jar sources need a rebuild: {', '.join(files[:5])})" if files else "") + ".")
    changes: list[FileChange] = []
    unseen: list[str] = []
    for rel in loose:
        path = root / rel
        raw = path.read_bytes()
        text, had_bom = _decode(raw)
        inserts = []
        blank = _blank_java_comments(text, strings=True)  # a brace in a comment or a string closes nothing
        for panel in custom_ui_blocks_without_callback(root, blank):
            if panel.closing < 0:
                raise FixerError(f"{path}: a CustomUIPanelPlugin block has unbalanced braces; add buttonPressed(Object) by hand.")
            if panel.superclass:
                unseen.append(f"{rel} extends {panel.superclass}")
                continue
            line_start = text.rfind("\n", 0, panel.closing) + 1
            indent = text[line_start:len(text) - len(text[line_start:].lstrip(" \t"))]
            inserts.append((panel.closing, f"{indent}    // Required by the 0.98a CustomUIPanelPlugin interface; added by BridgeForge as a no-op (the old API had no button callback).\n"
                                           f"{indent}    public void buttonPressed(Object buttonId) {{}}\n{indent}"))
        new = text
        for position, snippet in sorted(inserts, reverse=True):
            before = new[:position].rstrip(" \t")
            new = before + ("" if before.endswith("\n") else "\n") + snippet + new[position:]
        if inserts:
            changes.append(FileChange(path=path, before=raw, after=_encode(new, had_bom)))
    if not changes:
        raise FixerError("No block was changed. " + ("The superclass is not in the mod's sources and may have buttonPressed(Object) already, which an empty one "
                                                     f"would replace: {'; '.join(unseen[:5])}." if unseen else "None lacks buttonPressed(Object) now."))
    return changes


def _fix_rc8_signature_changed(root: Path, options: dict) -> list[FileChange]:
    """Rewrite old-form calls to RC8's exact form (bridgeforge.signature_rewrites; ROADMAP 41). A file under jars/src
    or src/ is the jar's bundled source: rebuild the jar (patch-jar-class) after this."""
    from ..signature_rewrites import rewrite

    core = Path(options["vanilla_core"]) if options.get("vanilla_core") else None  # target-gated rules (ROADMAP-3 item 89)

    files = sorted({f.file for f in _findings_of(root, options, "rc8-signature-changed") if f.file})
    changes = []
    for rel in files:
        path = root / rel
        raw = path.read_bytes()
        text, had_bom = _decode(raw)
        new, count = rewrite(text, _blank_java_comments(text, strings=True), core, root)
        if count:
            changes.append(FileChange(path=path, before=raw, after=_encode(new, had_bom)))
    if not changes:
        raise FixerError("No old-form call with an exact equivalent on the target found.")
    return changes
