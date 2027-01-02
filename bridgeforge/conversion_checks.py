"""Checks for total conversions that replace RC8's hull list (found on Ironclads, GRP10B-GRP10F, 2026-10-05).

RC8 loads every vanilla faction next to the mod's. A faction file names variants in `shipRoles` and `variantOverrides`
(`"gremlin_Strike":10`), and the loader prices each one at startup: a variant whose hull the mod's replaced
`ship_data.csv` removed is a Fatal "Ship hull variant [gremlin_Strike] not found!" (Hegemony, Luddic Church, Remnants,
Derelict) or a NullPointerException on `getHullSpec()` (Lions Guard, Luddic Path, Persean League, Sindrian Diktat).
A mod file cannot remove entries from a vanilla faction, because faction files merge; the mod must *replace* the file
(`mod_info.json` `replace`) with a copy that lacks those lines. The fixer writes those copies from the vanilla core.
"""
from __future__ import annotations

import re
from pathlib import Path

from .cut_list import first_items
from .game_csv import id_rows
from bridgeforge.scan.scan_json import _listed
from bridgeforge.scan.scan_json_load import blank_comments
from bridgeforge.scan.scanner import ScanResult, _load_lenient_json_file, _parse_json, _relative, _resolve_hull_id, _skin_index

REPLACED_HULLS = "data/hulls/ship_data.csv"
FACTION_DIR = Path("data") / "world" / "factions"
# What a hiding stub may hold and still be carried into the replaced copy (Ironclads' hegemony.faction).
_STUB_KEYS = {"showInIntelTab"}


def replace_list(root: Path) -> set[str]:
    info = _load_lenient_json_file(Path(root) / "mod_info.json")
    entries = _listed(info, "replace") if isinstance(info, dict) else []
    return {str(item).replace("\\", "/").lower() for item in entries if isinstance(item, str)}


def _table_ids(path: Path) -> set[str] | None:
    """The ids of a replaced table; None when it cannot be judged (absent, unreadable, no `id` column). Read as a table without rows, such a
    file had every id of 11 factions called missing, and the fixer planned faction copies without a weapon (106.3)."""
    rows = id_rows(path)
    return None if rows is None else {ident for row in rows if (ident := (row.get("id") or "").strip()) and not ident.startswith("#")}


def _hull_ids(root: Path, vanilla_core: Path | None) -> set[str] | None:
    """The hulls the mod's replaced ship_data.csv leaves: its rows, and every skin, the game's or the mod's, that ends at one of them. A skin has
    no row of its own: a table that kept all of RC10's rows was said to lack `wolf_hegemony` and `enforcer_xiv` (106.3). None as in `_table_ids`."""
    rows = _table_ids(root / REPLACED_HULLS)
    if rows is None:
        return None
    skins = _skin_index(root, vanilla_core)
    return rows | {skin for skin in skins if _resolve_hull_id(skin, skins) in rows}


