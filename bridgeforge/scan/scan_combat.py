"""Combat-state checks: hullmod instance state, hulk death repeats, weapon effect static state, saved market refs."""
from __future__ import annotations

import re
from ..models import ScanResult
from pathlib import Path
from .scan_classfile import NON_MOD_JAR_DIRS, _ClassFileInfo, _instance_field_uses, _iter_jar_class_files, _parse_class_file
from .scan_common import _relative
from .scan_javatext import _blank_java_comments, _split_call_arguments
from .scan_supertypes import SourceType, jar_supertypes, source_supertypes, source_types, types_in


# Plugins Starsector instantiates once PER WEAPON (or per projectile); a static field is shared by
# every copy in the battle. Live run SK13-1: SEEKER's ART_thrusterRotation kept `static ShipAPI ship`,
# so Vector-cruiser debris spawned mid-battle overwrote it and a living cruiser's flame weapon read a
# ship with no system -> NPE -> Fatal dialog.
PER_WEAPON_PLUGIN_INTERFACES = {
    "com/fs/starfarer/api/combat/EveryFrameWeaponEffectPlugin",
    "com/fs/starfarer/api/combat/EveryFrameWeaponEffectPluginWithAdvanceAfter",
    "com/fs/starfarer/api/combat/OnFireEffectPlugin",
    "com/fs/starfarer/api/combat/OnHitEffectPlugin",
    "com/fs/starfarer/api/combat/WeaponEffectPluginWithInit",
}


COMBAT_STATE_TYPES = ("ShipAPI", "WeaponAPI", "ShipEngineControllerAPI", "ShipSystemAPI", "MissileAPI", "DamagingProjectileAPI", "BeamAPI")


_COMBAT_STATE_DESCRIPTORS = {f"Lcom/fs/starfarer/api/combat/{name};" for name in COMBAT_STATE_TYPES}


_SOURCE_STATIC_STATE = re.compile(r"\bstatic\s+(?!final\b)(?:(?:private|protected|public|volatile|transient)\s+)*(" + "|".join(COMBAT_STATE_TYPES) + r")\s+(?=(\w+)\s*[;=,])([^;{}]*)")


def _static_state_fields(text: str) -> list[str]:
    """`name:Type` of every static combat-state field a source declares; one declaration may hold several (`static ShipAPI a, b;`)."""
    found = []
    for match in _SOURCE_STATIC_STATE.finditer(text):
        names = [re.match(r"(\w+)\s*(?:=|$)", part) for part in _split_call_arguments(match.group(3))]
        found += [f"{name.group(1)}:{match.group(1)}" for name in names if name]
    return sorted(found)


_PER_WEAPON_INTERFACE_NAMES = frozenset(name.rpartition("/")[2] for name in PER_WEAPON_PLUGIN_INTERFACES)


_HULLMOD_BASES = {"com/fs/starfarer/api/combat/BaseHullMod"}


# What the game itself asks a hull mod (HullModEffect, javap of RC10, 2027-01-02): a getter of that name has a caller no jar of the mod shows.
_ASKED_BY_THE_GAME = frozenset({
    "getBorderColor", "getCanNotBeInstalledNowReason", "getDescriptionParam", "getDisplayCategoryIndex", "getDisplaySortOrder", "getNameColor",
    "getRequiredItem", "getSModDescriptionParam", "getTooltipWidth", "getUnapplicableReason", "isApplicableToShip", "isSModEffectAPenalty",
    "isBuiltIn", "isInPlayerFleet", "isSMod"})


_HULLMOD_NAMES = frozenset({"BaseHullMod"})


def _declares(root: Path, text: str, wanted: frozenset[str]) -> SourceType | None:
    """The first class of a source with one of these game types above it, through the mod's own classes (`X extends Base`,
    `Base extends BaseHullMod`; review 106.3 area 3, 2026-12-28); one that names the game type itself comes first."""
    declared = [one for one in types_in(text) if one.kind != "interface" and one.supertypes]
    direct = next((one for one in declared if wanted & set(one.supertypes)), None)
    if direct or not declared:
        return direct
    types = source_types(root)
    return next((one for one in declared if wanted & source_supertypes(one, types)), None)


