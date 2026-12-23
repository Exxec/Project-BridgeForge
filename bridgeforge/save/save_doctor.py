"""`bridgeforge save-doctor`: why a save will not load, in one read-only pass (Salvor groundwork, 2026-10-02).

Salvor's first stage (docs/SAVE_TOOL_PROPOSAL.md) is diagnosis, and BridgeForge already has the pieces as separate
commands that each check one save against one mod. A player's question is different: "why does this save not load
with what I have installed?" This checks one save against a whole mods folder at once and reports, per problem
class, what it found and how recoverable that class usually is:

- MOD_MISSING: a mod enabled in the save is not installed (the commonest "corrupt" save). Reinstalling it is the fix;
  otherwise its content must be removed from a copy (Salvor stage 2).
- CLASS_UNRESOLVED: a class the save serializes is in no installed mod's jars nor the game's, and its package belongs
  to no installed mod: XStream will fail to load it. Same remedy.
- VERSION_CHANGED: an installed mod's version differs from the one the save was made with; usually fine, the usual
  suspect when it is not.
- NON_FINITE: a NaN or Infinity number in the save (a mod bug wrote it; RingBand orbits are the known case).
- MEMORY_CYCLE (opt-in, `--cycles`): a PCMarket nested in a Memory that refers back to that open Memory, the shape behind a
  `PlanetConditionMarket.readResolve` NullPointerException (Station Augments, RC8-31; see save_cycles). It needs only campaign.xml:
  without descriptor.xml the mod-list checks are skipped and said so. `--break-cycle --out COPY` writes a repaired COPY.
- TRUNCATED: campaign.xml does not end with its root element's closing tag (a crash or full disk mid-save). Not
  recoverable from the file; look for an older save.

Never writes anything. Every verdict is evidence for a person (or later Salvor), not a repair.
"""
from __future__ import annotations

import re
from pathlib import Path

from .save_compat import ModClassIndex, SaveCompatError, _package_of, _scan_save_tokens
from .save_reader import SaveTruncatedError, campaign_xml_path, open_campaign, open_campaign_text, parse_descriptor
from bridgeforge.scan.scanner import _load_lenient_json_file

SCHEMA_VERSION = 1
RECOVERY = {
    "TRUNCATED": "low: the file is incomplete; use an older save or a backup",
    "MOD_MISSING": "high: reinstall the mod, or remove its content from a copy (Salvor stage 2)",
    "CLASS_UNRESOLVED": "high: reinstall the mod that provides it, or remove those entries from a copy",
    "NON_FINITE": "high for the file (reset the value on a copy); fix the mod bug that wrote it too",
    "MEMORY_CYCLE": "medium: replace the inner memory reference with an empty memory on a copy (save-doctor --break-cycle --out COPY); then fix the mod that stores the entity (RC8-31)",
    "VERSION_CHANGED": "informational: check this mod first if the save fails",
    "FACTION_UNDEFINED": "high: the game stops loading in Faction.readResolve (no faction spec for the id); enable the mod "
                         "that defines the faction. Removing a faction from a save is not supported",
    "FACTION_LIST_UNDEFINED": "high: the game stops loading at the first id it cannot resolve (\"Fatal: Ship hull spec [id] "
                              "not found!\"); enable the mod that defines them, or drop the ids from those lists on a copy (Salvor)",
}
_NON_FINITE = re.compile(r">\s*(-?Infinity|NaN)\s*<")
# A serialized com.fs.starfarer.campaign.Faction: its `id` leaf and `secondaryColorSegmentsOverride`, a field only Faction
# declares in RC7's jars (javap and a byte search of every core jar, 2026-11-17). Faction's `spec` is transient and looked up
# by id in readResolve, so an id with no .faction file stops the load with an NPE (Salvor rig run, Test1, 2026-11-17).
FACTION_MARKER = "secondaryColorSegmentsOverride"
_LEAF = re.compile(r"^\s*<([\w.$-]+)(?:\s[^>]*)?>([^<]*)</\1>\s*$")
_OPEN = re.compile(r"^\s*<([\w.$-]+)(?:\s[^>]*)?(?<!/)>\s*$")
_CLOSE = re.compile(r"^\s*</([\w.$-]+)>\s*$")


