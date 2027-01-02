"""Classes named in mod data that the game cannot find when it loads that data (moved out of scan_references, ROADMAP-3 106.3, E6)."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from ..game_csv import game_rows
from ..models import ScanResult
from .scan_classfile import _dependency_jar_class_names, game_loaded_jars, iter_class_files_in_jars
from .scan_common import _relative
from .scan_content import _in_its_own_file, _source_class_index
from .scan_dependencies import _dependency_roots
from .scan_faction_files import dependencies_seen
from .scan_jarchecks import _vanilla_api_jar_class_info, _vanilla_loose_script_fqns
from .scan_json import _listed, _load_lenient_json_file
from .scan_spec_files import spec_files, weapon_files

_EXTERNAL_DEPENDENCY_PREFIXES = ("org.lazywizard", "org.magiclib", "org.dark", "lunalib", "exerelin")
# (file, field): the tables and lists whose classes the game loads while it starts (RC8-94), or for weapons as they are read.
CLASS_COLUMNS = (
    ("data/hullmods/hull_mods.csv", "script"), ("data/shipsystems/ship_systems.csv", "script"), ("data/campaign/submarkets.csv", "script"),
    ("data/campaign/industries.csv", "plugin"), ("data/campaign/market_conditions.csv", "script"), ("data/campaign/special_items.csv", "plugin"),
    ("data/campaign/abilities.csv", "plugin"), ("data/campaign/abilities.csv", "ai"), ("data/world/generators.csv", "className"),
    ("data/campaign/bar_events.csv", "plugin"), ("data/campaign/person_missions.csv", "plugin"))  # both in RC10 (2027-01-01)
_ENTITIES = "data/config/custom_entities.json"
CLASS_KEYS = ((_ENTITIES, "pluginClass"), ("data/config/battle_objectives.json", "effectClass"),
              ("data/campaign/terrain.json", "plugin"), ("data/campaign/events.json", "script"))
# The fields of a .system, and of a .wpn or .proj, whose classes this check judges; vendor_closure.py follows the same ones.
SYSTEM_CLASS_FIELDS = ("statsScript", "aiScript")
# beamEffect and, in a .proj's behaviorSpec, onExplosionEffect go to the same class loader as everyFrameEffect (javap of RC10
# `WeaponSpecLoader` and the behaviorSpec reader, 2026-12-31; RC8-94).
SPEC_CLASS_FIELDS = ("onHitEffect", "everyFrameEffect", "onFireEffect", "beamEffect")
BEHAVIOR_CLASS_FIELDS = ("onExplosionEffect",)
Reference = tuple[str, str, str]  # file, field, class


def _is_external_dependency_class(fqn: str) -> bool:
    """True when a FQN matches a known third-party library/mod API package we cannot see the jar for."""
    lower = fqn.lower()
    return lower.startswith(_EXTERNAL_DEPENDENCY_PREFIXES) or lower.startswith("data.scripts.util.magic")


def _collect_csv_column_class_refs(path: Path, column: str, root: Path, references: list[Reference]) -> None:
    """The column's cells, from the rows the game keeps (RC8-47)."""
    for row in game_rows(path) or [] if path.is_file() else []:
        value = (row.get(column) or "").strip()
        if value and not value.startswith("#"):
            references.append((_relative(root, path), column, value))


def _named(data: object, fields: tuple[str, ...]) -> Iterator[tuple[str, str]]:
    if not isinstance(data, dict):
        return
    for field in fields:
        value = data.get(field)
        if isinstance(value, str) and value.strip() and not value.strip().startswith("#"):
            yield field, value.strip()


def _table_references(root: Path) -> list[Reference]:
    references: list[Reference] = []
    for table, column in CLASS_COLUMNS:
        _collect_csv_column_class_refs(root / table, column, root, references)
    weapons = root / "data" / "weapons" / "weapon_data.csv"
    rows = (game_rows(weapons) or []) if weapons.is_file() else []
    for column in rows[0] if rows else ():
        if column and "script" in column.lower():
            _collect_csv_column_class_refs(weapons, column, root, references)
    for file, key in CLASS_KEYS:
        data = _load_lenient_json_file(root / file) if (root / file).is_file() else None
        for entry in data.values() if isinstance(data, dict) else ():
            references += [(file, field, value) for field, value in _named(entry, (key,))]
    return references


