"""Jar calls whose target's signature or meaning changed, rewritten in the bytecode (2026-11-15, 0.98.5a-RC3).

`target-impact` RC8 -> 0.98.5a-RC3 found `new ShipAIConfig()` in 24 jars, several with no source to recompile. The
source rule (`signature_rewrites.TARGET_RULES`) writes `new ShipAIConfig(null)`; this does the same to compiled
classes: push the constant right before the call and call the new descriptor (`bytecode.append_constant_argument`,
ASM). Each rule is gated on the target core's own API jar, exactly as its source twin, and carries the same evidence:

- `ShipAIConfig.<init>()V` -> `<init>(Lcom/fs/starfarer/api/combat/ShipAPI;)V` with null: RC8's no-argument constructor
  set the defaults the new one keeps for a null ship (both versions' `starfarer.api.zip`). 0.98.5a-RC7 has the
  no-argument constructor again (`api-diff` RC3 -> RC7, 2026-11-17), so this gate opens only on RC3 (ROADMAP-3 item 93.25).
- `ShipAPI.isBeingIgnored()Z` -> `isBeingIgnored(Z)Z` with false: RC8's javadoc "ignored by enemy ships"; 0.98.5a
  returns false for byAlly=true.

ROADMAP-3 item 100.22 (owner 2026-12-19, "Yes") adds three, read from the RC8, RC9 and RC10 `starfarer.api.zip` sources:

- `Misc.getOfficerSalary(PersonAPI)F` -> `(PersonAPI,ZZZ)F` with `(p, Misc.isMercenary(p), false, false)`. RC8's body is
  `getOfficerSalary(officer, Misc.isMercenary(officer))` and its two-argument form applied only the mercenary multiplier
  (RC8 Misc.java 4416-4430). RC10's four-argument form with both checks false applies no inactive (x0.1 for an officer
  flagged `$inactive`) or populated-system multiplier (RC10 Misc.java 4514-4535), so this is RC8's formula, as the source
  twin writes it. It is not `(p, false)`: that form now means checkIfInPopulatedSystem and would itself match the next rule.
- `Misc.getOfficerSalary(PersonAPI,Z)F` -> `(PersonAPI,ZZZ)F` with `false, false`. The descriptor survives, so the call
  links: RC8's boolean was `mercenary`, RC9's and RC10's is `checkIfInPopulatedSystem` (RC10 Misc.java 4511), so a
  mercenary's pay computed at a colony comes out at the populated-system rate instead (Better Colonies' `bc_sleeper`,
  `getOfficerSalary(getActivePerson(), true)`). Vanilla's own hire offers changed to `(person, false)` (OfficerManagerEvent
  426, 762). The old descriptor still exists, so the usual gate ("old member absent") cannot open it: `meaning` names the
  parameter whose name changed, and the gate opens only when the target's `starfarer.api.zip` declares the method with
  another name there (`api_sources.parameter_names`; no zip, no rule), and only for a mod whose author declared a build
  before 0.98.5a, the first with the new name (`mod_made_before`: original/'s mod_info first, since working/ may already
  be stamped with the target; nothing declared, no rule). A mod made for 0.98.5a means checkIfInPopulatedSystem.
- `BaseSalvageSpecial.setExtraSalvage(CargoAPI,MemoryAPI,F)V` -> `addExtraSalvage`, same static descriptor (`new_member`;
  `bytecode.rename_method_call`). 0.9.1a's body set a fresh ExtraSalvage in memory (jaghaimo/starsector-api commit 12408ff,
  BaseSalvageSpecial.java 49-52); 0.95a and RC10 have only addExtraSalvage, which merges into extra salvage already there
  (RC10 BaseSalvageSpecial.java 58-67). Called once on fresh memory, as DME's system generators do, both leave the same.
  Only that descriptor: the instance `setExtraSalvage(CargoAPI)V` became `addTempExtraSalvage`, another rule if ever.

The jar is rebuilt entry by entry with each entry's original ZipInfo, as `patch-jar-class` does (live-proven); only the
rewritten classes' bytes change. Entries are read with `zipsafe.read_limited`.
"""
from __future__ import annotations