# A Faction's content lists (LinkedHashSet<String> fields of RC7's com.fs.starfarer.campaign.Faction, javap 2026-11-18) and
# the kind of id each holds. readResolve rebuilds them from the faction spec only when StarfarerSettings."for.new"() holds;
# otherwise the saved ids are kept, and one the loaded mods do not define stops the load: "Fatal: Ship hull spec
# [sa_manticore_remnant] not found!" with Scrapyard Armories removed (Salvor R4 run 7890f07c, Test1, 2026-11-18; 93.56).
FACTION_LISTS = {"shipsWhenImporting": "hull", "knownShips": "hull", "priorityShips": "hull",
                 "knownWeapons": "weapon", "priorityWeapons": "weapon",
                 "knownFighters": "wing", "priorityFighters": "wing",
                 "knownHullMods": "hullmod", "priorityHullMods": "hullmod"}


class _FactionIds:
    """The ids of the Faction objects written in full in campaign.xml, fed one line at a time (one tag per line, as the
    game writes it). Each open element keeps its own `id` leaf; a marker leaf beside it makes that id a faction's. The
    `<st>` values of a faction's content lists (FACTION_LISTS) are kept per faction and list."""

    def __init__(self) -> None:
        self.ids: set[str] = set()
        self.lists: dict[str, dict[str, list[str]]] = {}
        self._open: list[dict] = []

    def feed(self, line: str) -> None:
        leaf = _LEAF.match(line)
        if leaf:
            if not self._open:
                return
            tag, value, top = leaf.group(1), leaf.group(2).strip(), self._open[-1]
            if tag == "id":
                top["id"] = value
            elif tag == FACTION_MARKER and top["id"]:
                top["faction"] = True
                self.ids.add(top["id"])
            elif tag == "st" and top["name"] in FACTION_LISTS and len(self._open) > 1:
                self._open[-2]["lists"].setdefault(top["name"], []).append(value)
            return
        if _CLOSE.match(line):
            if self._open:
                frame = self._open.pop()
                if frame["faction"] and frame["lists"]:
                    kept = self.lists.setdefault(frame["id"], {})
                    for name, values in frame["lists"].items():
                        kept.setdefault(name, []).extend(values)
            return
        opened = _OPEN.match(line)
        if opened:
            self._open.append({"name": opened.group(1), "id": None, "faction": False, "lists": {}})


def _defined_content(vanilla_core: Path, enabled_folders: list[Path]) -> dict[str, set[str]]:
    from bridgeforge.substitutes import data_ids

    defined = data_ids(Path(vanilla_core) / "data")
    for folder in enabled_folders:
        for kind, ids in data_ids(Path(folder) / "data").items():
            defined[kind] |= ids
    return defined


def _faction_file_ids(directory: Path) -> set[str]:
    """Ids of every .faction file under `directory`, subfolders included: factions.csv may list a path one folder down
    (Roider Union 2.3.1: data/world/factions/roider_mining/roider_dust.faction)."""
    ids: set[str] = set()
    if not directory.is_dir():
        return ids
    for path in sorted(directory.rglob("*.faction")):
        try:
            data = _load_lenient_json_file(path)
        except (ValueError, OSError):
            continue
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            ids.add(data["id"])
    return ids


def _defined_factions(vanilla_core: Path, enabled_folders: list[Path]) -> set[str]:
    defined = _faction_file_ids(Path(vanilla_core) / "data" / "world" / "factions")
    for folder in enabled_folders:
        defined |= _faction_file_ids(folder / "data" / "world" / "factions")
    return defined
_JAVA_KEYWORDS = frozenset(
    "abstract assert boolean break byte case catch char class const continue default do double else enum extends final "
    "finally float for goto if implements import instanceof int interface long native new null package private "
    "protected public return short static strictfp super switch synchronized this throw throws transient try void "
    "volatile while".split())