def _spec_references(root: Path) -> list[Reference]:
    references: list[Reference] = []
    groups = ((spec_files(root, ".system"), SYSTEM_CLASS_FIELDS),
              (weapon_files(root), SPEC_CLASS_FIELDS), (spec_files(root, ".proj"), SPEC_CLASS_FIELDS))
    for paths, fields in groups:
        for path in paths:
            spec = _load_lenient_json_file(path)
            behavior = _named(spec.get("behaviorSpec"), BEHAVIOR_CLASS_FIELDS) if isinstance(spec, dict) else ()
            references += [(_relative(root, path), field, value) for field, value in (*_named(spec, fields), *behavior)]
    # .skill files name their effect classes under effectGroups[].effects[].script (Ironclads' ordnance_expert.skill named
    # data.characters.skills.scripts.OrdnanceExpertEffect1, a 0.7.2 vanilla loose script RC8 no longer has: Fatal
    # 'Error loading [...]' at startup, GRP10L-20261005).
    for skill in sorted(root.rglob("*.skill")):
        if "disabled_files" in skill.relative_to(root).parts:
            continue
        spec = _load_lenient_json_file(skill)
        for group in _listed(spec, "effectGroups") if isinstance(spec, dict) else []:
            for effect in _listed(group, "effects") if isinstance(group, dict) else []:
                references += [(_relative(root, skill), "skill-effect-script", value) for _field, value in _named(effect, ("script",))]
    return references


def _settings_references(root: Path) -> list[Reference]:
    from ..mod_files import read_mod_info

    # rules.csv commands are judged by scan_rule_commands (rule-command-not-provided, item 100.9).
    references: list[Reference] = []
    settings_path = root / "data" / "config" / "settings.json"
    settings = _load_lenient_json_file(settings_path)
    plugins = settings.get("plugins") if isinstance(settings, dict) else None
    named = ([(f"plugins.{key}", value) for key, value in plugins.items()] if isinstance(plugins, dict)
             else [("plugins", value) for value in plugins] if isinstance(plugins, list) else [])
    references += [(_relative(root, settings_path), field, value.strip()) for field, value in named if isinstance(value, str) and value.strip()]
    references += [("mod_info.json", field, value) for field, value in _named(read_mod_info(root), ("modPlugin",))]
    return references


def game_class_references(root: Path) -> list[Reference]:
    """Every class the mod's data names for the game to load, once each."""
    return list(dict.fromkeys([*_table_references(root), *_spec_references(root), *_settings_references(root)]))


def _entities_never_loaded(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None) -> dict[str, str]:
    """{class: entity} of the custom_entities.json entries whose `baseId` leads to no entity. The game tries such an entry ten times
    and then leaves it out without a word, so its class is never asked for (javap of RC10 `SpecStore`, 2026-12-28; Epta Consortium's
    entry names itself). Empty when an entry may be based on a mod or a core this scan did not see."""
    own = _load_lenient_json_file(root / _ENTITIES) if (root / _ENTITIES).is_file() else None
    if not isinstance(own, dict):
        return {}
    entries: dict[str, Any] = {}
    providers = _dependency_roots(root, provider_roots)
    for folder in [*([vanilla_core] if vanilla_core else []), *providers]:
        data = _load_lenient_json_file(folder / _ENTITIES) if (folder / _ENTITIES).is_file() else None
        entries.update(data if isinstance(data, dict) else {})
    entries.update(own)
    all_seen = vanilla_core is not None and (vanilla_core / _ENTITIES).is_file() and dependencies_seen(root, providers)
    lost: dict[str, str] = {}
    asked_for: set[str] = set()
    for ident, entry in own.items():
        seen: set[str] = set()
        current: object = ident
        while isinstance(current, str) and current not in seen and isinstance(entries.get(current), dict):
            seen.add(current)
            current = entries[current].get("baseId")  # type: ignore[attr-defined]
        looped = isinstance(current, str) and current in seen
        classes = {value for _field, value in _named(entry, ("pluginClass",))}
        if current and (looped or all_seen):
            lost.update({value: ident for value in classes})
        else:
            asked_for |= classes
    return {name: ident for name, ident in lost.items() if name not in asked_for}


