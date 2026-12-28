"""Calls whose signature RC8 changed, with an exact RC8 equivalent (ROADMAP 41; Ironclads, javap 2026-10-04).

Each rule names a call and the argument count of its pre-RC8 form; the RC8 form is mechanical:

- `EconomyAPI.addMarket(m)` -> `addMarket(m, true)`: RC8 has only addMarket(MarketAPI, boolean withJunkAndChatter);
  vanilla passes true (starfarer.api.zip, Misc/SectorGen). Only on an economy (`_on_an_economy`, item 106.3).
- `new TileParams(tiles, w, h, cat, key, wide, high)` -> `..., null)`: RC8 added a trailing String name; vanilla
  passes null.
- `Misc.addNebulaFromPNG(png, x, y, location, cat, key, wide, high, terrain)` -> `..., null)`: RC8 and RC10 have
  `(..., String terrainType, StarAge age)`, so the added argument is the age (javap of RC10 Misc, 2026-12-19). A 9-argument
  call ending in a StarAge is RC8's own other overload and is left alone (Templars, 2026-10-13); only a ninth argument
  that is positively a String is rewritten (`_TEXT_GUARDS`, Tyrador, item 104.8). The age passed is null, which leaves a
  star system as RC10 makes every system (item 104.10; `_NEBULA_AGE`).
- `MarketAPI.addCondition(id, true|false, param)` -> `addCondition(id, param)`: RC8 has (String) and
  (String, Object) only; 0.7's boolean flag is gone.

Considered for item 73 B2 on 2026-10-18 and NOT added (no RC8 member is involved, so there is no javap line to cite): the three
verified agent fixes in Mountain-and-Sea and Smol-Shippack were (1) deleting a stray `@Override` on a private helper
(SHAGen.initFactionRelationships), (2) renaming a public class to its file name (smol_expansion_ModPlugin -> smol_ModPlugin),
(3) stripping an unresolvable GraphicsLib integration from SHModPlugin (a judgement about a missing dependency). (1) and (2) are
Java-language fixes that would need their own fixer with a javac-error trigger; (3) stays with an agent or the owner.

`RepActionEnvelope(action, param, message, boolean)` is not here: RC8 also has a 4-argument form
(action, param, TextPanelAPI, boolean), so the rewrite depends on the third argument's type.

`TARGET_RULES` (2026-11-15) are for a target newer than RC8 (0.98.5a-RC3, `C:\\Games\\Starsector-0.98.5a-RC3`). Their
new forms do not compile on RC8, so each is gated on the target core's own API jar (`linkage.core_index`): it applies
only when the target lacks the old member and has the new one. No target core given, no gated rule. Evidence, from
`api-diff` RC8 -> 0.98.5a-RC3 and both versions' `starfarer.api.zip` sources:

- `new ShipAIConfig()` -> `new ShipAIConfig(null)`: 0.98.5a-RC3 has only `ShipAIConfig(ShipAPI shipIfAny)`, whose body
  runs only for a non-null ship; the field defaults are RC8's, so null keeps RC8's behaviour exactly. 30 mods use it.
  0.98.5a-RC7 restored the public `ShipAIConfig()` (`api-diff` RC3 -> RC7, 2026-11-17: 3172 classes, two changed), so on
  RC7 the gate stays closed and the call is left alone, as designed (`_gate_open`; ROADMAP-3 item 93.25).
- `x.isBeingIgnored()` -> `x.isBeingIgnored(false)`: RC8's javadoc "being mostly ignored by enemy ships"; 0.98.5a's
  `isBeingIgnored(boolean byAlly)` returns false when byAlly is true.
- `Misc.getOfficerSalary(p)` -> `(p, Misc.isMercenary(p), false, false)`: RC8's one-argument form was exactly that
  formula; 0.98.5a's four-argument form with both checks false applies no inactive or civilised-space multiplier.
  Only a plain variable or field is rewritten, so the argument is never evaluated twice.
- `OfficerManagerEvent.pickPortraitPreferNonDuplicate(f, g)` -> `(f, g, null)` (item 91): 0.98.5a's body is RC8's plus
  `if (random != null) return picker.pick(random);`, so null is RC8's `picker.pick()`; vanilla itself passes null in
  `PromoteOfficerIntel` (`vanilla-migration`, 2026-11-15). Kadur Remnant's hand port.
- `Misc.getOfficerSalary(p, b)` -> `(p, b, false, false)`: the descriptor survived but its boolean changed meaning from
  `mercenary` to `checkIfInPopulatedSystem` (the only same-signature parameter rename between the two source zips), so
  the call compiles and silently computes something else. In a mod made for 0.98.5a the same call means the new thing, so
  the rule applies only to a mod whose author declared an older build (`MEANING_SINCE`, as the jar twin; ROADMAP-3 100.22).
"""
from __future__ import annotations