# Whitespace inside a declaration is [ \t], not \s: \s crossed lines and backtracked for 13 s on AI War's
# AIW_Forcefield.java (2026-09-30). A multi-line initializer is still matched by [^;]*.
_SOURCE_HULLMOD_FIELD = re.compile(r"^[ \t]*(?:private|protected|public)?[ \t]*(?!static\b)(?!final\b)(?:transient[ \t]+|volatile[ \t]+)*([A-Za-z_][\w.<>\[\], ]*?)[ \t]+(\w+)[ \t]*(?:=[^;]*)?;", re.MULTILINE)


def _looks_like_constant(name: str) -> bool:
    """UPPER_SNAKE fields are constants by convention even when not declared final (never mutated)."""
    return bool(re.fullmatch(r"[A-Z][A-Z0-9_]*", name))


_HULK_SPAWN_CALLS = frozenset({"spawnShipOrWing", "spawnProjectile"})


_HULK_IF = re.compile(r"if\s*\(\s*(?P<var>\w+)\s*\.\s*isHulk\s*\(\s*\)\s*\)\s*\{")


HULK_DEATH_GUARD_KEY_SUFFIX = "_deathDone"


def _hulk_block_spawns(text: str, start: int) -> bool:
    """The brace block opened at `start` (just after its '{') calls a spawn method, directly or through a method of the same class."""
    depth, i = 1, start
    while i < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    block = text[start:i]
    if any(re.search(r"\b" + name + r"\s*\(", block) for name in _HULK_SPAWN_CALLS):
        return True
    for called in set(re.findall(r"\b(?:this\s*\.\s*)?([A-Za-z_]\w*)\s*\(", block)):
        body = re.search(r"\b(?:void|boolean|int|float)\s+" + re.escape(called) + r"\s*\([^)]*\)\s*\{", text)
        if body and any(re.search(r"\b" + name + r"\s*\(", text[body.end():body.end() + 6000]) for name in _HULK_SPAWN_CALLS):
            return True
    return False


def hulk_death_effect_sites(text: str) -> list[str]:
    """Wreck checks in a hull mod source that spawn ships or projectiles with no once-per-ship guard: the variable names."""
    if "advanceInCombat" not in text:
        return []
    found = []
    for match in _HULK_IF.finditer(text):
        if _hulk_block_spawns(text, match.end()):
            found.append(match["var"])
    return found


def _scan_hulk_death_effect_repeats(root: Path, result: ScanResult) -> None:
    """A hull mod whose advanceInCombat spawns wreck debris under `if (ship.isHulk())` with no once-per-ship guard. RC8 keeps calling
    a hull mod for a wreck every frame, so the death effect repeats every frame: one SEEKER Bone-Breaker kill grew the field to 2,388
    hulks and 8 s frames (RC8-27, DUEL9-20261011). The fix is a once-per-ship flag in ship.getCustomData(), which SEEKER's
    Organic Hull already had and Liquid Skin and Phased Mainframe did not."""
    explanation = ("This hull mod spawns ships or projectiles when its ship is a wreck (isHulk), with no once-per-ship guard. RC8 keeps "
                   "running a hull mod for a wreck every frame, so the death effect repeats every frame and the wrecks it spawns pile up "
                   "until the game crawls (RC8-27: one SEEKER Bone-Breaker kill made 2,388 hulks and 8-second frames). Run the effect "
                   "once per ship with a flag in ship.getCustomData().")
    for source in sorted(root.rglob("*.java")):
        if "disabled_files" in source.relative_to(root).parts:
            continue
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        sites = hulk_death_effect_sites(text)
        if sites:
            result.add(id="hulk-death-effect-repeats", category="scripts", severity="high", classification="REVIEW", confidence="HIGH",
                       explanation=explanation, file=_relative(root, source), evidence=[f"wreck-check:{v}.isHulk()" for v in sites])
    for jar, member, data in _iter_jar_class_files(root):
        info = _parse_class_file(data)
        if info is None or "isHulk" not in info.utf8_values or "advanceInCombat" not in info.utf8_values:
            continue
        if not (_HULK_SPAWN_CALLS & set(info.utf8_values)) or {"setCustomData", "getCustomData"} & set(info.utf8_values):
            continue
        result.add(id="hulk-death-effect-repeats", category="scripts", severity="high", classification="REVIEW", confidence="MEDIUM",
                   explanation=explanation + " Compiled class: decompile it, add the guard, then patch-jar-class.",
                   file=f"{_relative(root, jar)}!{member}", evidence=[f"class:{info.this_class}", "calls:" + ",".join(sorted(_HULK_SPAWN_CALLS & set(info.utf8_values)))])