def _loadable_sources(root: Path, sources: dict[str, str]) -> set[str]:
    """The source classes the game compiles by itself: those at the path their package names, in the file of their outermost class
    (RC10's Janino finds `Foo` and `Foo$Bar` in Foo.java, not a second class beside them). A source under src/ is for the build alone."""
    from ..system_reachability import loadable_source

    return {name for name, file in sources.items() if _in_its_own_file(name, file) and loadable_source(root, root / file)}


def _provider_classes(root: Path, provider_roots: list[Path] | None) -> tuple[set[str], list[str]]:
    """(every class of the mod's dependencies and of theirs, in jars and loose sources: the game loads them all together (104.61 e), the
    jars of theirs that could not be read)."""
    from ..mod_files import read_mod_info
    from ..system_reachability import loadable_source

    seen: set[Path] = set()
    own_id = (read_mod_info(root) or {}).get("id")
    waiting = _dependency_roots(root, provider_roots)
    names: set[str] = set()
    closed: list[str] = []
    while waiting:
        provider = waiting.pop()
        if provider in seen or provider == root:
            continue
        seen.add(provider)
        if own_id and (read_mod_info(provider) or {}).get("id") == own_id:  # an older copy of this mod, through a cycle: it is not loaded with it
            continue
        waiting += _dependency_roots(provider, provider_roots)
        for jar in game_loaded_jars(provider):
            unreadable: list[str] = []
            names |= {member.removesuffix(".class").replace("/", ".") for _jar, member, _data in iter_class_files_in_jars([jar], unreadable, java_names=True)}
            closed += [f"{provider.name}/{_relative(provider, jar)}"] if unreadable else []
        names |= {name for name, file in _source_class_index(provider).items()
                  if file.startswith("data/") and _in_its_own_file(name, file) and loadable_source(provider, provider / file)}  # what the game can find by name
    return names, closed


def _library_was_read(fqn: str, provided: set[str]) -> bool:
    """A visible dependency holds the library this class would be in: its first three package names (`org.lazywizard.lazylib`, not
    all of `org.lazywizard`, which Console Commands shares), or a Magic* helper beside it."""
    start = "data.scripts.util.Magic" if fqn.lower().startswith("data.scripts.util.magic") else ".".join(fqn.split(".")[:-1][:3]) + "."
    return any(name.startswith(start) for name in provided)


