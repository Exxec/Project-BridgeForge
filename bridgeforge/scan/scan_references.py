"""Reference checks: data class references, unresolved content ids, asset references, descriptions."""
from __future__ import annotations

import re
from bridgeforge.cut_list import first_items
from ..models import ScanResult
from collections import Counter
from pathlib import Path
from .scan_class_references import (  # noqa: F401
    _EXTERNAL_DEPENDENCY_PREFIXES, _collect_csv_column_class_refs, _is_external_dependency_class, _scan_data_class_references_missing)
from .scan_common import _relative
from .scan_dependencies import _dependency_roots
from .scan_json import _listed, _load_lenient_json_file, _read_csv_rows, _read_csv_rows_lenient
from .scan_ships import _csv_id_index, _ship_file_index, _skin_index, _wpn_type_size_index
from .scan_spec_files import spec_files


_RULE_COMMAND_PATTERN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)")


VANILLA_RULE_COMMAND_PACKAGE = "com.fs.starfarer.api.impl.campaign.rulecmd"


def _rule_command_packages(root: Path, vanilla_core: Path | None, provider_roots: list[Path] | None) -> set[str]:
    """Packages the game looks a rules.csv command up in (98.9).

    RC9's `com.fs.starfarer.campaign.rules.A` (javap 2026-11-26): its static initializer copies the merged settings'
    `ruleCommandPackages` entries as they are written, and adds `VANILLA_RULE_COMMAND_PACKAGE` only when that key is missing
    (its JSONException handler); `getCommandClass(command)` then tries `loadClass(package + "." + command)` for each entry
    and throws "Command [X] not found in packages" otherwise. The list merges across settings.json files (lists add, RC8-02),
    so vanilla's, the mod's and each declared dependency's entries all count. Wide Horizons Content 1.5.1b lists
    `org.widehorizons.rulecmd`, whose commands are in its dependency Wide Horizons Core's jar."""
    folders = [root, *_dependency_roots(root, provider_roots), *([vanilla_core] if vanilla_core is not None else [])]
    packages: set[str] = set()
    for folder in folders:
        settings = _load_lenient_json_file(Path(folder) / "data" / "config" / "settings.json")
        listed = settings.get("ruleCommandPackages") if isinstance(settings, dict) else None
        if isinstance(listed, list):
            packages |= {entry for entry in listed if isinstance(entry, str) and entry}  # verbatim: the game trims nothing
    return packages or {VANILLA_RULE_COMMAND_PACKAGE}


def _dependency_content_ids(root: Path, provider_roots: list[Path] | None) -> dict[str, set[str]]:
    """Hull mod, weapon, wing and hull ids a declared dependency defines (SEEKER 0.6.6 builds MagicLib's
    ML_interferenceWarning into its hulls; 2026-09-28). Explicit provider_roots only, like _dependency_jar_class_names;
    the union over every copy of each dependency (_dependency_roots)."""
    found: dict[str, set[str]] = {"hullmod": set(), "weapon": set(), "wing": set(), "hull": set()}
    for dep in _dependency_roots(root, provider_roots):
        found["hullmod"] |= set(_csv_id_index(dep / "data" / "hullmods" / "hull_mods.csv", None))
        found["weapon"] |= set(_csv_id_index(dep / "data" / "weapons" / "weapon_data.csv", None))
        found["wing"] |= set(_csv_id_index(dep / "data" / "hulls" / "wing_data.csv", None))
        found["hull"] |= set(_ship_file_index(dep, None)) | set(_skin_index(dep, None))  # by the id inside the file, skins too (106.3, E11)
    return found


