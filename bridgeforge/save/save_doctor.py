"""`bridgeforge save-doctor`: why a save will not load, in one read-only pass (Salvor groundwork, 2026-10-02).

Salvor's first stage (docs/SAVE_TOOL_PROPOSAL.md) is diagnosis, and BridgeForge already has the pieces as separate
commands that each check one save against one mod. A player's question is different: "why does this save not load
with what I have installed?" This checks one save against a whole mods folder at once and reports, per problem
class, what it found and how recoverable that class usually is:

- MOD_MISSING: a mod enabled in the save is not installed (the commonest "corrupt" save). Reinstalling it is the fix;
  otherwise its content must be removed from a copy (Salvor stage 2).
- CLASS_UNRESOLVED: a class the save serializes is in no installed mod's jars nor the game's, and its package belongs
  to no installed mod: XStream will fail to load it. Same remedy.
- CLASS_MISSING: a class nobody provides although an enabled mod (or the game) has its package or registers its name: usually a
  class an update dropped. The entries must not simply be removed; the version of the mod that has the class loads the save. While
  a mod of the save is not installed, the class may be that mod's as well (`data.scripts` belongs to many), and `owners` names both.
- CLASS_IN_SCRIPT: the class is a second one in a loose .java script named after another. For review: whether the game finds it when
  the save names it is not known.
- VERSION_CHANGED: an installed mod's version differs from the one the save was made with; usually fine, the usual
  suspect when it is not.
- NON_FINITE: a NaN or Infinity number in the save (a mod bug wrote it; RingBand orbits are the known case).
- NON_FINITE_FIELD: the same in an attribute or as part of a vector (`<orbit ca="NaN">`, `<loc>NaN|NaN</loc>`), with its place. For
  review, not blocking: what the game does with it on loading is not known, and a healthy save can hold `op="Infinity"`.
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

from bridgeforge.scan.scanner import _load_lenient_json_file

from .save_class_index import MISSING, NO_CORE, OPEN, UNSURE, ClassProviders, Judged, _package_of
from .save_compat import FIELDS_NOT_CHECKED, _field_names, _tokens_with_counts, _vanilla_lookup, class_indexes
from .save_ids import LoadedContent
from .save_reader import (
    SaveTruncatedError, _attributes, campaign_xml_path, open_campaign, open_campaign_text, parse_descriptor, resolve_save_dir, root_is_closed,
)

SCHEMA_VERSION = 1
CYCLES_NOT_LOOKED_FOR = "memory cycles (MEMORY_CYCLE) were not looked for: --cycles does"
RECOVERY = {
    "TRUNCATED": "low: the file is incomplete; use an older save or a backup",
    "MOD_MISSING": "high: reinstall the mod, or remove its content from a copy (Salvor stage 2)",
    "CLASS_UNRESOLVED": "high: reinstall the mod that provides it, or remove those entries from a copy",
    "CLASS_MISSING": "medium: install the mods the save lacks first; if none is lacking, install the version of the named mod the save "
                     "was made with: the installed one does not have the class",
    "CLASS_IN_SCRIPT": "informational: whether the game finds a second class of a script is not known; look here if the save fails",
    "NON_FINITE_FIELD": "informational: whether the game accepts it on loading is not known; look here if the save fails",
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


def doubled_mods(mods_dir: Path) -> dict[str, list[str]]:
    """Mod ids more than one folder of `mods_dir` declares, with those folders: `installed_mods` can hold only the last of them."""
    found: dict[str, list[str]] = {}
    for info_path in sorted(Path(mods_dir).glob("*/mod_info.json")):
        info = _load_lenient_json_file(info_path)
        if isinstance(info, dict) and info.get("id"):
            found.setdefault(str(info["id"]), []).append(info_path.parent.name)
    return {mod_id: folders for mod_id, folders in found.items() if len(folders) > 1}


def _truncated(campaign_xml: Path) -> bool:
    try:
        with open_campaign(campaign_xml) as handle:
            first = last = handle.read(4096)
            while chunk := handle.read(1 << 20):  # a compressed save cannot be read from its end
                last = (last + chunk)[-4096:]
    except SaveTruncatedError:
        return True
    return not root_is_closed(first, last)


BLOCKING = ("TRUNCATED", "MOD_MISSING", "CLASS_UNRESOLVED", "CLASS_MISSING", "NON_FINITE", "MEMORY_CYCLE", "FACTION_UNDEFINED",
            "FACTION_LIST_UNDEFINED")
MAX_PLACES = 10
HULLS_ONLY = "seen to stop the load for hulls only (RC8-43); expected for this kind"
# 32 saves of seven mods that play on RC10 hold such an id (2027-01-01).
AUTHORED = "the faction's own file names it, so the game had it from the first start of the campaign: an oversight of the mod, not a loss"


class _NonFinite:
    """NaN and Infinity, fed line by line: `lines` counts the lines with such a leaf, `fields` the attributes and vector parts."""

    _VALUES = frozenset({"NaN", "Infinity", "-Infinity"})
    _NAMES = frozenset({"sN", "n", "dN"})  # a ship's, entity's or variant's display name: text a player types
    _TAG = re.compile(r"<([\w.\-]+)((?:\s+[\w:.\-]+=\"[^\"]*\")*)\s*/?>([^<]*)")

    def __init__(self) -> None:
        self.lines = self.fields = 0
        self.line_places: list[int] = []
        self.places: list[dict] = []

    def feed(self, number: int, line: str) -> None:
        if "NaN" not in line and "Infinity" not in line:
            return
        if _NON_FINITE.search(line):
            self.lines += 1
            if len(self.line_places) < MAX_PLACES:
                self.line_places.append(number)
        for tag, attrs, text in self._TAG.findall(line):
            for name, value in _attributes(attrs).items():
                if name not in self._NAMES and not self._VALUES.isdisjoint(value.split("|")):
                    self._field(number, tag, name, value)
            if "|" in text and not self._VALUES.isdisjoint(part.strip() for part in text.split("|")):
                self._field(number, tag, None, text.strip())

    def _field(self, number: int, tag: str, name: str | None, value: str) -> None:
        self.fields += 1
        if len(self.places) < MAX_PLACES:
            self.places.append({"line": number, "element": tag, "attribute": name, "value": value[:80]})

    def problems(self) -> list[dict]:
        found: list[dict] = []
        if self.lines:
            found.append({"class": "NON_FINITE", "lines": self.lines, "places": self.line_places})
        if self.fields:
            found.append({"class": "NON_FINITE_FIELD", "severity": "REVIEW", "count": self.fields, "places": self.places})
        return found


def _mod_problems(enabled: list[dict], installed: dict[str, dict]) -> list[dict]:
    problems = []
    for mod in enabled:
        mod_id = str(mod.get("id") or "")
        if mod_id not in installed:
            problems.append({"class": "MOD_MISSING", "mod": mod_id, "name": mod.get("name"), "version": mod.get("version")})
        elif installed[mod_id]["version"] != str(mod.get("version") or ""):
            problems.append({"class": "VERSION_CHANGED", "mod": mod_id, "save_version": mod.get("version"),
                             "installed_version": installed[mod_id]["version"]})
    return problems


def _class_verdict(judged: Judged, unreadable: list[str], absent: list[str]) -> tuple[str, list[str], str]:
    """(problem class, whose it may be, why). `absent` are the mods of the save that are not installed."""
    if judged.kind == UNSURE:
        return "CLASS_IN_SCRIPT", list(judged.owners), judged.reason
    if judged.kind == MISSING:
        if judged.registered or not absent:
            return "CLASS_MISSING", list(judged.owners), judged.reason
        return "CLASS_MISSING", [*judged.owners, *absent], judged.reason + "; it can as well be a class of a mod that is not installed: " + ", ".join(absent)
    if unreadable:  # whose class it is cannot be told, so it is not one that could simply be removed
        return "CLASS_MISSING", unreadable, "nobody provides this class, but not every enabled mod could be read"
    return "CLASS_UNRESOLVED", [], ""


def _class_problems(campaign_xml: Path, providers: ClassProviders, unreadable: list[str], absent: list[str], skipped: list[str]) -> list[dict]:
    """CLASS_UNRESOLVED, CLASS_MISSING and CLASS_IN_SCRIPT, one per package, owners and reason."""
    found: dict[tuple[str, str, tuple[str, ...], str], dict] = {}
    short: list[str] = []
    no_core: list[str] = []
    tokens = _tokens_with_counts(campaign_xml)
    judgements = {token: providers.judge(token, is_class) for token, (_times, _path, is_class) in tokens.items()}
    # A short element name a mod has a class for, without registering it, is that class or a field: a field is declared somewhere.
    fields = _field_names({token for token, judged in judgements.items() if judged.kind == OPEN and judged.owners and not tokens[token][2] and "." not in token}, providers)
    for token, (times, sample_path, is_class) in tokens.items():
        judged = judgements[token]
        if judged.kind not in (MISSING, OPEN, UNSURE) or token in fields:
            continue
        package = _package_of(token.replace("_-", "$"))
        if judged.kind == OPEN and judged.reason == NO_CORE:
            no_core.append(token)
            continue
        if judged.kind == OPEN and not package and not is_class and not judged.owners:
            short.append(token)
            continue
        if judged.kind == OPEN and judged.owners:
            judged = judged._replace(kind=MISSING)
        kind, owners, reason = _class_verdict(judged, unreadable, absent)
        item = found.setdefault((kind, package, tuple(owners), reason if kind == "CLASS_IN_SCRIPT" else ""),
                                {"occurrences": 0, "classes": set(), "owners": owners, "reason": reason, "sample_path": sample_path})
        item["occurrences"] += times
        item["classes"].add(token)
    if no_core:
        skipped.append(f"{len(no_core)} class(es) of the game's packages, which an enabled mod uses too, may be the game's or missing: {NO_CORE}: " + ", ".join(sorted(no_core)[:5]))
    if short and providers.vanilla is not None:
        skipped.append(f"{len(short)} name(s) look like classes but no mod or game class has them, and a field can be named so too: " + ", ".join(sorted(short)[:8]))
    problems = []
    for (kind, package, _owners, _reason), item in sorted(found.items(), key=lambda kv: (-kv[1]["occurrences"], kv[0])):
        classes = sorted(item["classes"])
        row = {"class": kind, "package": package, "occurrences": item["occurrences"], "examples": classes[:3], "classes": classes,
               "sample_path": item["sample_path"]}
        row |= {} if kind == "CLASS_UNRESOLVED" else {"owners": item["owners"], "reason": item["reason"]}
        problems.append(row | ({"severity": "REVIEW"} if kind == "CLASS_IN_SCRIPT" else {}))
    return problems


def _faction_problems(factions: _FactionIds, vanilla_core: Path, folders: list[Path]) -> list[dict]:
    content = LoadedContent([vanilla_core, *folders])
    loaded = content.factions()
    problems: list[dict] = [{"class": "FACTION_UNDEFINED", "faction": faction} for faction in sorted(factions.ids - set(loaded))]
    defined = content.ids() if factions.lists else {}
    for faction, lists in sorted(factions.lists.items()):
        for name, values in sorted(lists.items()):
            kind = FACTION_LISTS[name]
            # The game makes a damaged hull `<hull>_default_D` of every hull; a faction can hold it too (a sound save, 2026-12-21).
            missing = {value for value in values if value not in defined[kind] and not (kind == "hull" and value.removesuffix("_default_D") in defined[kind])}
            authored = missing & loaded.get(faction, {}).get(name, set())
            for ids, note in ((missing - authored, "" if kind == "hull" else HULLS_ONLY), (authored, AUTHORED)):
                row = {"class": "FACTION_LIST_UNDEFINED", "faction": faction, "list": name, "kind": kind, "ids": sorted(ids)}
                problems += [row | ({"note": note} if note else {}) | ({"severity": "REVIEW"} if note == AUTHORED else {})] if ids else []
    return problems


def _cycle_problems(save: Path) -> list[dict]:
    from .save_cycles import scan_cycles

    found, rate = scan_cycles(save)
    # The base rate keeps a diagnosis honest: the same shape (a condition market sharing its memory) is normal in most colonies.
    base_rate = (f"{len(found)} cycle(s) among {rate['pcmarkets']} condition market(s); "
                 f"{rate['pcmarkets_sharing_a_memory']} of them share a memory with another element, which is normal on its own")
    return [{"class": "MEMORY_CYCLE", **cycle, "base_rate": base_rate} for cycle in found]


def _content_problems(campaign_xml: Path, folders: dict[str, Path], absent: list[str], vanilla_core: Path | None, skipped: list[str]) -> list[dict]:
    """The problems found by reading a complete campaign.xml: classes, factions, numbers."""
    unread: list[str] = []
    indexes = class_indexes(folders, unread)
    skipped += unread
    skipped += [f"{mod_id}: {note}" for mod_id, index in indexes.items() for note in index.notes]
    providers = ClassProviders(indexes, _vanilla_lookup(vanilla_core, skipped))
    classes = _class_problems(campaign_xml, providers, sorted(set(folders) - set(indexes)), absent, skipped)
    factions, numbers = _FactionIds(), _NonFinite()
    with open_campaign_text(campaign_xml) as handle:
        for number, line in enumerate(handle, 1):
            numbers.feed(number, line)
            factions.feed(line)
    if vanilla_core is None:
        skipped.append("no vanilla core given: the FACTION_UNDEFINED and FACTION_LIST_UNDEFINED checks were skipped, and classes of the game were not looked up")
        return [*classes, *numbers.problems()]
    return [*_faction_problems(factions, Path(vanilla_core), list(folders.values())), *classes, *numbers.problems()]


def diagnose(save: Path, mods_dir: Path, vanilla_core: Path | None = None, cycles: bool = False) -> dict:
    campaign_xml = campaign_xml_path(save)
    save_dir = resolve_save_dir(save)
    skipped: list[str] = []
    installed = installed_mods(mods_dir)
    if (save_dir / "descriptor.xml").is_file():
        descriptor = parse_descriptor(save_dir)
        wanted = [str(mod.get("id") or "") for mod in descriptor["enabled_mods"]]  # type: ignore[attr-defined]
    else:
        descriptor = {"save_dir": str(save)}  # campaign.xml alone (a save sent without its descriptor): no mod-list checks
        wanted = sorted(installed)
        skipped.append("descriptor.xml is missing: the enabled-mod list, MOD_MISSING and VERSION_CHANGED checks were skipped, "
                       "and every installed mod was taken as enabled")
    unnamed = descriptor.get("unresolved_mods") or 0
    if unnamed:
        skipped.append(f"{unnamed} enabled mod(s) of the save cannot be told: descriptor.xml refers to an entry it does not hold")
    skipped += [f"{mod_id} is installed more than once ({', '.join(names)}): {names[-1]} was looked at, and which one the game loads is not known"
                for mod_id, names in doubled_mods(mods_dir).items() if mod_id in wanted]
    enabled: list[dict] = descriptor.get("enabled_mods") or []  # type: ignore[assignment]
    problems = _mod_problems(enabled, installed)
    truncated = _truncated(campaign_xml)
    if truncated:
        problems.append({"class": "TRUNCATED", "file": str(campaign_xml)})
    else:
        folders = {mod_id: installed[mod_id]["folder"] for mod_id in wanted if mod_id in installed}
        absent = sorted(set(wanted) - set(folders)) + ([f"{unnamed} mod(s) the descriptor does not name"] if unnamed else [])
        problems += _content_problems(campaign_xml, folders, absent, vanilla_core, skipped)
        if cycles:
            problems += _cycle_problems(save)
    blocked = any(problem["class"] in BLOCKING and problem.get("severity") != "REVIEW" for problem in problems)
    verdict = "TRUNCATED" if truncated else "WILL_LIKELY_FAIL" if blocked else "NO_KNOWN_PROBLEM"
    return {"schema_version": SCHEMA_VERSION, "mode": "READ_ONLY_SAVE_DOCTOR", "save": str(descriptor.get("save_dir")),
            "character": descriptor.get("character_name"), "game_version": descriptor.get("game_version"),
            "save_date": descriptor.get("save_date"), "mods_dir": str(mods_dir), "enabled_mods": len(enabled),
            "verdict": verdict, "problems": problems, "recovery": {p["class"]: RECOVERY[p["class"]] for p in problems},
            "skipped": skipped, "not_covered": [FIELDS_NOT_CHECKED, *([] if cycles else [CYCLES_NOT_LOOKED_FOR])], "note": "Read-only. A verdict is evidence, not a repair; Salvor's fixes would only ever write a copy."}