def installed_mods(mods_dir: Path) -> dict[str, dict]:
    """Public provider contract used by Salvor: installed mods keyed by mod id. `version` is the dotted text a save's
    descriptor records, also for mod_info's {"major", "minor", "patch"} form (whose Python repr read as a changed version)."""
    from bridgeforge.corpus.corpus_releases import version_text

    found: dict[str, dict] = {}
    for info_path in sorted(Path(mods_dir).glob("*/mod_info.json")):
        info = _load_lenient_json_file(info_path) or {}
        if isinstance(info, dict) and info.get("id"):
            found[str(info["id"])] = {"folder": info_path.parent, "version": version_text(info.get("version") or ""),
                                      "name": str(info.get("name") or "")}
    return found


_installed = installed_mods


def _truncated(campaign_xml: Path) -> bool:
    try:
        with open_campaign(campaign_xml) as handle:
            first = last = handle.read(4096)
            while chunk := handle.read(1 << 20):  # a compressed save cannot be read from its end
                last = (last + chunk)[-4096:]
    except SaveTruncatedError:
        return True
    head, tail = first.decode("utf-8", errors="replace"), last.decode("utf-8", errors="replace").rstrip()
    root = re.search(r"<([A-Za-z_][\w.\-]*)[\s>]", re.sub(r"<\?xml[^>]*\?>", "", head, count=1))
    return not root or not tail.endswith(f"</{root.group(1)}>")