import io
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .signature_rewrites import _PORTRAIT_OLD
from .zipsafe import MAX_CLASS_BYTES, is_signature_file, read_limited

_API = "com/fs/starfarer/api/"
INVOKEVIRTUAL, INVOKESPECIAL, INVOKESTATIC, INVOKEINTERFACE = 182, 183, 184, 185
_PERSON = f"L{_API}characters/PersonAPI;"
_SALVAGE_SET = f"(L{_API}campaign/CargoAPI;L{_API}campaign/rules/MemoryAPI;F)V"


@dataclass(frozen=True)
class Meaning:
    """A parameter whose name the target changed: (dotted owner, method, source types, parameter index, the old name, the
    first game version with the new name)."""
    owner: str
    method: str
    types: tuple[str, ...]
    index: int
    old_name: str
    since: str


@dataclass(frozen=True)
class CallRule:
    name: str
    owner: str
    member: str
    descriptor: str
    opcode: int
    new_descriptor: str
    # "null", "false", several of them comma-separated, the first optionally "static:OWNER:NAME:(T)R" (100.22), or
    # "getter:NAME:()I:K" (the receiver's NAME() + K; 95.14). Empty for a rename.
    constant: str
    new_member: str = ""  # a same-descriptor rename (100.22)
    meaning: Meaning | None = None  # the old descriptor survives with another meaning (100.22)

    @property
    def gate(self) -> tuple[str, tuple[str, str], tuple[str, str]]:
        return (self.owner, (self.member, self.descriptor), (self.new_member or self.member, self.new_descriptor))

    def label(self) -> str:
        if self.new_member:
            return f"{self.owner.replace('/', '.')}.{self.member}{self.descriptor} -> {self.new_member} (same descriptor)"
        meaning = f"; its parameter {self.meaning.old_name} changed meaning" if self.meaning else ""
        return f"{self.owner.replace('/', '.')}.{self.member}{self.descriptor} -> {self.new_descriptor} ({self.constant}{meaning})"


RULES = (
    CallRule("ShipAIConfig", _API + "combat/ShipAIConfig", "<init>", "()V", INVOKESPECIAL, f"(L{_API}combat/ShipAPI;)V", "null"),
    CallRule("isBeingIgnored", _API + "combat/ShipAPI", "isBeingIgnored", "()Z", INVOKEINTERFACE, "(Z)Z", "false"),
    # null is RC8's behaviour: 0.98.5a picks with the Random only when one is given (signature_rewrites, item 91).
    CallRule("pickPortraitPreferNonDuplicate", _API + "impl/campaign/events/OfficerManagerEvent", "pickPortraitPreferNonDuplicate",
             _PORTRAIT_OLD, INVOKESTATIC, _PORTRAIT_OLD.replace(";)", ";Ljava/util/Random;)"), "null"),
    # RC8's reportSuccess() counted one success (successesThisLevel++). RC7's reportSuccess(int completedLevel) counts one
    # exactly when completedLevel == getLevel() + 1 (both versions' starfarer.api.zip, read 2026-11-19); RC7's own caller,
    # PersonBountyIntel, passes its bounty's level, which a rule for every mod cannot know. So getLevel() + 1 keeps RC8's
    # progression (ROADMAP-3 95.14; Vayra's Sector's VayraPersonBountyIntel and VayraUniqueBountyIntel make the call).
    CallRule("reportSuccess", _API + "impl/campaign/shared/PersonBountyEventData", "reportSuccess", "()V", INVOKEVIRTUAL, "(I)V",
             "getter:getLevel:()I:1"),
    # 100.22, evidence in the module docstring. Both salary rules write the four-argument form, so neither makes a call the
    # other matches, and a second fix run finds nothing.
    CallRule("getOfficerSalaryMeaning", _API + "util/Misc", "getOfficerSalary", f"({_PERSON}Z)F", INVOKESTATIC, f"({_PERSON}ZZZ)F",
             "false,false", meaning=Meaning("com.fs.starfarer.api.util.Misc", "getOfficerSalary", ("PersonAPI", "boolean"), 1, "mercenary",
                                                                                         "0.98.5a")),
    CallRule("getOfficerSalary", _API + "util/Misc", "getOfficerSalary", f"({_PERSON})F", INVOKESTATIC, f"({_PERSON}ZZZ)F",
             f"static:{_API}util/Misc:isMercenary:({_PERSON})Z,false,false"),
    CallRule("setExtraSalvage", _API + "impl/campaign/rulecmd/salvage/special/BaseSalvageSpecial", "setExtraSalvage", _SALVAGE_SET,
             INVOKESTATIC, _SALVAGE_SET, "", new_member="addExtraSalvage"),
)