import re
from pathlib import Path

from .procgen_args import _arguments

# The StarAge the addNebulaFromPNG rewrite passes (item 104.10). RC10 Misc.addNebulaFromPNG(..., String terrainType, StarAge age)
# calls `system.setAge(age)` only when the location is a StarSystemAPI (starfarer.api.zip Misc.java:1836-1839), so a 0.7
# call into a system gets a null age. Null is the state RC10 gives every system: the StarSystem(String) constructor sets
# `age` to null, and getAge() returns the field when set, else the constellation's age, else null (javap -c of RC10
# starfarer_obf.jar com.fs.starfarer.campaign.StarSystem, 2026-12-19). Most of vanilla's hand-made systems keep it: no script
# under RC10 data/scripts/world calls setAge; only those calling StarSystemGenerator.addSystemwideNebula(system, age) or
# addNebulaFromPNG get one (StarSystemGenerator.java:1296, Misc.java:1839), and Askonia, AlGebbar, Galatia and others keep
# null. The one API reader that fails on null, createContext's `age.name()` (PlanetConditionGenerator.java:259, from
# MiscellaneousThemeGenerator.setUpPKSystem's system.getAge()), is reached only for a non-nebula system of a procgen
# constellation (addPKSystem, MiscellaneousThemeGenerator.java:802-806), whose getAge() falls back to the constellation's age.
# The one other class in starfarer_obf.jar that calls StarSystemAPI.getAge, a coreui class (`com/fs/starfarer/coreui/.../oOoO`), tests
# `hasSystemwideNebula() && getAge() != null` (ifnull) before createNebula, which looks up the nebula type by age: with null
# it builds no system-wide nebula terrain for that view, and nothing fails (byte scan and javap -c, 2026-12-19).
# Vanilla's SectorGen.java:137 passes `Terrain.HYPERSPACE, null` too, though into hyperspace, where no age is set. What null
# changes: an age set on the system before this call is cleared. StarAge.AVERAGE would invent one the 0.7 call never gave.
_NEBULA_AGE = " null"
_BOOLEAN = re.compile(r"^\s*(true|false)\s*$")
_PLAIN_REFERENCE = re.compile(r"^\s*[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*\s*$")
RULES = [
    # (name, call pattern ending at '(', old argument count, test on args, rewrite of args)
    ("addMarket", re.compile(r"\.\s*addMarket\s*\("), 1, lambda a: True, lambda a: a + [" true"]),
    ("TileParams", re.compile(r"\bnew\s+(?:[\w.]+\.)?TileParams\s*\("), 7, lambda a: True, lambda a: a + [" null"]),
    # RC8 still has a 9-argument addNebulaFromPNG ending in a StarAge (javap 2026-10-13); only 0.7's form, ending in a terrain String, is gone.
    # Which form a call is depends on the ninth argument's type, so `_TEXT_GUARDS` decides it from the source (item 104.8).
    ("addNebulaFromPNG", re.compile(r"\baddNebulaFromPNG\s*\("), 9, lambda a: True, lambda a: a + [_NEBULA_AGE]),
    ("addCondition", re.compile(r"\.\s*addCondition\s*\("), 3, lambda a: bool(_BOOLEAN.match(a[1])), lambda a: [a[0], a[2]]),
]

_TERRAIN_CONSTANT = re.compile(r"^(?:[\w$]+\s*\.\s*)*Terrain\s*\.\s*[A-Z_][\w$]*$")
_REFERENCE = re.compile(r"^(?:this\s*\.\s*)?([A-Za-z_$][\w$]*)$")


def _is_string_argument(argument: str, text: str) -> bool:
    """Whether a (comment- and string-blanked) argument is positively a String: a string literal, a `Terrain` id (every
    `Terrain` field is `public static final String`, javap of RC10 starfarer.api.jar 2026-12-19), or a name the file
    declares only as `String`. Anything else, a StarAge or a type the file does not show, is not."""
    value = argument.strip()
    if value.startswith('"') or _TERRAIN_CONSTANT.match(value):
        return True
    reference = _REFERENCE.match(value)
    if reference is None:
        return False
    return _declared_types(reference.group(1), text) == {"String"}


def _declared_types(name: str, text: str, after: str = r"[=;,)]") -> set[str]:
    """The simple type names the file declares `name` with."""
    declared = re.findall(r"([\w$.]+)(?:\s*<[^<>;()]*>)?(?:\s*\[\s*\])*\s+" + re.escape(name) + r"\s*" + after, text)
    return {t.rsplit(".", 1)[-1] for t in declared if t not in ("return", "new", "throw", "case", "else")}