SAVED_OBJECT_EXPLANATION = (
    "{subject} is {how}, so the game saves it with every non-transient field, and it keeps {fields}. A saved object that holds a market, "
    "planet, entity or fleet ties the save graph to that entity; with a memory that holds the planet back it becomes a reference cycle, "
    "and a Modpack 6.3 save with Station Augments failed to load after c212 (NullPointerException in PlanetConditionMarket.readResolve, "
    "RC8-31; `save-doctor --cycles` finds the cycle in a save). Safe fix pattern: clear the field in beforeGameSave, restore it in "
    "afterGameSave/onGameSaveFailed, and re-link it in onGameLoad. Do NOT mark an already-saved field transient: RC8's XStream throws "
    "UnknownFieldException on a saved element whose field is no longer readable, so existing saves would break (RC8-32, bytecode only)."
)


def _scan_saved_object_compiled(root: Path, result: ScanResult) -> None:
    """Item 73 F2: the same finding for jar classes that implement a campaign interface the game saves and registers
    (EveryFrameScript, the listener interfaces) and hold a non-transient MarketAPI/SectorEntityToken/PlanetAPI/CampaignFleetAPI field."""
    from ..saved_object_scan import compiled_entity_fields, saved_interface

    for jar, member, data in _iter_jar_class_files(root):
        info = _parse_class_file(data)
        if info is None or (info.this_class or "").startswith("com/fs/starfarer/"):
            continue  # a copy of a game class (Salvage Everything ships 50 of them) is the game's own pattern, not the mod's
        interface = saved_interface(info.interfaces)
        fields = compiled_entity_fields(info.fields, info.transient_fields) if interface else []
        if not fields:
            continue
        class_name = (info.this_class or member[:-6]).replace("/", ".")
        result.add(
            id="saved-object-holds-market-ref", category="scripts", severity="medium", classification="REVIEW", confidence="LOW",
            explanation=SAVED_OBJECT_EXPLANATION.format(subject=f"{class_name} (compiled)", how=f"a {interface}", fields=", ".join(fields)),
            file=f"{_relative(root, jar)}!{member}", evidence=[f"class:{class_name}", f"saved:implements {interface}", *[f"field:{f}" for f in fields]])