def _rule_open(rule: CallRule, vanilla_core: Path | None) -> bool:
    from .signature_rewrites import _gate_open

    if rule.meaning is None:
        if not _gate_open(rule.gate, vanilla_core):
            return False
    else:  # the old descriptor stays: both members must exist, and the target's source must have renamed the parameter
        from . import linkage
        from .api_sources import parameter_names

        if not vanilla_core:
            return False
        info = linkage.core_index(str(Path(vanilla_core).expanduser().resolve())).get(rule.owner)
        if info is None or rule.gate[1] not in info.methods or rule.gate[2] not in info.methods:
            return False
        names = parameter_names(Path(vanilla_core).expanduser().resolve(), rule.meaning.owner, rule.meaning.method, rule.meaning.types)
        if names is None or len(names) <= rule.meaning.index or names[rule.meaning.index] == rule.meaning.old_name:
            return False
    static = next((v for v in rule.constant.split(",") if v.startswith("static:")), None)
    if static is not None:  # the static method the rule calls must be on the target too
        from . import linkage

        if not vanilla_core:
            return False
        _, owner, member, descriptor = static.split(":")
        info = linkage.core_index(str(Path(vanilla_core).expanduser().resolve())).get(owner)
        return info is not None and (member, descriptor) in info.methods
    return True


def active_rules(vanilla_core: Path | None) -> list[CallRule]:
    return [rule for rule in RULES if _rule_open(rule, vanilla_core)]


def matching_rule(owner: str, member: str, descriptor: str, vanilla_core: Path | None) -> CallRule | None:
    """The active rule for one unresolved reference (as `linkage` reports it), or None."""
    return next((r for r in active_rules(vanilla_core) if (r.owner, r.member, r.descriptor) == (owner, member, descriptor)), None)


def _class_entries(jar: Path, rules: list[CallRule]) -> dict[str, list[CallRule]]:
    """{jar entry: rules whose call it makes}, from the constant pool (no JVM)."""
    from .linkage import MAX_LINKAGE_ENTRIES, parse_class
    from .scan.scan_classfile import iter_class_files_in_jars

    found: dict[str, list[CallRule]] = {}
    # The scan calls this too (100.22): an unreadable jar, or an entry that cannot be read, is skipped, as linkage skips them.
    for _jar, name, data in iter_class_files_in_jars([jar], max_entries=MAX_LINKAGE_ENTRIES):
        parsed = parse_class(data)
        hits = [r for r in rules if ("method", r.owner, r.member, r.descriptor) in parsed.refs] if parsed is not None else []
        if hits:
            found[name] = hits
    return found


def _version_key(version: str) -> tuple[int, ...] | None:
    from .game_version import base_version

    numbers = base_version(version)[:-1].split(".") if version else []
    return tuple(int(n) for n in numbers) if numbers and all(n.isdigit() for n in numbers) else None