def _on_an_economy(text: str, at: int) -> bool:
    """Whether the call whose `.` is at `at` can be EconomyAPI's. Only a receiver that is positively something else is not: one
    this file declares, casts or constructs as another type, `this`, or a class name (a mod's own `registry.addMarket(m)`,
    106.3 A13). What the file does not say, an inherited field or another class's method, counts as an economy."""
    before = text[:at].rstrip()
    while before.endswith("]") and "[" in before:  # an array's element: judge the array
        before = before[:before.rindex("[")].rstrip()
    if before.endswith(")"):
        depth = 0
        for index in range(len(before) - 1, -1, -1):
            depth += {")": 1, "(": -1}.get(before[index], 0)
            if depth == 0:
                break
        else:
            return True
        name, after = re.search(r"([A-Za-z_$][\w$]*)\s*$", before[:index]), r"\("
        if name is None:
            cast = re.match(r"\(\s*\(\s*([\w$.]+)\s*\)\s*[\w$(]", before[index:])
            return cast.group(1).rsplit(".", 1)[-1] == "EconomyAPI" if cast else _on_an_economy(text, len(before) - 1)
        if re.search(r"\bnew\s+[\w$.\s]*$", before[:name.start()]):
            return False
    else:
        name, after = re.search(r"([A-Za-z_$][\w$]*)$", before), r"[=;,):]"
        if name is None:
            return True
        if name.group(1) in ("this", "super") or (name.group(1)[0].isupper() and not name.group(1).isupper()):
            return False  # `Registry.addMarket(m)` is a class's own; `ECON` is a constant
    if re.search(r"(?<!\bthis)\s*\.\s*$", before[:name.start()]):
        return True  # another object's member: this file's declarations do not say what it is
    types = _declared_types(name.group(1), text, after)
    return not types or bool(types & {"EconomyAPI", "var"})


# Rules whose old and RC8 forms take the same argument count, told apart by the source around the call (item 104.8).
# addNebulaFromPNG: 0.7's form ends in `String terrainType`; RC8 and RC10 keep a 9-argument form ending in `StarAge age`
# (javap of Misc, RC8 2026-10-13 and RC10 2026-12-19). Tyrador TSC_Anomaly.java:98 passes a `StarAge`-declared variable,
# which the old text guard (`"StarAge" not in` the argument) let through, and `, null` did not compile. In the RC10 queue and
# Done/ (2026-12-19) every 9-argument call ended in `StarAge.*`, a StarAge-declared variable (Tyrador, Magellan) or
# `Terrain.HYPERSPACE` (Ironclads' 0.7 source), so only a positive String is rewritten.
_TEXT_GUARDS = {"addNebulaFromPNG": lambda args, text: _is_string_argument(args[8], text)}

_API = "com/fs/starfarer/api/"
_PERSON = "Lcom/fs/starfarer/api/characters/PersonAPI;"
_SALARY_GATE = (_API + "util/Misc", ("getOfficerSalary", f"({_PERSON})F"), ("getOfficerSalary", f"({_PERSON}ZZZ)F"))
_PORTRAIT_OLD = f"(L{_API}campaign/FactionAPI;L{_API}characters/FullName$Gender;)Ljava/lang/String;"
_PORTRAIT_GATE = (_API + "impl/campaign/events/OfficerManagerEvent", ("pickPortraitPreferNonDuplicate", _PORTRAIT_OLD),
                  ("pickPortraitPreferNonDuplicate", _PORTRAIT_OLD.replace(";)", ";Ljava/util/Random;)")))
# As RULES, plus a gate: (owner class, member the target must lack, member it must have), names as in the class file.
TARGET_RULES = [
    ("ShipAIConfig", re.compile(r"\bnew\s+(?:[\w.]+\.)?ShipAIConfig\s*\("), 0, lambda a: True, lambda a: ["null"],
     (_API + "combat/ShipAIConfig", ("<init>", "()V"), ("<init>", f"(L{_API}combat/ShipAPI;)V"))),
    ("isBeingIgnored", re.compile(r"\.\s*isBeingIgnored\s*\("), 0, lambda a: True, lambda a: ["false"],
     (_API + "combat/ShipAPI", ("isBeingIgnored", "()Z"), ("isBeingIgnored", "(Z)Z"))),
    ("getOfficerSalary", re.compile(r"\bMisc\s*\.\s*getOfficerSalary\s*\("), 1, lambda a: bool(_PLAIN_REFERENCE.match(a[0])),
     lambda a: [a[0], f" Misc.isMercenary({a[0].strip()})", " false", " false"], _SALARY_GATE),
    ("getOfficerSalary", re.compile(r"\bMisc\s*\.\s*getOfficerSalary\s*\("), 2, lambda a: True,
     lambda a: a + [" false", " false"], _SALARY_GATE),
    ("pickPortraitPreferNonDuplicate", re.compile(r"\bpickPortraitPreferNonDuplicate\s*\("), 2, lambda a: True, lambda a: a + [" null"],
     _PORTRAIT_GATE),
]
# (rule, argument count) -> the build in which the call's meaning changed while its form stayed.
MEANING_SINCE = {("getOfficerSalary", 2): "0.98.5a"}
NOTES = {
    "addMarket": "RC8 has only addMarket(MarketAPI, boolean withJunkAndChatter)",
    "TileParams": "RC8 added a trailing String name",
    "addNebulaFromPNG": "RC8 dropped 0.7's (..., String terrain) form; its own form adds a trailing StarAge, passed as null "
                        "(the age every RC10 star system has until one is set)",
    "addCondition": "RC8 dropped 0.7's boolean flag",
    "ShipAIConfig": "the target has only ShipAIConfig(ShipAPI shipIfAny); null keeps RC8's defaults",
    "isBeingIgnored": "the target has only isBeingIgnored(boolean byAlly); false is RC8's meaning",
    "getOfficerSalary": "the target dropped the one-argument form and gave the two-argument form's boolean a new meaning "
                        "(mercenary -> checkIfInPopulatedSystem)",
    "pickPortraitPreferNonDuplicate": "the target added a trailing Random; null picks as RC8 did (vanilla passes null too)",
}