def _scan_saved_object_holds_market_ref(root: Path, result: ScanResult) -> None:
    """A class stored in a memory/customData or registered as a listener or script that keeps a MarketAPI, SectorEntityToken, PlanetAPI
    or CampaignFleetAPI in a non-transient field (the Station Augments save-cycle pattern, ROADMAP 60g(4); see saved_object_scan)."""
    from ..saved_object_scan import saved_object_findings

    sources: dict[str, str] = {}
    for source in sorted(root.rglob("*.java")):
        relative = _relative(root, source)
        if "disabled_files" in Path(relative).parts:
            continue
        try:
            sources[relative] = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"), strings=True)
        except OSError:
            continue
    _scan_saved_object_compiled(root, result)
    for hit in saved_object_findings(sources):
        result.add(
            id="saved-object-holds-market-ref", category="scripts", severity="medium", classification="REVIEW", confidence="MEDIUM",
            explanation=(f"{hit['class']} is {hit['how']}, so the game saves it with every non-transient field, and it keeps "
                         f"{', '.join(hit['fields'])}. A saved object that holds a market, planet, entity or fleet ties the save graph to that "
                         "entity; with a memory that holds the planet back it becomes a reference cycle, and a Modpack 6.3 save with Station "
                         "Augments failed to load after c212 (NullPointerException in PlanetConditionMarket.readResolve, RC8-31; `save-doctor "
                         "--cycles` finds the cycle in a save). Safe fix pattern: clear the field in beforeGameSave, restore it in "
                         "afterGameSave/onGameSaveFailed, and re-link it in onGameLoad. Do NOT mark an already-saved field transient: RC8's "
                         "XStream throws UnknownFieldException on a saved element whose field is no longer readable, so existing saves would "
                         "break (RC8-32, bytecode only)."),
            file=hit["file"], evidence=[f"class:{hit['class']}", f"saved:{hit['how']}", *[f"field:{field}" for field in hit["fields"]]])


# Field types that change only by assignment: the primitives, String and the boxed values.
_VALUE_DESCRIPTORS = frozenset({*"ZBCSIJFD", *(f"Ljava/lang/{name};" for name in (
    "String", "Boolean", "Byte", "Character", "Short", "Integer", "Long", "Float", "Double"))})


_ANNOTATED = re.compile(r"^([ \t]*)(?:@\w+(?:\([^()\n]*\))?[ \t]+)+(?=\w)", re.M)
_LITERAL = re.compile(r"""'(?:[^'\\\n]|\\.)+'|"(?:[^"\\\n]|\\.)*\"""")


def _source_fields(declarations: str) -> list[tuple[str, str, str]]:
    """(type, name, statement) of each field, as if it stood alone: `private float t, u;` declares two, and until 106.3 only the last was named."""
    found = []
    declarations = re.sub(r",\s*\n\s*", ", ", _LITERAL.sub("0", declarations))  # names over several lines; `"x;y"` ends nothing
    for match in _SOURCE_HULLMOD_FIELD.finditer(_ANNOTATED.sub(r"\1", declarations)):
        statement, parts, depth, start, valued = match.group().rstrip(";"), [], 0, 0, False
        for at, char in enumerate(statement):
            valued = valued or char == "="
            depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(char, 0) + (0 if valued else {"<": 1, ">": -1}.get(char, 0))
            if char == "," and depth == 0:
                parts.append(statement[start:at])
                start, valued = at + 1, False
        names = [part.partition("=")[0].replace("[]", " ").split() for part in [*parts, statement[start:]]]
        if not parts:
            found.append((match.group(1).strip(), match.group(2), statement))
        elif all(names):
            kind = re.sub(r"^(?:(?:private|protected|public|transient|volatile)\s+)*", "", " ".join(names[0][:-1]))
            before = " ".join(names[0][:-1])
            found += [(kind, words[-1], part if at == 0 else f"{before} {part}") for at, (words, part) in enumerate(zip(names, [*parts, statement[start:]], strict=True))]
    return found