def _scan_data_class_references_missing(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """Every fully qualified class named in mod data must resolve to a class Starsector can actually load.

    Checked against: this mod's loaded jars (result.compiled_class_names), a loose .java source the game compiles, vanilla (when
    vanilla_core is supplied), a declared dependency (with provider_roots), or a known third-party library package (UNKNOWN,
    since that dependency's jar is not visible to BridgeForge). A row or line commented out with '#' is skipped, so it never fires
    for a deliberately disabled reference (e.g. Exigency's commented-out exigency_RepulsorRenderer combat_radar_plugins.csv row).
    """
    sources = _source_class_index(root)
    # A declared dependency's own jar (SEEKER 0.6.6's weapons name MagicLib's data.scripts.weapons.MagicVectorThruster,
    # which MagicLib 1.5.6 still ships for compatibility; 2026-09-28). Needs explicit provider_roots.
    found = set(result.compiled_class_names) | _loadable_sources(root, sources) | set(_dependency_jar_class_names(root, provider_roots))
    if vanilla_core is not None:
        found |= set(_vanilla_api_jar_class_info(vanilla_core)) | set(_vanilla_loose_script_fqns(vanilla_core))
    beyond: set[str] | None = None  # read only when a class is still missing
    reported = set((result.migration_context.get("configured_class_integrity") or {}).get("source_only") or [])
    unread: list[str] = list(result.migration_context.get("jars_not_opened") or [])
    unloaded = _entities_never_loaded(root, vanilla_core, provider_roots)
    for reference in game_class_references(root):
        class_name = reference[2]
        if class_name in found:
            continue
        if class_name in sources and class_name in reported:
            continue  # configured-source-class-missing-from-jar says it
        if reference[0] == _ENTITIES and class_name in unloaded:
            _report_never_asked_for(result, reference, unloaded[class_name])
            continue
        if vanilla_core is None and class_name.startswith("com.fs.") and class_name not in sources:
            # This is plausibly a vanilla engine class; without vanilla_core we cannot tell a genuine
            # vanilla reference (normal) from a removed/renamed API (a real bug) apart.
            _report_unverified(result, reference, "vanilla")
            continue
        if provider_roots:
            if beyond is None:
                beyond, closed = _provider_classes(root, provider_roots)
                unread += closed
            if class_name in beyond:
                continue
        if _is_external_dependency_class(class_name) and not _library_was_read(class_name, beyond or set()):
            _report_unverified(result, reference, "external")
            continue
        if unread:
            _report_unverified(result, reference, "jar", unread)
            continue
        _report_missing(result, reference, sources.get(class_name), vanilla_core is not None, _is_external_dependency_class(class_name))


def _report_unverified(result: ScanResult, reference: Reference, why: str, jars: Sequence[str] = ()) -> None:
    file, field, class_name = reference
    external = why == "external"
    if why == "jar":
        result.add(
            id="data-class-reference-missing", category="content", severity="low", classification="UNKNOWN", confidence="LOW",
            explanation="This class was found nowhere, but a jar of this mod, or of one it requires, could not be read and may hold it.",
            file=file, evidence=[f"field:{field}", f"class:{class_name}", *(f"jar-not-opened:{jar}" for jar in jars)])
        return
    result.add(
        id="data-class-reference-missing", category="content", severity="low", classification="UNKNOWN", confidence="LOW",
        explanation=("This class reference matches a known third-party library/mod API package (LazyLib, MagicLib, org.dark, LunaLib, Nexerelin). "
                     "BridgeForge cannot see that dependency's jar, so this cannot be verified as present; treat it as an external dependency "
                     "reference, unverified, not a defect.") if external else (
                     "This class reference is under com.fs.* (Starsector's own package namespace) and could not be checked against the mod's jars or "
                     "sources. No --vanilla-core was supplied, so BridgeForge cannot distinguish an ordinary vanilla-engine class reference from a "
                     "genuinely removed/renamed API; supply --vanilla-core to verify."),
        file=file, evidence=[f"field:{field}", f"class:{class_name}",
                             "external dependency, unverified" if external else "vanilla class, unverified (no vanilla core supplied)"])


def _report_never_asked_for(result: ScanResult, reference: Reference, entity: str) -> None:
    file, field, class_name = reference
    result.add(
        id="data-class-reference-missing", category="content", severity="low", classification="REVIEW", confidence="HIGH",
        explanation="This class does not exist, but the game never asks for it: the entity's baseId leads to no entity, so the game leaves the whole "
                    "entry out without a message (RC8-94). Nothing stops; whatever places this entity gets none. Correct baseId and restore the class, "
                    "or drop the entry.",
        file=file, evidence=[f"field:{field}", f"class:{class_name}", f"entity-never-loaded:{entity}"])


def _report_missing(result: ScanResult, reference: Reference, source: str | None, core: bool, library: bool) -> None:
    """`source`: the class exists as a source the game never compiles. `library`: the visible copy of a library lacks it."""
    file, field, class_name = reference
    absent = library and source is None
    result.add(
        id="data-class-reference-missing", category="content", severity="critical", classification="REVIEW" if absent else "MANUAL",
        confidence="MEDIUM" if absent or not core else "HIGH",
        explanation="A fully qualified class named in mod data does not resolve to any class in this mod's loaded jars, a loose data/scripts source "
                    "file, or (when supplied) the vanilla core. Loading this row/field at runtime throws a class-not-found-class crash. Confirm "
                    "whether the class was removed, renamed, or simply not rebuilt into the jar, then restore it or remove the reference."
                    + (f" Its source is at {source}, which the game does not compile: build it into the mod's jar." if source else "")
                    + (" The copy of the library this scan read has no such class; another version of it may." if absent else ""),
        file=file, evidence=[f"field:{field}", f"class:{class_name}", *([f"source-only:{source}"] if source else []),
                             *(["declared dependency read, class absent"] if absent else [])])