def _author_build(root: Path) -> object:
    """The build the author declared: the mod_info under the `original/` beside this folder (a workspace's working/, an archive's
    Done/<Mod>/<Mod>), or of the workspace it is a copy inside of (an escalation's sandbox), else the folder's own. A revived copy
    is stamped with the target, so its own mod_info says nothing about the author."""
    from .mod_files import read_mod_info
    from .revive_version import _declared_game_version

    root = root.resolve()
    for folder in root.parents:
        if (folder / "original").is_dir() and (folder == root.parent or (folder / "working").is_dir()):
            declared = _declared_game_version(folder)
            if declared:
                return declared
    return (read_mod_info(root) or {}).get("gameVersion")


def mod_made_before(mod_root: Path, since: str) -> bool:
    """True when the mod's author declared a game version older than `since`. False when none is declared or readable."""
    declared = _author_build(Path(mod_root))
    made, limit = _version_key(declared) if isinstance(declared, str) else None, _version_key(since)
    return made is not None and limit is not None and made < limit


def _rules_for(vanilla_core: Path | None, mod_root: Path | None) -> list[CallRule]:
    """The active rules, less a meaning rule unless the mod was made before the parameter changed meaning."""
    return [r for r in active_rules(vanilla_core)
            if r.meaning is None or (mod_root is not None and mod_made_before(mod_root, r.meaning.since))]


def meaning_changed_calls(jars: list[Path], vanilla_core: Path | None, mod_root: Path | None) -> dict[str, list[CallRule]]:
    """{"jar name!entry": active meaning rules it calls}: calls that link on the target but mean something else (100.22)."""
    rules = [r for r in _rules_for(vanilla_core, mod_root) if r.meaning is not None]
    found: dict[str, list[CallRule]] = {}
    for jar in jars if rules else []:
        for entry, hits in _class_entries(jar, rules).items():
            found[f"{jar.name}!{entry}"] = hits
    return found


def _apply(rule: CallRule, current: Path, following: Path, count: int) -> int:
    from .bytecode.bytecode import append_constant_argument, rename_method_call

    if rule.new_member:
        return rename_method_call(current, following, rule.owner, rule.member, rule.descriptor, rule.opcode, rule.new_member, count)
    return append_constant_argument(current, following, rule.owner, rule.member, rule.descriptor, rule.opcode,
                                    rule.new_descriptor, rule.constant, count)


def rewrite_jar(jar: Path, vanilla_core: Path | None, mod_root: Path | None = None) -> tuple[bytes | None, list[dict]]:
    """(new jar bytes or None when nothing applies, one record per rewritten class and rule). A meaning rule applies only
    with the `mod_root` of a mod made before the change (`mod_made_before`)."""
    from .bytecode.bytecode import inspect_bytecode

    rules = _rules_for(vanilla_core, mod_root)
    if not rules:
        return None, []
    targets = _class_entries(jar, rules)
    if not targets:
        return None, []
    replaced: dict[str, bytes] = {}
    records: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="bf-jar-calls-") as directory, zipfile.ZipFile(jar) as archive:
        work = Path(directory)
        for index, (entry, hits) in enumerate(sorted(targets.items())):
            current = work / f"{index}-0.class"
            current.write_bytes(read_limited(archive, archive.getinfo(entry), MAX_CLASS_BYTES))
            for step, rule in enumerate(hits, 1):
                references = inspect_bytecode([current])["classes"][0]["references"]
                count = sum(1 for ref in references if ref.get("kind") == "method" and ref.get("owner") == rule.owner
                            and ref.get("name") == rule.member and ref.get("descriptor") == rule.descriptor and ref.get("opcode") == rule.opcode)
                if not count:
                    continue  # referenced through another opcode (invokevirtual on a subclass): not this rule's shape
                following = work / f"{index}-{step}.class"
                done = _apply(rule, current, following, count)
                records.append({"class": entry, "rule": rule.name, "calls": done, "change": rule.label()})
                current = following
            if current.name != f"{index}-0.class":
                replaced[entry] = current.read_bytes()
        if not replaced:
            return None, []
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
            for info in archive.infolist():
                if is_signature_file(info.filename):
                    continue
                target.writestr(info, replaced.get(info.filename) or read_limited(archive, info))
    return buffer.getvalue(), records