def _scan_hullmod_instance_state(root: Path, result: ScanResult) -> None:
    """Hull mods are single shared instances: mutable instance fields leak state between ships (SEEKER-DEATH-01).

    Starsector creates ONE object per hull mod spec and calls advanceInCombat(ship, ...) for every
    ship that has it, so a non-static, non-final field is shared across all of those ships. SEEKER's
    ART_organicHull kept runOnce/RADIUS/timers that way, and re-ran its death effect every frame
    on a wreck. REVIEW: constants stored in non-final fields are harmless; per-ship state belongs in
    ship.getCustomData().

    Not reported: a private plain value used in applyEffectsAfterShipCreation alone. The game calls it once for each ship it has just
    built (RC8-118), so nothing kept on the ship is there to be read: such a value counts builds, as the widely copied three-step counter that
    takes "HULLMOD CONFLICT" off a variant again does. Moved into customData, 21 of them in four mods never counted and the note stayed (2026-12-31).

    Nor a field of a jar's class that is only ever written: its one reader is its own getter, which no class or loose script of the mod calls
    and no type outside the mod can ask for (104.74). Kotlin
    gives every `var` a getter and a setter; FSF's aEP_Tugboat.lastTime and aEP_Module.id are such leftovers.
    """
    # Evidence lists every field, uncapped: the agent fix and src-to-jar's allowed removals read it, and a 12-field cap hid
    # bt_puncher.rightArm, the 13th (Bultach Coalition, ROADMAP-3 item 92.34, 2026-11-16).
    explanation = (
        "This hull mod keeps changeable instance fields. Starsector shares ONE hull mod object across every "
        "ship with it, so per-ship state (timers, 'runOnce' flags, cached radius) leaks between ships and is "
        "never reset per ship. SEEKER's ART_organicHull did this and also re-ran its death effect every frame "
        "on a wreck, spawning debris until the game crawled. Keep per-ship state in ship.getCustomData()."
    )
    from ..hullmod_state import SHIP_JUST_BUILT, used_only_in

    # A field written only in <init> is set once per object (configuration), not per-ship state. Writes are
    # collected across every jar class, because a subclass writing an inherited field names itself as the owner
    # (RogueSynth, 2026-09-27: RS_BaseVariantHullmod's 11 flagged fields are all constructor-only).
    classes: list[tuple[Path, str, _ClassFileInfo]] = []
    writes: set[tuple[str, str]] = set()
    used_in: dict[tuple[str, str], set[str]] = {}
    read_in: dict[tuple[str, str], set[tuple[str, str]]] = {}
    called: dict[str, set[str]] = {}
    walk_failed = False
    for jar, member, data in _iter_jar_class_files(root):
        info = _parse_class_file(data)
        if info is None:
            continue
        found = _instance_field_uses(data)
        if found is None:
            walk_failed = True
        else:
            writes |= found.written
            for field, methods in found.used_in.items():
                used_in.setdefault(field, set()).update(methods)
            for field, methods in found.read_in.items():
                read_in.setdefault(field, set()).update((info.this_class, method) for method in methods)
            for owner, method in found.called:
                called.setdefault(method, set()).add(owner)
        classes.append((jar, member, info))
    by_name = {info.this_class: info for _jar, _member, info in classes}
    supers = {info.this_class: info.super_class for _jar, _member, info in classes}

    loose: list[str] = []

    def loose_scripts() -> list[str]:
        if not loose:  # the game compiles these itself, so no jar shows what they call
            loose.extend(_blank_java_comments(path.read_text(encoding="utf-8", errors="replace")) for path in sorted((root / "data").rglob("*.java")))
        return loose

    def descends_from(name: str, ancestor: str) -> bool:
        for _ in range(20):
            if name == ancestor:
                return True
            name = supers.get(name, "")
            if not name:
                return False
        return False

    # Grouped by owner: one hierarchy walk per owning class, not per write (AI War took 29 s here, 2026-09-30).
    names_by_owner: dict[str, set[str]] = {}
    for owner, name in writes:
        names_by_owner.setdefault(owner, set()).add(name)
    # A class in the mod's jar is what runs, whatever its source or a loose copy of it says: Kingdom of Terra's jar was partly fixed while
    # the author's loose data/hullmods scripts stayed (104.35). So a source's field is dropped when the jar's class lacks it or holds a plain
    # value nothing in the jar writes after construction. An array or object keeps its finding: it changes through its contents.
    shared_in_jar: dict[str, set[str]] = {}
    for jar, member, info in classes:
        if not _HULLMOD_BASES & jar_supertypes(info, by_name):  # through the mod's own base classes too (review 106.3 area 3)
            continue
        written_names = {name for owner, names in names_by_owner.items() if descends_from(owner, info.this_class) for name in names}
        shared_in_jar.setdefault(info.this_class, set()).update(
            name for name, descriptor, is_static, is_final in info.fields
            if not is_static and not is_final and (walk_failed or name in written_names or descriptor not in _VALUE_DESCRIPTORS))
        def counts_builds(name: str, descriptor: str, cls: str = info.this_class) -> bool:
            methods = {method for (owner, field), found in used_in.items() if field == name and descends_from(owner, cls) for method in found}
            return descriptor in _VALUE_DESCRIPTORS and not walk_failed and methods == {SHIP_JUST_BUILT}

        def never_read(name: str, cls: str = info.this_class) -> bool:
            readers = {reader for (owner, field), found in read_in.items() if field == name and descends_from(owner, cls) for reader in found}
            getter = f"get{name[:1].upper()}{name[1:]}" if {method[:3] for _class, method in readers} == {"get"} else f"is{name[:1].upper()}{name[1:]}"
            if walk_failed or readers != {(cls, getter)} or getter in _ASKED_BY_THE_GAME:
                return False
            # The getter can be called on the class, on what it extends or implements, and on what extends it.
            kin = {cls} | {other for other in by_name if descends_from(other, cls)}
            kin |= {parent for one in kin for parent in jar_supertypes(by_name[one], by_name)}
            outside = {one for one in kin if one not in by_name} - _HULLMOD_BASES - {"java/lang/Object"}
            simple = re.escape(cls.rsplit("/", 1)[-1].rsplit("$", 1)[-1])
            return not outside and not kin & called.get(getter, set()) and not any(
                re.search(rf"\b{getter}\s*\(|\bextends\s+(?:[\w.]+\.)?{simple}\b", text) for text in loose_scripts())

        mutable = sorted(
            name for name, descriptor, is_static, is_final in info.fields
            if not is_static and not is_final and not _looks_like_constant(name) and not descriptor.startswith("Ljava/util/")
            and (walk_failed or name in written_names) and not counts_builds(name, descriptor) and not never_read(name)
        )
        if mutable:
            result.add(id="hullmod-instance-state", category="scripts", severity="medium", classification="REVIEW", confidence="DETERMINISTIC", explanation=explanation, file=f"{_relative(root, jar)}!{member}", evidence=[f"field:{name}" for name in mutable])
    for source in sorted(root.rglob("*.java")):
        if any(part in NON_MOD_JAR_DIRS or part.startswith("src-decompiled") for part in source.relative_to(root).parts):
            continue
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        hull_mod = _declares(root, text, _HULLMOD_NAMES)
        if hull_mod is None:
            continue
        jar_fields = shared_in_jar.get((f"{hull_mod.package.replace('.', '/')}/" if hull_mod.package else "") + hull_mod.name)
        # Only fields declared at class-body depth 1 (not locals inside methods).
        body = text[hull_mod.body:]
        depth, top_level, at = 1, [], hull_mod.body
        for line in body.splitlines(keepends=True):
            if depth == 1:
                top_level.append(line.rstrip("\r\n"))
            plain = hull_mod.text[at:at + len(line)]  # without strings: `log("{");` opens nothing
            at += len(line)
            depth += plain.count("{") - plain.count("}")
            if depth <= 0:
                break
        mutable = sorted({
            name for kind, name, statement in _source_fields("\n".join(top_level))
            if "(" not in statement
            and not re.search(r"\b(static|final|return|package|import)\b", statement)
            and not _looks_like_constant(name)
            and not re.search(r"\b(Map|HashMap|List|ArrayList|Set|HashSet|Collection|WeakHashMap)\b", kind)
        })
        # Only a field some method writes is shared state; one set at its declaration and only read is a constant
        # in all but name (2026-09-30: 86 source packets, many of them tuning values or fields of commented-out code).
        # Only primitive and String fields are dropped this way: an array or object can change through its contents
        # without the field being assigned (Kingdom of Terra's KT_Biter fills `skull[0]` per ship through a setup call).
        declarations = "\n".join(top_level)
        # And only private ones: a public, protected or package field can be written from another class
        # (More Planetary Conditions' `public float hybridMult`).
        field_types = {name: kind for kind, name, statement in _source_fields(declarations) if re.match(r"\s*private\b", statement)}
        value_types = {"boolean", "byte", "char", "short", "int", "long", "float", "double", "String",
                       "Boolean", "Byte", "Character", "Short", "Integer", "Long", "Float", "Double"}

        def written(name: str) -> bool:
            if field_types.get(name) not in value_types:
                return True
            n = re.escape(name)
            writes = len(re.findall(rf"(?<![\w.])(?:this\.)?{n}\s*(?:[+\-*/%&|^]|<<|>>>?)?=(?!=)|(?<![\w.])(?:this\.)?{n}\s*(?:\+\+|--)|(?:\+\+|--)\s*(?:this\.)?{n}\b",
                                    re.sub(rf"\b(?!(?:else|do)\b)[A-Za-z_][\w.]*(?:<[^;=(){{}}]*>)?(?:\s*\[\s*\])*\s+{n}\s*=(?!=)", "", body)))  # its own declaration, and a local's
            initialised = 1 if re.search(rf",\s*{n}\s*=(?!=)", declarations) else 0
            return writes > initialised

        mutable = [name for name in mutable if written(name) and not (field_types.get(name) in value_types and used_only_in(text, name, SHIP_JUST_BUILT)) and (jar_fields is None or name in jar_fields)]
        if mutable:
            result.add(id="hullmod-instance-state", category="scripts", severity="medium", classification="REVIEW", confidence="HEURISTIC", explanation=explanation, file=_relative(root, source), evidence=[f"field:{name}" for name in mutable])