def _variant_hulls(*roots: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for base in roots:
        for path in sorted((Path(base) / "data" / "variants").rglob("*.variant")):
            data = _load_lenient_json_file(path)
            if isinstance(data, dict) and isinstance(data.get("variantId"), str) and isinstance(data.get("hullId"), str):
                found[data["variantId"]] = data["hullId"]
    return found


def _referenced_ids(node) -> set[str]:
    out: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            out.add(key)
            out |= _referenced_ids(value)
    elif isinstance(node, list):
        for value in node:
            out |= _referenced_ids(value)
    elif isinstance(node, str):
        out.add(node)
    return out


def _faction_source(root: Path, vanilla_file: Path, replaced: set[str]) -> Path:
    relative = (FACTION_DIR / vanilla_file.name).as_posix()
    mine = Path(root) / FACTION_DIR / vanilla_file.name
    return mine if relative.lower() in replaced and mine.is_file() else vanilla_file


def factions_naming_removed_hulls(root: Path, vanilla_core: Path | None) -> dict[str, list[str]]:
    """{faction file name: variant ids it names whose hull the mod's replaced ship_data.csv removed}. Empty unless the
    mod replaces data/hulls/ship_data.csv."""
    root = Path(root)
    replaced = replace_list(root)
    if vanilla_core is None or REPLACED_HULLS not in replaced:
        return {}
    core_data = Path(vanilla_core) / "data"
    hulls = _hull_ids(root, Path(vanilla_core))
    if hulls is None:
        return {}  # `unjudged_tables` names it
    variant_hull = _variant_hulls(Path(vanilla_core), root)
    result: dict[str, list[str]] = {}
    for vanilla_file in sorted((core_data / "world" / "factions").glob("*.faction")):
        source = _faction_source(root, vanilla_file, replaced)
        data = _load_lenient_json_file(source)
        if not isinstance(data, dict):
            continue
        bad = sorted(v for v in _referenced_ids(data) if v in variant_hull and variant_hull[v] not in hulls)
        if bad:
            result[vanilla_file.name] = bad
    return result


def scan_factions_naming_removed_hulls(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    hits = factions_naming_removed_hulls(root, vanilla_core)
    if not hits:
        return
    result.add(
        id="conversion-faction-names-removed-hull",
        category="content",
        severity="high",
        classification="REVIEW",
        confidence="DETERMINISTIC",
        explanation="This mod replaces data/hulls/ship_data.csv, but "
                    + ", ".join(sorted(hits)) + " name variants whose hulls it removed. RC8 prices every variant a faction names "
                    "at startup and stops (Fatal 'Ship hull variant ... not found' or a NullPointerException). Faction files merge, "
                    "so the mod must replace each file with a copy lacking those lines; `fix` writes them from --vanilla-core.",
        file="mod_info.json",
        evidence=[f"{name}:{','.join(variants[:6])}" for name, variants in sorted(hits.items())],
    )


# The three item tables a total conversion may replace, and the faction-file arrays that name their ids
# (RC8's CoreLifecyclePluginImpl.verifyFactionData prices every id in knownShips/knownFighters/knownWeapons at game load:
# "Weapon spec [lightneedler] not found!", "Ship hull spec [crig] not found!", Ironclads GRP10U/GRP10V 2026-10-05).
REPLACED_TABLES = {"hulls": "data/hulls/ship_data.csv", "fighters": "data/hulls/wing_data.csv", "weapons": "data/weapons/weapon_data.csv"}
_ARRAY_OPEN = re.compile(r'^\s*"(hulls|fighters|weapons)"\s*:\s*\[\s*$')
_ARRAY_ITEM = re.compile(r'^\s*"([^"]+)"\s*,?\s*(?:#.*)?$')


def replaced_table_ids(root: Path, vanilla_core: Path | None = None) -> dict[str, set[str]]:
    """{'hulls'|'fighters'|'weapons': ids the game finds} for each table the mod replaces: its rows, and for hulls the skins of a kept hull.
    A table that cannot be judged is left out; `unjudged_tables` names it."""
    root, replaced = Path(root), replace_list(root)
    found = {kind: _hull_ids(root, vanilla_core) if kind == "hulls" else _table_ids(root / path)
             for kind, path in REPLACED_TABLES.items() if path in replaced}
    return {kind: ids for kind, ids in found.items() if ids is not None}


def unjudged_tables(root: Path) -> list[str]:
    """The replaced tables whose ids nobody can tell. The faction checks say nothing about those, and the fixers refuse to write."""
    root, replaced = Path(root), replace_list(root)
    return [path for path in REPLACED_TABLES.values() if path in replaced and _table_ids(root / path) is None]


def _array_closes(line: str) -> bool:
    """Whether this line ends an array: a `]` outside quotes and comments, also behind the last item (`"wolf"],`)."""
    return "]" in re.sub(r'"[^"]*"|#.*', "", line)


def _array_ids(text: str) -> list[tuple[str, str]]:
    """(kind, id) for each one-per-line entry of a hulls/fighters/weapons array in a faction file."""
    found, kind = [], None
    for line in text.splitlines():
        opened = _ARRAY_OPEN.match(line)
        if opened:
            kind = opened.group(1)
        elif kind and _array_closes(line):
            kind = None
        elif kind and (item := _ARRAY_ITEM.match(line)):
            found.append((kind, item.group(1)))
    return found


def _listed_ids(node: object) -> list[tuple[str, str]]:
    """(kind, id) for each entry of a hulls/fighters/weapons array anywhere in a parsed faction file, however its lines are broken."""
    found: list[tuple[str, str]] = []
    for key, value in node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ():
        if key in REPLACED_TABLES and isinstance(value, list):
            found += [(key, item) for item in value if isinstance(item, str)]
        else:
            found += _listed_ids(value)
    return found


def _faction_ids(text: str) -> list[tuple[str, str]]:
    """`_listed_ids` of a faction file's text; of one that does not parse, the ids that stand on a line of their own."""
    try:
        data, _tolerances = _parse_json(text)
    except ValueError:
        return _array_ids(text)
    return _listed_ids(data)


def factions_naming_missing_content(root: Path, vanilla_core: Path | None) -> dict[str, dict[str, list[str]]]:
    """{faction file name: {kind: ids}} for the vanilla factions (the mod's replaced copy where it has one) whose hull,
    fighter or weapon lists name ids the mod's replaced tables lack. Empty unless the mod replaces a table."""
    root = Path(root)
    tables = replaced_table_ids(root, vanilla_core)
    if vanilla_core is None or not tables:
        return {}
    replaced = replace_list(root)
    result: dict[str, dict[str, list[str]]] = {}
    for vanilla_file in sorted((Path(vanilla_core) / "data" / "world" / "factions").glob("*.faction")):
        source = _faction_source(root, vanilla_file, replaced)
        try:
            text = source.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        missing: dict[str, list[str]] = {}
        for kind, item in _faction_ids(text):
            if kind in tables and item not in tables[kind] and item not in missing.setdefault(kind, []):
                missing[kind].append(item)
        missing = {kind: ids for kind, ids in missing.items() if ids}
        if missing:
            result[vanilla_file.name] = missing
    return result


def scan_factions_naming_missing_content(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    hits = factions_naming_missing_content(root, vanilla_core)
    if not hits:
        return
    result.add(
        id="conversion-faction-names-missing-content",
        category="content",
        severity="high",
        classification="REVIEW",
        confidence="DETERMINISTIC",
        explanation="This mod replaces " + ", ".join(sorted(REPLACED_TABLES[k] for k in replaced_table_ids(root))) + ", but "
                    + ", ".join(sorted(hits)) + " still list hulls, fighters or weapons it removed. RC8 checks every id a faction "
                    "knows when a game loads and stops (Fatal 'Weapon spec [x] not found!' or 'Ship hull spec [x] not found!'). "
                    "Faction files merge, so the mod must replace each file with a copy lacking those ids; `fix` writes them "
                    "from --vanilla-core.",
        file="mod_info.json",
        evidence=[f"{name}:{kind}:{len(ids)}:{','.join(ids[:3])}" for name, kinds in sorted(hits.items()) for kind, ids in sorted(kinds.items())],
    )


def faction_copy_without_content(source: bytes, tables: dict[str, set[str]], header: list[str], hidden_stub_value: bool | None) -> tuple[bytes, int]:
    """The faction file with every one-per-line hull/fighter/weapon id the replaced tables lack removed, a comment header and
    a showInIntelTab stub value added as faction_copy_without does. Returns (bytes, ids dropped). ValueError when a lacking id is left, because it
    shares its line with others: such a copy would be listed as repaired and still stop the game."""
    text = source.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    kept, kind, dropped = [], None, 0
    for line in text.split(newline):
        opened = _ARRAY_OPEN.match(line)
        if opened:
            kind = opened.group(1)
        elif kind and _array_closes(line):
            kind = None  # an item before the `]` stays, and is refused below when the mod lacks it
        elif kind in tables and (item := _ARRAY_ITEM.match(line)) and item.group(1) not in tables[kind]:
            dropped += 1
            continue
        kept.append(line)
    insert_at = next(i for i, line in enumerate(kept) if line.strip().startswith("{")) + 1
    added = ["# " + line for line in header]
    existing = [i for i, line in enumerate(kept) if re.match(r'^\s*"showInIntelTab"\s*:', line)]
    if hidden_stub_value is not None:
        value = "true" if hidden_stub_value else "false"
        if existing:
            indent = kept[existing[0]][:len(kept[existing[0]]) - len(kept[existing[0]].lstrip())]
            kept[existing[0]] = indent + '"showInIntelTab":' + value + ","
        else:
            added.append('\t"showInIntelTab":' + value + ",")
    kept[insert_at:insert_at] = added
    copy = newline.join(kept)
    left = sorted({item for kind, item in _faction_ids(copy) if kind in tables and item not in tables[kind]})
    if left:
        raise ValueError(f"not on a line of its own: {', '.join(left[:6])}")
    return copy.encode("utf-8"), dropped



# ---- vanilla world generation in a total conversion ---------------------------------------------------------------------
# RC8's CoreLifecyclePluginImpl builds vanilla worlds on every new game and game load: onNewGame() the Tri-Tachyon black site,
# Limbo and the gate hauler; onGameLoad() Limbo, the gate hauler and Nameless Rock (with a derelict Onslaught); and the
# faction check names core-world markets. With the hull list replaced those fleet members have no hull:
# NullPointerException 'HullVariantSpec.clone() because this.variant is null' (Ironclads GRP10P and GRP10T-20261005; javap of
# RC8's CoreLifecyclePluginImpl.onGameLoad). Vacuum solved the same trap with a coreLifecyclePlugin subclass.
LIFECYCLE_PLUGIN_TEMPLATE = '''package data.scripts.plugins;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Set;

import com.fs.starfarer.api.EveryFrameScript;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.campaign.SectorAPI;
import com.fs.starfarer.api.impl.campaign.CoreLifecyclePluginImpl;
import com.fs.starfarer.api.impl.campaign.CoreRuleTokenReplacementGeneratorImpl;

/**
 * Written by BridgeForge (conversion-vanilla-lifecycle-plugin). RC8's CoreLifecyclePluginImpl builds vanilla world content
 * at every new game and game load (black site, Limbo, gate hauler, Nameless Rock) with vanilla fleets; this mod replaces the
 * hull list, so those fleet members have no hull and New Game stops with a NullPointerException. This subclass skips that
 * content and keeps vanilla's other load steps (javap of RC8's onGameLoad): economy restore, rule token generator, junk,
 * scripts, faction check and skill conversion. It also removes the core-world route managers. Loose script (Janino): no
 * generics, no lambdas.
 */
public class %(class_name)s extends CoreLifecyclePluginImpl {

    private static final Set CORE_WORLD_SCRIPTS = new HashSet(Arrays.asList(new String[] {
            "MiscFleetRouteManager",
            "PilgrimageFleetRouteManager",
            "PersonalFleetOxanaHyder",
            "PersonalFleetHoracioCaden",
            "SDFHegemony",
            "SDFTriTachyon",
            "SDFLuddicChurch",
            "SDFLeague",
            "StrandedGiveTJScript"}));

    public void onGameLoad(boolean newGame) {
        econPostSaveRestore();
        Global.getSector().getRules().addTokenReplacementGenerator(new CoreRuleTokenReplacementGeneratorImpl());
        if (!newGame) {
            addJunk();
            regenAsteroids();
        }
        addScriptsIfNeeded();
        verifyFactionData();
        convertTo0951aSkillSystemIfNeeded();
    }

    public void onNewGame() {
    }

    public void onNewGameAfterTimePass() {
    }

    public void markStoryCriticalMarketsEtc() {
    }

    public void tagLuddicShrines() {
    }

    protected void addScriptsIfNeeded() {
        super.addScriptsIfNeeded();
        SectorAPI sector = Global.getSector();
        List scripts = new ArrayList(sector.getScripts());
        Iterator it = scripts.iterator();
        while (it.hasNext()) {
            EveryFrameScript script = (EveryFrameScript) it.next();
            if (CORE_WORLD_SCRIPTS.contains(script.getClass().getSimpleName())) {
                sector.removeScript(script);
            }
        }
    }
}
'''


def lifecycle_plugin_class_name(root: Path) -> str:
    info = _load_lenient_json_file(Path(root) / "mod_info.json")
    mod_id: str = info["id"] if isinstance(info, dict) and isinstance(info.get("id"), str) else Path(root).name
    words = [w for w in re.split(r"[^A-Za-z0-9]+", mod_id) if w]
    return "".join(w[:1].upper() + w[1:] for w in words) + "CoreLifecyclePlugin"


def lifecycle_plugin_missing(root: Path) -> bool:
    """The mod replaces data/hulls/ship_data.csv but its settings.json names no plugins.coreLifecyclePlugin."""
    root = Path(root)
    if REPLACED_HULLS not in replace_list(root):
        return False
    settings = _load_lenient_json_file(root / "data" / "config" / "settings.json")
    plugins = settings.get("plugins") if isinstance(settings, dict) else None
    return not (isinstance(plugins, dict) and isinstance(plugins.get("coreLifecyclePlugin"), str) and plugins["coreLifecyclePlugin"].strip())


def scan_lifecycle_plugin_missing(root: Path, result: ScanResult) -> None:
    if not lifecycle_plugin_missing(root):
        return
    result.add(
        id="conversion-vanilla-lifecycle-plugin",
        category="campaign",
        severity="high",
        classification="REVIEW",
        confidence="HIGH",
        explanation="This mod replaces data/hulls/ship_data.csv but sets no plugins.coreLifecyclePlugin in data/config/settings.json. RC8's "
                    "CoreLifecyclePluginImpl then builds vanilla worlds (Tri-Tachyon black site, Limbo, gate hauler, Nameless Rock) with "
                    "vanilla fleets whose hulls the mod removed, and New Game stops with a NullPointerException ('HullVariantSpec.clone() "
                    "because this.variant is null', Ironclads GRP10P/GRP10T-20261005; Vacuum solved it with a coreLifecyclePlugin "
                    "subclass). `fix` writes a Janino-safe subclass that skips that content and registers it. The sector then lacks those "
                    "vanilla locations: a content decision, so review it.",
        file="data/config/settings.json",
        evidence=["replaces:data/hulls/ship_data.csv", "plugins.coreLifecyclePlugin:absent"],
    )


def add_core_lifecycle_plugin_setting(text: str, class_path: str) -> str:
    """Add `"coreLifecyclePlugin":"<class_path>"` to settings.json's `plugins` block (created if absent), keeping the text."""
    entry = '"coreLifecyclePlugin":"%s",' % class_path
    block = re.search(r'"plugins"\s*:\s*\{', text)
    if block:
        return text[:block.end()] + "\n\t\t" + entry + text[block.end():]
    brace = text.rindex("}")
    body = text[:brace].rstrip()
    separator = "" if body.endswith(("{", ",")) else ","
    return body + separator + '\n\t"plugins":{\n\t\t' + entry + "\n\t},\n" + text[brace:]


def factions_csv_relists_neutral(root: Path, vanilla_core: Path | None) -> bool:
    """The mod's factions.csv lists vanilla's neutral.faction again. Ironclads GRP10D-20261005 (neutral, player, pirates and
    independent relisted) loaded hegemony first and died with a NullPointerException in the Faction class (its hard-coded
    `neutral` had no spec yet); GRP10E, with the four rows removed, loaded neutral and player first. It is not a rule: Vacuum
    relists neutral last and passed its live tests (2026-09-08, isolated runtime), so this is a REVIEW pointer, not a fault."""
    if vanilla_core is None:
        return False
    listing = Path(root) / FACTION_DIR / "factions.csv"
    vanilla_listing = Path(vanilla_core) / "data" / "world" / "factions" / "factions.csv"
    if not listing.is_file() or not vanilla_listing.is_file():
        return False
    wanted = (FACTION_DIR / "neutral.faction").as_posix().lower()

    def rows(path: Path) -> list[str]:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        return [line.split(",")[0].strip().strip('"').replace("\\", "/").lower() for line in text.splitlines()[1:] if line.strip()]

    return wanted in rows(listing) and wanted in rows(vanilla_listing)


def scan_factions_csv_relists_neutral(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    if factions_csv_relists_neutral(root, vanilla_core):
        result.add(
            id="factions-csv-relists-neutral",
            category="content",
            severity="medium",
            classification="REVIEW",
            confidence="MEDIUM",
            explanation="factions.csv lists neutral.faction again, which vanilla's list already starts with. In Ironclads this moved neutral "
                        "behind other factions and RC8 stopped at startup (NullPointerException in the Faction class, GRP10D-20261005), and "
                        "removing the row fixed it. Vacuum lists it last and ran fine, so it is a pointer: if the log shows 'Faction' "
                        "initialisation failing before neutral loads, `fix` removes the row (a mod file at that path still replaces vanilla's).",
            file=_relative(Path(root), listing_path(root)),
            evidence=["row:data/world/factions/neutral.faction"],
        )


def listing_path(root: Path) -> Path:
    return Path(root) / FACTION_DIR / "factions.csv"


def remove_neutral_row(raw: bytes) -> bytes:
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    lines = raw.split(newline)
    kept = [line for line in lines if line.strip().strip(b'"').replace(b"\\", b"/").lower().split(b",")[0] != b"data/world/factions/neutral.faction"]
    return newline.join(kept)


def faction_copy_without(source: bytes, variants: list[str], header: list[str], hidden_stub_value: bool | None) -> bytes:
    """Vanilla's file with the lines naming `variants` removed (each must sit alone on its line, as vanilla writes
    them) and a comment header. `hidden_stub_value` carries a showInIntelTab stub's value; None adds nothing."""
    newline = b"\r\n" if b"\r\n" in source else b"\n"
    lines = source.split(newline)
    entry = re.compile(rb'^\s*"([^"]+)"\s*:\s*[-\d.]+\s*,?\s*(?:#.*)?$')
    drop = [i for i, line in enumerate(lines) if (m := entry.match(line)) and m.group(1).decode() in variants]
    if {m.group(1).decode() for i in drop if (m := entry.match(lines[i]))} != set(variants):
        raise ValueError("a variant is not on a line of its own")
    kept = [line for i, line in enumerate(lines) if i not in set(drop)]
    insert_at = next(i for i, line in enumerate(kept) if line.strip().startswith(b"{")) + 1
    added = [("# " + text).encode("utf-8") for text in header]
    flag = b"showInIntelTab"
    existing = [i for i, line in enumerate(kept) if re.match(rb'^\s*"showInIntelTab"\s*:', line)]
    if hidden_stub_value is not None:
        value = b"true" if hidden_stub_value else b"false"
        if existing:
            indent = kept[existing[0]][:len(kept[existing[0]]) - len(kept[existing[0]].lstrip())]
            kept[existing[0]] = indent + b'"' + flag + b'":' + value + b","
        else:
            added.append(b'\t"' + flag + b'":' + value + b",")
    kept[insert_at:insert_at] = added
    return newline.join(kept)


_OWN_COPY_HEADER = re.compile(r"\A\s*\{\s*#\s*BridgeForge: ")


def _is_own_fixer_copy(root: Path, mine: Path) -> bool:
    """True for the copy one of the two faction fixers wrote: listed in mod_info.json `replace` and opening with their
    `# BridgeForge:` header. It is vanilla's text, so the other fixer may build on it. Ironclads' diktat_achilles.faction on
    RC10 (2026-12-21) needed both: the removed-hull fixer's copy was refused by the missing-content fixer as an owner's file."""
    relative = mine.relative_to(Path(root)).as_posix().lower()
    if relative not in replace_list(root):
        return False
    try:
        head = mine.read_bytes()[:512].decode("utf-8-sig", errors="replace")
    except OSError:
        return False
    return bool(_OWN_COPY_HEADER.match(head))


def stub_value(root: Path, name: str) -> tuple[bool, bool | None]:
    """(usable, showInIntelTab value) for the mod's own overlay of a vanilla faction file: absent -> (True, None);
    a stub holding only showInIntelTab -> (True, value); anything else -> (False, None) for the owner."""
    mine = Path(root) / FACTION_DIR / name
    if not mine.is_file():
        return True, None
    if _is_own_fixer_copy(root, mine):
        return True, None
    data = _load_lenient_json_file(mine)
    if isinstance(data, dict) and set(data) <= _STUB_KEYS:
        value = data.get("showInIntelTab")
        return True, value if isinstance(value, bool) else None
    return False, None


def add_replace_entries(text: str, entries: list[str]) -> str:
    """Append `entries` to mod_info.json's replace array, keeping the file's own text. The array is looked for with the comments blanked: an
    apostrophe in one, or a commented-out `replace`, sent the entries to another place (106.3)."""
    seen = blank_comments(text)
    match = re.search(r'"replace"\s*:\s*\[', seen)
    if match is None:
        raise ValueError("no replace array")
    close = _array_end(seen, match.end())
    body = seen[match.end():close]
    existing = {e.lower() for e in re.findall(r'"([^"]+)"', body)}
    new = [e for e in entries if e.lower() not in existing]
    if not new:
        return text
    separator = "" if not body.strip() or body.rstrip().endswith(",") else ","
    last = match.end() + len(body.rstrip())  # the comma follows the last value, not a comment behind it
    return text[:last] + separator + text[last:close].rstrip() + "\n" + "\n".join(f'"{e}",' for e in new) + "\n" + text[close:]


def _array_end(text: str, start: int) -> int:
    """The offset of the `]` that closes the array whose content begins at `start`; the text's last character when nothing closes it."""
    depth, i, quote = 1, start, ""
    while i < len(text) and depth:
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        i += 1
    return i - 1


# ---- vanilla rows in a mod's own data tables -----------------------------------------------------------------------------------
# A mod's ship_data.csv, weapon_data.csv or wing_data.csv merges with RC8's by id: a row whose id RC8 also defines REPLACES RC8's
# row. Yellowjackets Mining Conglomerate (a 0.6.1 modding-template mod) carried 12 vanilla hull rows and 3 weapon rows that
# differed from RC8's only in 0.6-era values, so loading it would have changed Brawler, Atlas, Onslaught and others for every
# player (2026-10-10). A rebalance mod does this on purpose, so the finding asks; it never decides.
VANILLA_ROW_TABLES = ("data/hulls/ship_data.csv", "data/weapons/weapon_data.csv", "data/hulls/wing_data.csv")


def _table_records(text: str):
    """[(id, start, end, cells)] for each data record of a CSV the game keeps: its offsets in the text and its cell values. A row whose
    raw first character is `#` is not one (RC8-47), while `"#Light Mortar",x` is."""
    from bridgeforge.scan.scanner import _csv_record_cells

    records = _csv_record_cells(text)
    if not records:
        return []
    header = [cell[2].strip() for cell in records[0]]
    if "id" not in header:
        return []
    index = header.index("id")
    spans = []
    for number, record in enumerate(records[1:], 1):
        if not record or text.startswith("#", record[0][0]):
            continue
        start = record[0][0]
        following = records[number + 1] if number + 1 < len(records) else None
        end = following[0][0] if following else len(text)
        values = [cell[2] for cell in record]
        row_id = values[index].strip() if len(values) > index else ""
        spans.append((row_id, start, end, dict(zip(header, values))))
    return spans


def vanilla_row_overrides(root: Path, vanilla_core: Path | None) -> dict[str, list[tuple[str, int]]]:
    """{table: [(id, columns that differ from RC8's row)]} for rows of the mod's own tables whose id RC8 also defines. Tables
    the mod lists in mod_info `replace` are the mod's whole table and are skipped; so is any id starting with '#'."""
    root = Path(root)
    if vanilla_core is None:
        return {}
    replaced = replace_list(root)
    found: dict[str, list[tuple[str, int]]] = {}
    for table in VANILLA_ROW_TABLES:
        mine, theirs = root / table, Path(vanilla_core) / table
        if table in replaced or not mine.is_file() or not theirs.is_file():
            continue
        try:
            mine_text = mine.read_text(encoding="utf-8-sig", errors="replace")
            their_text = theirs.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        # A row whose raw text starts with '#' is a comment the loader skips, whatever its id column says (`_table_records`):
        # Musashi's `#Paragon,paragon,...` (17 ship_data + 6 weapon_data rows) and Eridani's 4 weapon rows override nothing
        # (ROADMAP-3 item 92.28, 2026-11-16). Vanilla's quoted `"#Light Mortar (High Delay, Fighter)",lightmortar_fighter` is
        # a row the game keeps (RC8-47, 2026-11-22), so a mod's own row of that id does override it (106.3 A11).
        vanilla = {row_id: cells for row_id, _s, _e, cells in _table_records(their_text) if row_id and not row_id.startswith("#")}
        rows = []
        for row_id, _start, _end, cells in _table_records(mine_text):
            if row_id in vanilla:
                other = vanilla[row_id]
                differing = sum(1 for column, value in cells.items() if column in other and value.strip() != other[column].strip())
                rows.append((row_id, differing))
        if rows:
            found[table] = rows
    return found


def scan_vanilla_row_overrides(root: Path, result: ScanResult, vanilla_core: Path | None) -> None:
    hits = vanilla_row_overrides(root, vanilla_core)
    if not hits:
        return
    total = sum(len(rows) for rows in hits.values())
    result.add(
        id="csv-vanilla-row-override",
        category="content",
        severity="medium",
        classification="REVIEW",
        confidence="HIGH",
        explanation=f"{total} row(s) in this mod's " + ", ".join(sorted(Path(t).name for t in hits)) + " carry ids the game already defines, so "
                    "they replace the game's own hulls, weapons or wings with this mod's values. A rebalance or total-conversion mod does "
                    "that on purpose; a mod built from the modding template, or one that copied a vanilla table to add its own rows "
                    "to, does it by accident and would silently change vanilla ships for every player (Yellowjackets Mining "
                    "Conglomerate: 12 hull and 3 weapon rows of 0.6-era values, none used by the mod). If it is not intended, `fix` "
                    "removes those rows (the game's stand) after you approve; otherwise accept the finding.",
        file=sorted(hits)[0],
        evidence=[line for table, rows in sorted(hits.items()) for line in first_items([f"{table}:{row_id}:{differing}-columns-differ" for row_id, differing in rows], 12)],
    )


def remove_vanilla_rows(text: str, vanilla_ids: set[str]) -> tuple[str, list[str]]:
    """The CSV text without the data records whose id is in `vanilla_ids`, and the ids removed. Only those records change."""
    removed, spans = [], []
    for row_id, start, end, _cells in _table_records(text):
        if row_id in vanilla_ids:
            spans.append((start, end))
            removed.append(row_id)
    for start, end in reversed(spans):
        text = text[:start] + text[end:]
    return text, removed