def diagnose(save: Path, mods_dir: Path, vanilla_core: Path | None = None, cycles: bool = False) -> dict:
    campaign_xml = campaign_xml_path(save)
    skipped = []
    if (Path(save) / "descriptor.xml").is_file():
        descriptor = parse_descriptor(save)
    else:
        descriptor = {"save_dir": str(save)}  # campaign.xml alone (a save sent without its descriptor): no mod-list checks
        skipped.append("descriptor.xml is missing: the enabled-mod list, MOD_MISSING and VERSION_CHANGED checks were skipped")
    installed = installed_mods(mods_dir)
    problems: list[dict] = []

    enabled = descriptor.get("enabled_mods") or []
    for mod in enabled:
        mod_id = str(mod.get("id") or "")
        if mod_id not in installed:
            problems.append({"class": "MOD_MISSING", "mod": mod_id, "name": mod.get("name"), "version": mod.get("version")})
        elif installed[mod_id]["version"] != str(mod.get("version") or ""):
            problems.append({"class": "VERSION_CHANGED", "mod": mod_id, "save_version": mod.get("version"),
                             "installed_version": installed[mod_id]["version"]})

    truncated = _truncated(campaign_xml)
    if truncated:
        problems.append({"class": "TRUNCATED", "file": str(campaign_xml)})

    indexes = []
    for mod in enabled:
        entry = installed.get(str(mod.get("id") or ""))
        if entry:
            try:
                indexes.append(ModClassIndex(entry["folder"]))
            except SaveCompatError:
                pass
    vanilla = None
    if vanilla_core is not None:
        try:
            vanilla = ModClassIndex(Path(vanilla_core))
        except SaveCompatError:
            vanilla = None
    unresolved: dict[str, dict] = {}
    non_finite = 0
    if not truncated:
        for token, _is_class_attr, sample_path in _scan_save_tokens(campaign_xml):
            if "." not in token and "_-" not in token and "$" not in token:
                continue  # bare names are XStream aliases or fields; only dotted class names are judged
            if re.fullmatch(r"[A-Z]+", token.split(".", 1)[0]):
                # `WSR.V`: a dotted XStream alias the game registers (no WSR class exists), not a package. Only an
                # all-capitals first part: a mod's package may start with a capital (Jaydee8652.JaydeePiracy, 2026-11-17).
                continue
            if token.split(".", 1)[0] in _JAVA_KEYWORDS:
                continue  # `if.new`, `super.Object`: the game's obfuscator names classes and fields with keywords
            if any(index.resolve(token) for index in indexes) or (vanilla is not None and vanilla.resolve(token)):
                continue
            package = _package_of(token.replace("_-", "$"))
            if any(index.owns_package(package) for index in indexes) or (vanilla is not None and vanilla.owns_package(package)):
                continue  # a package someone installed owns: not this check's question (save-compat's)
            if package.startswith(("java.", "javax.", "com.fs.", "org.lwjgl.", "org.json.")) or not package:
                continue
            item = unresolved.setdefault(package, {"occurrences": 0, "examples": set(), "classes": set(), "sample_path": sample_path})
            item["occurrences"] += 1
            item["classes"].add(token)
            if len(item["examples"]) < 3:
                item["examples"].add(token)
        factions = _FactionIds()
        with open_campaign_text(campaign_xml) as handle:
            for line in handle:
                if _NON_FINITE.search(line):
                    non_finite += 1
                factions.feed(line)
        if vanilla_core is None:
            skipped.append("no vanilla core given: the FACTION_UNDEFINED and FACTION_LIST_UNDEFINED checks were skipped")
        else:
            folders = [installed[str(mod.get("id") or "")]["folder"] for mod in enabled if str(mod.get("id") or "") in installed]
            for faction in sorted(factions.ids - _defined_factions(Path(vanilla_core), folders)):
                problems.append({"class": "FACTION_UNDEFINED", "faction": faction})
            defined = _defined_content(Path(vanilla_core), folders) if factions.lists else {}
            for faction, lists in sorted(factions.lists.items()):
                for name, values in sorted(lists.items()):
                    kind = FACTION_LISTS[name]
                    missing = sorted(set(values) - defined[kind])
                    if missing:
                        problems.append({"class": "FACTION_LIST_UNDEFINED", "faction": faction, "list": name, "kind": kind, "ids": missing})
    for package, item in sorted(unresolved.items(), key=lambda kv: -kv[1]["occurrences"]):
        problems.append({"class": "CLASS_UNRESOLVED", "package": package, "occurrences": item["occurrences"],
                         "examples": sorted(item["examples"]), "classes": sorted(item["classes"]), "sample_path": item["sample_path"]})
    if non_finite:
        problems.append({"class": "NON_FINITE", "lines": non_finite})

    if cycles and not truncated:
        from .save_cycles import scan_cycles

        found, rate = scan_cycles(save)
        for cycle in found:
            # The base rate keeps a diagnosis honest: the same shape (a condition market sharing its memory) is normal in most colonies.
            problems.append({"class": "MEMORY_CYCLE", **cycle, "base_rate": f"{len(found)} cycle(s) among {rate['pcmarkets']} condition market(s); "
                             f"{rate['pcmarkets_sharing_a_memory']} of them share a memory with another element, which is normal on its own"})
    blocking = [p for p in problems if p["class"] in ("TRUNCATED", "MOD_MISSING", "CLASS_UNRESOLVED", "NON_FINITE", "MEMORY_CYCLE",
                                                       "FACTION_UNDEFINED", "FACTION_LIST_UNDEFINED")]
    verdict = "TRUNCATED" if truncated else ("WILL_LIKELY_FAIL" if blocking else "NO_KNOWN_PROBLEM")
    return {"schema_version": SCHEMA_VERSION, "mode": "READ_ONLY_SAVE_DOCTOR", "save": str(descriptor.get("save_dir")),
            "character": descriptor.get("character_name"), "game_version": descriptor.get("game_version"),
            "save_date": descriptor.get("save_date"), "mods_dir": str(mods_dir), "enabled_mods": len(enabled),
            "verdict": verdict, "problems": problems, "recovery": {p["class"]: RECOVERY[p["class"]] for p in problems},
            "skipped": skipped, "note": "Read-only. A verdict is evidence, not a repair; Salvor's fixes would only ever write a copy."}