def _scan_rules_firebest_populate_options(root: Path, result: ScanResult) -> None:
    """`FireBest PopulateOptions` rebuilds a menu from ONE rule, dropping vanilla's options (live bug VAC-DIALOG-01).

    PopulateOptions is fired by many rules that each add options (trade, comm directory, Leave...).
    Vanilla's rules.csv uses `FireAll PopulateOptions` 462 times and `FireBest` never. Vacuum's
    recreated station options used FireBest after "take bounty", so only one rule ran and the player
    was left in the dialog with no Leave option.
    """
    rules = root / "data" / "campaign" / "rules.csv"
    if not rules.is_file():
        return
    try:
        text = rules.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return
    lines = [text.count("\n", 0, match.start()) + 1 for match in re.finditer(r"\bFireBest\s+PopulateOptions\b", text)]
    if lines:
        result.add(
            id="rules-firebest-populate-options",
            category="rules",
            severity="high",
            classification="MANUAL",
            confidence="DETERMINISTIC",
            explanation="rules.csv fires PopulateOptions with FireBest, which runs only the single best-scoring rule. Menus are built by many PopulateOptions rules together (trade, comm directory, Leave...), so the player can be left in a dialog with no way out. Vanilla uses FireAll PopulateOptions everywhere (462 times, FireBest never); use FireAll.",
            file=_relative(root, rules),
            evidence=[f"line:{line}" for line in lines],
        )