def _gate_open(gate: tuple, vanilla_core: Path | None) -> bool:
    if vanilla_core is None:
        return False
    from . import linkage

    info = linkage.core_index(str(Path(vanilla_core).expanduser().resolve())).get(gate[0])
    return info is not None and gate[1] not in info.methods and gate[2] in info.methods


def _made_for_the_old_meaning(rule: tuple, mod_root: Path | None) -> bool:
    from .jar_call_rewrites import mod_made_before

    since = MEANING_SINCE.get((rule[0], rule[2]))
    return since is None or (mod_root is not None and mod_made_before(mod_root, since))


def active_rules(vanilla_core: Path | None = None) -> list[tuple]:
    """RULES plus each TARGET_RULES entry whose gate the target core opens, as 5-tuples. `suspects` holds back a rule for a call
    that only changed meaning (`MEANING_SINCE`) unless the mod was made before the change."""
    return list(RULES) + [rule[:5] for rule in TARGET_RULES if _gate_open(rule[5], vanilla_core)]


def suspects(text: str, vanilla_core: Path | None = None, mod_root: Path | None = None) -> list[tuple[int, str, int, int]]:
    """(line, rule, start of the argument list '(', end ')') for each old-form call in comment-blanked source."""
    found = []
    for rule in active_rules(vanilla_core):
        name, pattern, count, test, _ = rule
        old_meaning: bool | None = None  # asked at the first call found: it reads the mod's files
        for match in pattern.finditer(text):
            open_index = match.end() - 1
            args = _arguments(text, open_index)
            if args is None:
                continue
            given = 0 if len(args) == 1 and not args[0].strip() else len(args)
            if given != count or not test(args):
                continue
            if name == "addMarket" and not _on_an_economy(text, match.start()):
                continue
            guard = _TEXT_GUARDS.get(name)
            if guard is not None and not guard(args, text):
                continue
            old_meaning = _made_for_the_old_meaning(rule, mod_root) if old_meaning is None else old_meaning
            if not old_meaning:
                break
            close = _close(text, open_index)
            found.append((text.count("\n", 0, match.start()) + 1, name, open_index, close))
    return sorted(found, key=lambda f: f[2])


def _close(text: str, open_index: int) -> int:
    depth = 0
    for i in range(open_index, len(text)):
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            depth -= 1
            if depth == 0:
                return i
    return -1


def rewrite(text: str, blank: str, vanilla_core: Path | None = None, mod_root: Path | None = None) -> tuple[str, int]:
    """Apply every rule to `text`, locating calls in `blank` (same offsets, comments and strings blanked)."""
    rules = {(name, count): fix for name, _, count, _, fix in active_rules(vanilla_core)}
    out, last, count = [], 0, 0
    for _, name, open_index, close in suspects(blank, vanilla_core, mod_root):
        if open_index < last or close < 0:
            continue
        # Argument boundaries from the blanked text (a comma inside a string literal is not one), text from the source.
        args, start, depth = [], open_index + 1, 0
        for i in range(open_index, close + 1):
            if blank[i] in "([{":
                depth += 1
            elif blank[i] in ")]}":
                depth -= 1
            if (blank[i] == "," and depth == 1) or i == close:
                args.append(text[start:i])
                start = i + 1
        given = 0 if len(args) == 1 and not args[0].strip() else len(args)
        out.append(text[last:open_index + 1] + ",".join(rules[(name, given)](args)) + ")")
        last = close + 1
        count += 1
    out.append(text[last:])
    return "".join(out), count