def _scan_unresolved_content_references(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """Hull mods, wings, weapons and hulls used by the mod's data but defined by neither it nor vanilla.

    Communist Clouds builds `vayra_red_army` into its hulls and fields `vayra_*` wings and weapons: it
    is a Vayra's Sector add-on, which its mod_info didn't declare and no check noticed (2026-09-14).
    """
    if vanilla_core is None:
        return
    from .scan_hull_needs import scan_hull_needs
    from .scan_spec_links import scan_spec_links

    scan_hull_needs(root, result, vanilla_core, provider_roots)
    scan_spec_links(root, result, vanilla_core, provider_roots)
    weapons = set(_csv_id_index(root / "data" / "weapons" / "weapon_data.csv", vanilla_core / "data" / "weapons" / "weapon_data.csv")) | set(_wpn_type_size_index(root, vanilla_core))
    hull_mods = set(_csv_id_index(root / "data" / "hullmods" / "hull_mods.csv", vanilla_core / "data" / "hullmods" / "hull_mods.csv"))
    wings = set(_csv_id_index(root / "data" / "hulls" / "wing_data.csv", vanilla_core / "data" / "hulls" / "wing_data.csv"))
    skins = _skin_index(root, vanilla_core)
    hulls = set(_ship_file_index(root, vanilla_core)) | set(skins)
    if not (weapons and hull_mods and wings and hulls):
        return
    from_dependencies = _dependency_content_ids(root, provider_roots)
    weapons |= from_dependencies["weapon"]
    hull_mods |= from_dependencies["hullmod"]
    wings |= from_dependencies["wing"]
    hulls |= from_dependencies["hull"]
    missing: dict[str, dict[str, set[str]]] = {"hullmod": {}, "wing": {}, "weapon": {}, "hull": {}}
    misplaced: list[tuple[str, str]] = []

    def check(kind: str, ident: object, known: set[str], where: str) -> None:
        if isinstance(ident, str) and ident.strip() and ident not in known:
            missing[kind].setdefault(ident, set()).add(where)

    for path in sorted(path for suffix in (".variant", ".ship", ".skin") for path in spec_files(root, suffix)):
        spec = _load_lenient_json_file(path)
        if not isinstance(spec, dict):
            continue
        where = _relative(root, path)
        # Not removeBuiltInMods: the game only takes those ids out of a list (javap of RC10 `ShipHullSpecLoader`, 2026-12-31).
        for key in ("hullMods", "permaMods", "sMods", "builtInMods"):
            for ident in _listed(spec, key):
                check("hullmod", ident, hull_mods, where)
        for key in ("wings", "builtInWings"):
            for ident in _listed(spec, key):
                if key == "builtInWings" and isinstance(ident, str) and ident not in wings and ident in hull_mods:
                    misplaced.append((where, ident))  # a hull mod under the wings key (The Nomads' nom_komodo_p)
                    continue
                check("wing", ident, wings, where)
        for group in _listed(spec, "weaponGroups"):
            if isinstance(group, dict) and isinstance(group.get("weapons"), dict):
                for ident in group["weapons"].values():
                    check("weapon", ident, weapons, where)
        if isinstance(spec.get("builtInWeapons"), dict):
            for ident in spec["builtInWeapons"].values():
                check("weapon", ident, weapons, where)
        if path.suffix.lower() == ".variant":
            check("hull", spec.get("hullId"), hulls, where)
        if path.suffix.lower() == ".skin":
            check("hull", spec.get("baseHullId"), hulls, where)
    for where, ident in misplaced:
        result.add(
            id="builtin-wing-is-hullmod",
            category="hulls",
            severity="high",
            classification="REVIEW",
            confidence="DETERMINISTIC",
            explanation=(f"builtInWings lists '{ident}', which is a hull mod, not a wing (The Nomads' nom_komodo_p.ship listed "
                         "the vanilla advancedcore there, 2026-10-04). RC8 looks it up as a wing and does not find it. It "
                         "belongs under builtInMods."),
            file=where,
            evidence=[f"hullmod:{ident}", "key:builtInWings"],
        )
    unresolved = [(kind, ident, files) for kind, table in missing.items() for ident, files in sorted(table.items())]
    if not unresolved:
        return
    # The finding's evidence collapses this to counts and truncates at 25 (a human-readable
    # summary). The full per-id file list survives here for callers that need the exact edit list
    # (ROADMAP P14 item 4, the strip/vendor planner): which .variant/.ship/.skin loses which id.
    result.migration_context["unresolved_content_references"] = {
        kind: {ident: sorted(files) for ident, files in table.items()} for kind, table in missing.items() if table
    }
    prefixes = Counter(ident.split("_", 1)[0] + "_" for _kind, ident, _files in unresolved if "_" in ident)
    prefix_note = [f"common prefix: {prefix} ({count} ids)" for prefix, count in prefixes.most_common(3) if count > 1]
    declares = bool(result.metadata.get("dependencies") or result.metadata.get("requiredDependencies"))
    # ROADMAP P14 item 8: "defined nowhere" becomes "removed in a historical vanilla version; use
    # X" when the id is a known, catalogued removal (dependency_successors.json's own
    # removed-vanilla-content entries - the same catalogue dependency-substitutes already reads,
    # so a plain scan gets the same evidence a person running dependency-substitutes separately
    # would have had to look up by hand otherwise). Local import: substitutes.py imports from
    # scanner.py, so a module-level import here would be circular.
    from ..substitutes import load_successors

    known_removed = {entry.get("match"): entry for entry in load_successors() if entry.get("kind") == "removed-vanilla-content"}

    def describe(kind: str, ident: str, files: set[str]) -> str:
        base = f"{kind}:{ident} ({len(files)} file(s))"
        entry = known_removed.get(ident)
        if entry is not None:
            base += f" [removed-vanilla-content, not just missing: {entry.get('successor', '')}]"
        return base

    any_known = any(ident in known_removed for _kind, ident, _files in unresolved)
    explanation = "The mod's hulls, skins or variants use hull mods, wings, weapons or hulls that neither the mod nor vanilla defines. They must come from another mod, which then has to be installed (and declared in mod_info.json), or the specs fail to load." + (" The mod declares dependencies that may provide them; confirm." if declares else " The mod declares no dependency.")
    # Live RC8 evidence (P15 item 18, 2026-09-27): a variant naming a missing weapon stopped the game at
    # New Game with "Fatal: Weapon spec [...] not found!" (PRB-CID-FAIL-20260927); a missing hull mod was
    # dropped without a log line and the built variant no longer listed it (CID-FAIL2-20260927). Not so for a fleet: RC10 built a
    # fleet member from a stock variant naming one and stopped with a Fatal (RC10P-20261226-G2; RC8-86, ROADMAP-3 104.45).
    kinds = {kind for kind, _ident, _files in unresolved}
    if "weapon" in kinds:
        explanation += " A missing weapon in a variant stops RC8 with a Fatal dialog at New Game (live run, 2026-09-27)."
    if "hullmod" in kinds:
        explanation += " A missing hull mod in a variant stops RC10 with \"Fatal: Hullmod <id> not found!\" when a fleet gets that variant, which depends on the random fleets of a new game (live run, 2026-12-26)."
    if any_known:
        explanation += " At least one of these ids is a known vanilla-content removal with a catalogued successor (see the evidence below, and `dependency_successors.json`) - this is not just 'defined nowhere'."
    result.add(
        id="content-reference-unresolved",
        category="dependencies",
        # Severity from the live consequence (P15 item 22.3): a missing weapon or hull mod is a
        # Fatal; wings/hulls not yet observed live, so they keep "high".
        severity="critical" if kinds & {"weapon", "hullmod"} else "high",
        classification="REVIEW" if declares else "MANUAL",
        confidence="HIGH",
        explanation=explanation,
        evidence=prefix_note + first_items([describe(kind, ident, files) for kind, ident, files in unresolved], 25),
    )


def _hull_hints(row: dict[str, str]) -> set[str]:
    return {token.strip().upper() for token in (row.get("hints") or "").split(",") if token.strip()}


def _first_value_commented(row: dict) -> bool:
    """Starsector skips a CSV row whose first column starts with '#' (Exigency 0.8.01a keeps a commented copy of the
    header, "#name,id,...", as row 2, which read as a hull and a weapon named "id"; 2026-09-28)."""
    first = next(iter(row.values()), "") if row else ""
    return str(first or "").strip().startswith("#")


def _scan_description_missing(root: Path, result: ScanResult, vanilla_core: Path | None = None) -> None:
    """A mod hull/weapon/ship-system id with no matching descriptions.csv row of the right type.

    descriptions.csv rows are keyed by id, and Starsector does not require a mod to redeclare a row
    for an id it did not otherwise remove: a mod that reuses/rebalances a vanilla id (in weapon_data,
    ship_data, or ship_systems) inherits vanilla's description for that id unless it overrides it. So
    an id is "described" if it has a row in the mod's OWN descriptions.csv OR (when vanilla_core is
    given) vanilla's.
    """
    descriptions_path = root / "data" / "strings" / "descriptions.csv"
    described: dict[str, set[str]] = {}
    vanilla_descriptions_path = (vanilla_core / "data" / "strings" / "descriptions.csv") if vanilla_core else None
    if vanilla_descriptions_path is not None:
        for row in _read_csv_rows_lenient(vanilla_descriptions_path) or []:
            row_id = (row.get("id") or "").strip()
            row_type = (row.get("type") or "").strip().upper()
            if row_id and not row_id.startswith("#"):
                described.setdefault(row_id, set()).add(row_type)
    # Leniently, as vanilla's: one non-UTF-8 byte made _read_csv_rows return None and every hull look undescribed
    # (Scrapyard Armories, cp1252 0x92 on line 57: ~34 false findings; Musashi the same; ROADMAP-3 item 92.1, 2026-11-16).
    # The bad bytes are data-file-not-utf8's finding, not this one's.
    for row in _read_csv_rows_lenient(descriptions_path) or []:
        row_id = (row.get("id") or "").strip()
        row_type = (row.get("type") or "").strip().upper()
        if row_id and not row_id.startswith("#"):
            described.setdefault(row_id, set()).add(row_type)

    ship_files = _ship_file_index(root, None)
    # RC8's SpecStore applies weapon_data.csv / ship_systems.csv rows only to specs loaded from .wpn / .system
    # files, and skips the rest: "Ship system [ART_weaponPlatform] from ship_systems.csv not found in store"
    # (SEEKER-SOLO-20260928). A row with no spec, or a DECORATIVE weapon, is never shown, so it needs no
    # description (9 of 474 drafted rows were such, 2026-09-29).
    weapon_specs: dict[str, str] = {}
    system_specs: set[str] = set()
    # Only the mod's own specs: a row for a spec vanilla defines is a vanilla override, and vanilla owns its
    # description (Communist Clouds' skimmer_drone and traveldrive, 2026-09-29).
    for base in (root,):
        if base is None or not Path(base).is_dir():
            continue
        for path in spec_files(base, ".wpn"):
            spec = _load_lenient_json_file(path)
            spec_id = spec.get("id") if isinstance(spec, dict) and isinstance(spec.get("id"), str) else path.stem
            weapon_specs[str(spec_id)] = str(spec.get("type", "")).upper() if isinstance(spec, dict) else ""
        for path in spec_files(base, ".system"):
            spec = _load_lenient_json_file(path)
            system_specs.add(spec["id"] if isinstance(spec, dict) and isinstance(spec.get("id"), str) else path.stem)

    ship_data_path = root / "data" / "hulls" / "ship_data.csv"
    for row in _read_csv_rows(ship_data_path) or []:
        hull_id = (row.get("id") or "").strip()
        if not hull_id or hull_id.startswith("#") or _first_value_commented(row):
            continue
        hints = _hull_hints(row)
        if "HIDE_IN_CODEX" in hints or "MODULE" in hints:
            continue
        ship_json = ship_files.get(hull_id)
        if isinstance(ship_json, dict) and str(ship_json.get("hullSize") or "").strip().upper() == "FIGHTER":
            continue
        if "SHIP" in described.get(hull_id, set()):
            continue
        result.add(
            id="description-missing",
            category="content",
            severity="low",
            classification="REVIEW",
            confidence="DETERMINISTIC",
            explanation=f"Hull '{hull_id}' has no SHIP-type row in data/strings/descriptions.csv; the codex/refit screen will show a blank description.",
            file=_relative(root, ship_data_path),
            evidence=[f"hull:{hull_id}"],
        )

    weapon_data_path = root / "data" / "weapons" / "weapon_data.csv"
    for row in _read_csv_rows(weapon_data_path) or []:
        weapon_id = (row.get("id") or "").strip()
        if not weapon_id or weapon_id.startswith("#") or _first_value_commented(row):
            continue
        hints = {token.strip().upper() for token in (row.get("hints") or "").split(",") if token.strip()}
        if "SYSTEM" in hints:
            continue
        if not (row.get("OPs") or "").strip():
            continue
        if weapon_id == "id" or weapon_id not in weapon_specs or weapon_specs[weapon_id] == "DECORATIVE":
            continue  # a repeated header row, a CSV row with no loaded spec, or a decorative fixture: never shown
        if "WEAPON" in described.get(weapon_id, set()):
            continue
        result.add(
            id="description-missing",
            category="content",
            severity="low",
            classification="REVIEW",
            confidence="DETERMINISTIC",
            explanation=f"Weapon '{weapon_id}' has no WEAPON-type row in data/strings/descriptions.csv; the codex/refit screen will show a blank description.",
            file=_relative(root, weapon_data_path),
            evidence=[f"weapon:{weapon_id}"],
        )

    ship_systems_path = root / "data" / "shipsystems" / "ship_systems.csv"
    for row in _read_csv_rows(ship_systems_path) or []:
        system_id = (row.get("id") or "").strip()
        if _first_value_commented(row) or not system_id or system_id.startswith("#"):
            continue
        if system_id not in system_specs:
            continue  # no .system spec: RC8 skips the CSV row ("not found in store"), so nothing is shown
        if "SHIP_SYSTEM" in described.get(system_id, set()):
            continue
        result.add(
            id="description-missing",
            category="content",
            severity="low",
            classification="REVIEW",
            confidence="DETERMINISTIC",
            explanation=f"Ship system '{system_id}' has no SHIP_SYSTEM-type row in data/strings/descriptions.csv; the codex will show a blank description.",
            file=_relative(root, ship_systems_path),
            evidence=[f"ship-system:{system_id}"],
        )


def _asset_exists(candidate: str, root: Path, vanilla_core: Path | None) -> bool:
    normalized = candidate.strip().lstrip("/\\").replace("\\", "/")
    if not normalized:
        return True
    if (root / normalized).is_file():
        return True
    if vanilla_core is not None and (vanilla_core / normalized).is_file():
        return True
    return False


def _report_asset_reference_missing(result: ScanResult, root: Path, vanilla_core: Path | None, file: str, field: str, candidate: str,
                                    *, startup: bool = False) -> None:
    if _asset_exists(candidate, root, vanilla_core):
        return
    # RC8 resolves graphics and sounds across every enabled mod: a declared dependency's file is found (34.25,
    # 2026-10-04: the Interstellar Imperium and Mayasuran expansions' art was in the installed base mods).
    if any(_asset_exists(candidate, Path(dep), None) for dep in result.migration_context.get("dependency_roots") or []):
        return
    if vanilla_core is None:
        result.add(
            id="asset-reference-missing",
            category="assets",
            severity="low",
            classification="UNKNOWN",
            confidence="LOW",
            explanation=f"'{field}' references '{candidate}', which is not present in this mod. No --vanilla-core was supplied, so BridgeForge cannot tell this apart from a legitimate vanilla asset path.",
            file=file,
            evidence=[f"field:{field}", f"path:{candidate}", "no vanilla core supplied"],
        )
        return
    if startup:
        # 104.57: an id of its own, so that accepting missing pictures as a group cannot also accept a start-up crash. It did
        # for Terraformers' two sounds (RC10X-20261226-R1G35: Fatal before the main menu).
        result.add(
            id="startup-asset-missing",
            category="assets",
            severity="high",
            classification="MANUAL",
            confidence="DETERMINISTIC",
            explanation=f"'{field}' references '{candidate}', which exists in neither this mod nor the supplied vanilla core. The game loads it at start-up and stops there with a Fatal dialog.",
            file=file,
            evidence=[f"field:{field}", f"path:{candidate}"],
        )
        return
    result.add(
        id="asset-reference-missing",
        category="assets",
        severity="medium",
        classification="REVIEW",
        confidence="DETERMINISTIC",
        explanation=f"'{field}' references '{candidate}', which exists in neither this mod nor the supplied vanilla core. The asset will fail to load.",
        file=file,
        evidence=[f"field:{field}", f"path:{candidate}"],
    )


def _walk_sounds_json_files(node: object) -> list[tuple[str, str | None]]:
    """Every ('file', 'source'-or-None) pair found anywhere in a sounds.json structure."""
    found: list[tuple[str, str | None]] = []
    if isinstance(node, dict):
        file_value = node.get("file")
        if isinstance(file_value, str) and file_value.strip():
            source_value = node.get("source")
            found.append((file_value.strip(), source_value.strip() if isinstance(source_value, str) and source_value.strip() else None))
        for value in node.values():
            found.extend(_walk_sounds_json_files(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_walk_sounds_json_files(item))
    return found


_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif")


def _scan_asset_reference_missing(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    """A sprite/sound path named in mod data that resolves to no file in the mod or vanilla."""
    for path in spec_files(root, ".ship"):
        data = _load_lenient_json_file(path)
        if not isinstance(data, dict):
            continue
        sprite = data.get("spriteName")
        if isinstance(sprite, str) and sprite.strip():
            _report_asset_reference_missing(result, root, vanilla_core, _relative(root, path), "spriteName", sprite)

    # A skin without a sprite of its own shows its base hull's. Without a core this would name every vanilla picture a skin reuses.
    for path in spec_files(root, ".skin") if vanilla_core is not None else []:
        data = _load_lenient_json_file(path)
        sprite = data.get("spriteName") if isinstance(data, dict) else None
        if isinstance(sprite, str) and sprite.strip():
            _report_asset_reference_missing(result, root, vanilla_core, _relative(root, path), "spriteName", sprite)

    wpn_fields = ("turretSprite", "hardpointSprite", "turretUnderSprite", "hardpointUnderSprite", "turretGunSprite", "hardpointGunSprite")
    for path in spec_files(root, ".wpn"):
        data = _load_lenient_json_file(path)
        if not isinstance(data, dict):
            continue
        for field in wpn_fields:
            value = data.get(field)
            if isinstance(value, str) and value.strip():
                _report_asset_reference_missing(result, root, vanilla_core, _relative(root, path), field, value)

    for path in spec_files(root, ".proj"):
        data = _load_lenient_json_file(path)
        if not isinstance(data, dict):
            continue
        for field in ("sprite", "bulletSprite"):
            value = data.get(field)
            if isinstance(value, str) and value.strip():
                _report_asset_reference_missing(result, root, vanilla_core, _relative(root, path), field, value)

    sounds_path = root / "data" / "config" / "sounds.json"
    if sounds_path.is_file():
        data = _load_lenient_json_file(sounds_path)
        if isinstance(data, dict):
            relative = _relative(root, sounds_path)
            # Music is streamed when played: no start-up crash seen. A file that is music and an effect too is loaded at start-up.
            effects = _walk_sounds_json_files({key: value for key, value in data.items() if key != "music"})
            loaded = set(effects)
            for file_value, source_value in [*effects, *(use for use in _walk_sounds_json_files(data.get("music")) if use not in loaded)]:
                if source_value and not source_value.lower().endswith((".bin", ".zip", ".jar")):
                    candidate = f"{source_value.rstrip('/')}/{file_value.lstrip('/')}"
                elif source_value:
                    continue  # Packed inside a binary/archive container; not independently verifiable.
                else:
                    candidate = file_value
                _report_asset_reference_missing(result, root, vanilla_core, relative, "sounds.json:file", candidate,
                                                startup=(file_value, source_value) in loaded)

    # planets.json textures are loaded at startup too, and a missing one is a Fatal there (104.32, RC10UNC-20261226-G1:
    # Firestorm Federation named cruor.jpg, a texture later versions of the game renamed).
    planets_path = root / "data" / "config" / "planets.json"
    planets = _load_lenient_json_file(planets_path) if planets_path.is_file() else None
    for planet, entry in planets.items() if isinstance(planets, dict) else ():
        for key, value in entry.items() if isinstance(entry, dict) else ():
            if isinstance(value, str) and value.strip().lower().endswith(_IMAGE_SUFFIXES):
                _report_asset_reference_missing(result, root, vanilla_core, _relative(root, planets_path), f"planets.json:{planet}.{key}", value.strip(), startup=True)

    # settings.json "graphics": {category: {key: path}} is loaded at startup; a missing file is a Fatal before the
    # main menu (GRP-9, 2026-09-28: Maelstrom Superweapons Arsenal Older Version registered sw_shields256.png, the
    # current release's name, while shipping the same sprites as swo_shields256.png).
    settings_path = root / "data" / "config" / "settings.json"
    if settings_path.is_file():
        data = _load_lenient_json_file(settings_path)
        graphics = data.get("graphics") if isinstance(data, dict) else None
        if isinstance(graphics, dict):
            relative = _relative(root, settings_path)
            for category, entries in graphics.items():
                if not isinstance(entries, dict):
                    continue
                for key, value in entries.items():
                    if isinstance(value, str) and value.strip().lower().endswith(_IMAGE_SUFFIXES):
                        _report_asset_reference_missing(result, root, vanilla_core, relative, f"settings.json:graphics.{category}.{key}", value.strip(), startup=True)