def _scan_weapon_effect_static_state(root: Path, result: ScanResult) -> None:
    explanation = (
        "This weapon-effect plugin keeps combat state (a ship, weapon, engine controller, system or "
        "projectile) in a static field. Starsector creates one plugin per weapon, so a static field is "
        "shared by every copy in the battle: the last one to initialise overwrites it for all of them. "
        "SEEKER's ART_thrusterRotation did this, and a ship spawned mid-battle made another ship's weapon "
        "read a ship with no system, which crashed the game with a Fatal dialog. Make the field an instance "
        "field, and null-check getSystem()."
    )
    parsed = [(jar, member, info) for jar, member, data in _iter_jar_class_files(root) if (info := _parse_class_file(data)) is not None]
    by_name = {info.this_class: info for _jar, _member, info in parsed}
    for jar, member, info in parsed:
        if not PER_WEAPON_PLUGIN_INTERFACES & jar_supertypes(info, by_name):
            continue
        shared = sorted(f"{name}:{descriptor.rsplit('/', 1)[-1].rstrip(';')}" for name, descriptor, is_static, is_final in info.fields if is_static and not is_final and descriptor in _COMBAT_STATE_DESCRIPTORS)
        if shared:
            result.add(id="weapon-effect-static-combat-state", category="scripts", severity="high", classification="MANUAL", confidence="DETERMINISTIC", explanation=explanation, file=f"{_relative(root, jar)}!{member}", evidence=[f"static:{item}" for item in shared])
    for source in sorted(root.rglob("*.java")):
        if any(part in NON_MOD_JAR_DIRS or part.startswith("src-decompiled") for part in source.relative_to(root).parts):
            continue
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        shared = _static_state_fields(text)
        if shared and _declares(root, text, _PER_WEAPON_INTERFACE_NAMES):
            result.add(id="weapon-effect-static-combat-state", category="scripts", severity="high", classification="MANUAL", confidence="HEURISTIC", explanation=explanation, file=_relative(root, source), evidence=[f"static:{item}" for item in shared])


# A ship in a market's stock (or any fleet data that belongs to no fleet) has getFleetData().getFleet() == null, and RC8 calls a hull mod's
# advanceInCampaign for such members when it syncs the stock (opening a market sorts it). Epta Consortium's AI-core refunder hull mods
# read `member.getFleetData().getFleet().equals(...)` there and crashed on opening a market (crash report 2026-10-13; the stack ran
# FleetData.sort -> syncIfNeeded -> advanceInCampaign).
_FLEET_DEREFERENCE = re.compile(r"getFleetData\(\)\s*\.\s*getFleet\(\)\s*\.\s*\w+")
_FLEET_NULL_CHECK = re.compile(r"getFleet\(\)\s*(?:!=|==)\s*null|getFleetData\(\)\s*(?:!=|==)\s*null|\.getFleet\(\)\s*(?:!=|==)")


def unguarded_fleet_dereference_lines(body: str) -> list[int]:
    """1-based line numbers (within `body`) of `getFleetData().getFleet().x` calls with no null check on the fleet or its data before them."""
    lines = []
    for match in _FLEET_DEREFERENCE.finditer(body):
        if not _FLEET_NULL_CHECK.search(body[:match.start()]):
            lines.append(body.count("\n", 0, match.start()) + 1)
    return lines


def _scan_hullmod_fleet_dereference(root: Path, result: ScanResult) -> None:
    """A hull mod's advanceInCampaign that calls a method on `member.getFleetData().getFleet()` without a null check crashes when RC8 runs it
    for a ship in a market's stock (REVIEW; add `getFleetData() != null && getFleet() != null &&`)."""
    for source in sorted(root.rglob("*.java")):
        if "disabled_files" in source.relative_to(root).parts:
            continue
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if "advanceInCampaign" not in text or _declares(root, text, _HULLMOD_NAMES | {"HullModEffect"}) is None:
            continue
        from .scan_javatext import _method_body

        body = _method_body(text, "advanceInCampaign")
        lines = unguarded_fleet_dereference_lines(body)
        if lines:
            result.add(id="hullmod-fleet-dereference-unguarded", category="scripts", severity="high", classification="REVIEW", confidence="HIGH",
                       explanation="advanceInCampaign calls a method on member.getFleetData().getFleet() with no null check. A ship in a market's stock has "
                                   "no fleet, and RC8 runs the hull mod for it when the stock is synced, so opening a market throws a NullPointerException. "
                                   "Guard it: getFleetData() != null && getFleetData().getFleet() != null && ...",
                       file=_relative(root, source), evidence=[f"line-in-advanceInCampaign:{n}" for n in lines])
