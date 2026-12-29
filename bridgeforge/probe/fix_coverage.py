"""`probe-group fix-coverage`: what a live run shows about the things a revival changed (ROADMAP-3 93.10).

A PASS says the run found nothing wrong, not that it looked at the change. FSF ExtendPack passed after its ship-system crash was fixed, and
so did the build before the fix (AB-FSF-20261225): the crash comes and goes, and nothing in the log says whether the changed class ran.

The changes are read from the files, original/ against working/ (`live_trust.audit_shipped`'s two trees), not from the revive ledger, which
holds the last pass only. Each changed hull, variant, weapon, wing, ship system, hull mod and jar class gets the strongest evidence in the
run's log and its own probe config:

- FOUGHT: the hull, or the variant the probe deploys for it, or a module of that variant, was in a battle.
- USED: a ship system was switched on, or a weapon fired or began to, in the battle (probe 0.3.14). A class only as the `statsScript` of a
  system that was, which the game calls while it runs. A system never seen to end is said to be so: FSF's crash came at the end.
- ABOARD: it belongs to a ship that fought: a weapon, wing, system, hull mod or class, or a fighter of a wing it carries. The log does not
  show it firing or running.
- LOADED: the probe resolved it, or loaded the class. Loading links nothing: a call to a method the game no longer has does not show.
- NOT_SEEN: nothing in the log is about it. These are what a person can try by hand.

An item whose shown text alone changed (a translated name) is counted apart. What cannot be judged is listed: loose code, a table or jar that
changed without a changed id, and other files (rules, texts, factions, pictures). Of mod_info.json only the version stamp and
texts go unsaid. Read-only.
"""
from __future__ import annotations

import json
import re
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path

from bridgeforge.live.live_trust import original_root, shipped_files
from bridgeforge.mod_files import jar_entries
from bridgeforge.probe.probe_record import LOADOUT
from bridgeforge.zipsafe import entry_sha256

FOUGHT, USED, ABOARD, LOADED, NOT_SEEN = "FOUGHT", "USED", "ABOARD", "LOADED", "NOT_SEEN"
_LEVELS = (FOUGHT, USED, ABOARD, LOADED, NOT_SEEN)
_TABLES = {"data/hulls/ship_data.csv": "hull", "data/weapons/weapon_data.csv": "weapon", "data/hulls/wing_data.csv": "wing",
           "data/shipsystems/ship_systems.csv": "system", "data/hullmods/hull_mods.csv": "hullmod"}
_SPECS = {".ship": ("hull", "hullId"), ".skin": ("hull", "skinHullId"), ".variant": ("variant", "variantId"), ".wpn": ("weapon", "id"),
          ".system": ("system", "id")}
_PARITY_KINDS = {"hull": "hulls", "weapon": "weapons", "wing": "wings", "hullmod": "hullmods"}
_ENDS = {"content-ids": "all-content", "class-sweep": "all-classes", "content-parity": ""}  # parity: one line per mod, matched by its id
_LINE = re.compile(r"BF-PROBE\|[^|\r\n]*\|(?P<check>[^|\r\n]*)\|(?P<status>[A-Z]+)\|(?P<subject>[^|\r\n]*)\|(?P<detail>[^\r\n]*)")
_FRAME = 0.05  # seconds: a slow frame of a big battle
_USES = re.compile(r"started=(\d+) ended=(\d+)")
_HULL = re.compile(r"hull=(\S+)")
# Columns and keys that only change what the player reads.
_TEXT = frozenset({"name", "designation", "tech/manufacturer", "role desc", "primaryRoleStr", "speedStr", "trackingStr", "turnRateStr", "accuracyStr",
                   "customPrimary", "customPrimaryHL", "customAncillary", "customAncillaryHL", "desc", "short", "sModDesc", "displayName",
                   "hullName", "weaponName", "descriptionPrefix"})
_CODE = (".java", ".kt", ".proj", ".jar", ".class")
_SIGNATURE = re.compile(r"META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA))", re.IGNORECASE)  # the jar tool's and the signer's own
_MOD_INFO_TEXT = frozenset({"name", "version", "gameVersion", "author", "description"})
_OWN_FILES = ("mod_info.json", "BRIDGEFORGE_CREDITS.txt")  # every revival writes these


class FixCoverageError(ValueError):
    """The workspace's changes cannot be read."""


def _json(path: Path) -> dict | None:
    """The object in a lenient JSON file, or None when it cannot be read as one."""
    from bridgeforge.scan.scan_json import _load_lenient_json_file

    data = _load_lenient_json_file(path)
    return data if isinstance(data, dict) else None


def _spec_id(relative: str, data: dict | None) -> str:
    return str((data or {}).get(_SPECS[Path(relative).suffix.lower()][1]) or Path(relative).stem)


def _mod_info(working: Path) -> dict:
    from bridgeforge.mod_files import read_mod_info

    return read_mod_info(working) or {}


def _mod_id(working: Path) -> str:
    return str(_mod_info(working).get("id") or "")


def _rows(path: Path | None) -> dict[str, dict] | None:
    """{id: row} of the rows the game reads (one whose first cell starts with # is a comment); None when the table cannot be read."""
    from bridgeforge.scan.scan_json import _read_csv_rows_lenient
    from bridgeforge.scan.scanner import _first_value_commented

    if path is None:
        return {}
    rows = _read_csv_rows_lenient(path)
    if rows is None:
        return None
    return {row["id"].strip(): row for row in rows if isinstance(row.get("id"), str) and row["id"].strip() and not _first_value_commented(row)}


def _jar(path: Path) -> dict[str, str] | None:
    """{entry: sha256} of a jar, a damaged entry marked as such (Nightcross's original has one bad CRC among 442); None when it is no jar."""
    digests: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                try:
                    digests[info.filename] = entry_sha256(archive, info)
                except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error):  # damaged, encrypted or an unknown compression
                    digests[info.filename] = f"cannot be read, CRC {info.CRC:08x}"
    except (OSError, zipfile.BadZipFile):  # the callers name the jar: a shipped one stops the report, an original one is listed
        return None
    return digests


def _named_jars(files: dict[str, Path], tree: Path) -> list[str]:
    """The shipped files mod_info's `jars` names, in its order, however it spells them (`./jars/m.jar`, another case)."""
    spelled = {name.lower(): name for name in files}
    wanted = [j.replace("\\", "/").removeprefix("./").lower() for j in jar_entries(_mod_info(tree))]
    return [spelled[name] for name in dict.fromkeys(wanted) if name in spelled]


def _jar_classes(jars: dict[str, dict[str, str] | None], names: list[str]) -> dict[str, list[tuple[str, str]]]:
    """{class entry: [(jar, sha256) of every copy, in mod_info's order]}. Two jars may hold one class (UAF.jar and UAF_VFX.jar share seven,
    all different), and which one the game loads is not proven, so a change to any copy counts. A jar that was only renamed changes nothing."""
    found: dict[str, list[tuple[str, str]]] = {}
    for name in names:
        for entry, digest in (jars.get(name) or {}).items():
            if entry.endswith(".class"):
                found.setdefault(entry, []).append((name, digest))
    return found


def _digests(copies: list[tuple[str, str]] | None) -> list[str]:
    return [digest for _, digest in copies or []]


def _class_changes(old: dict[str, list[tuple[str, str]]], new: dict[str, list[tuple[str, str]]]) -> tuple[dict[str, list[str]], list[str]]:
    """({outer class: what changed in it}, classes that are gone). A change to an inner class alone says so: the probe loads outer ones only."""
    changed: dict[str, list[str]] = {}
    gone: list[str] = []
    for entry in sorted(set(old) | set(new)):
        if _digests(old.get(entry)) == _digests(new.get(entry)):
            continue
        name = entry[:-len(".class")].replace("/", ".")
        outer = name.split("$")[0]
        if entry in new:
            changed.setdefault(outer, []).append("code" if name == outer else f"inner class {name[len(outer) + 1:]}")
        elif name != outer and f"{outer.replace('.', '/')}.class" in new:
            changed.setdefault(outer, []).append(f"inner class {name[len(outer) + 1:]} removed")
        elif name == outer or f"{outer.replace('.', '/')}.class" not in old:
            gone.append(name)
    return changed, gone


def _changed_keys(before: dict | None, after: dict | None) -> list[str]:
    """The top-level keys that differ. A file that reads the same but is written differently may be a repair the game needed."""
    if before is None or after is None:
        return ["a file BridgeForge cannot read, so what changed is not known"]
    return sorted(k for k in {**before, **after} if before.get(k) != after.get(k)) or ["written differently, same values"]


def _changed_columns(before: dict, after: dict) -> list[str]:
    """The columns whose cells differ, a dropped column and cells past the header (key None) included; an absent cell reads as blank."""
    return sorted({str(c or "cells past the header") for c in {**before, **after} if (before.get(c) or "") != (after.get(c) or "")})


class _Changes:
    """What differs between the author's files and the shipped ones."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict] = {}
        self.removed: set[tuple[str, str]] = set()
        self.files: list[str] = []

    def add(self, kind: str, ident: str, relative: str, what: list[str]) -> None:
        item = self.items.setdefault((kind, ident), {"files": [], "what": []})
        item["files"].append(relative)
        item["what"] += what

    def table(self, kind: str, relative: str, old: Path | None, new: Path | None) -> None:
        was, now = _rows(old), _rows(new)
        if was is None or now is None:
            self.files.append(f"{relative} (cannot be read)")
            return
        found = {i: ["added"] if i not in was else _changed_columns(was[i], now[i]) for i in now}
        for ident, what in sorted(found.items()):
            if what:
                self.add(kind, ident, relative, what)
        gone = set(was) - set(now)
        self.removed |= {(kind, ident) for ident in gone}
        if not gone and not any(found.values()):
            self.files.append(f"{relative} (no row's cells changed)")

    def spec(self, relative: str, old: Path | None, new: Path | None) -> None:
        kind = _SPECS[Path(relative).suffix.lower()][0]
        before, after = _json(old) if old is not None else None, _json(new) if new is not None else None
        if new is None:
            self.removed.add((kind, _spec_id(relative, before)))
        else:
            self.add(kind, _spec_id(relative, after), relative, ["added"] if old is None else _changed_keys(before, after))


def changed_items(workspace: Path) -> dict:
    """{"items": {(kind, id): {"files", "what"}}, "removed": [(kind, id)], "files": [other changed paths]} of working/ against original/."""
    root, working = original_root(workspace), Path(workspace) / "working"
    if root is None:
        raise FixCoverageError(f"{workspace} has no single original/ mod root to compare with")
    before, after = shipped_files(root), shipped_files(working)
    changes = _Changes()
    named = _named_jars(before, root), _named_jars(after, working)
    changed_jars = []
    for relative in sorted(set(before) | set(after)):
        old, new = before.get(relative), after.get(relative)
        if old is not None and new is not None and old.read_bytes() == new.read_bytes() or relative in _OWN_FILES:
            continue
        table = _TABLES.get(relative.lower())
        if table:
            changes.table(table, relative, old, new)
        elif Path(relative).suffix.lower() in _SPECS:
            changes.spec(relative, old, new)
        elif relative in (*named[0], *named[1]):
            changed_jars.append(relative)
        else:
            changes.files.append(relative)
    _compare_jars(changes, changed_jars, before, after, named)
    _compare_mod_info(changes, _mod_info(root), _mod_info(working))
    for key in changes.removed & set(changes.items):  # its file is gone and its row changed, or the other way round
        changes.items[key]["what"].append("its file or row was removed")
    return {"items": changes.items, "removed": sorted(changes.removed - set(changes.items)), "files": sorted(changes.files)}


def _compare_jars(changes: _Changes, changed: list[str], before: dict[str, Path], after: dict[str, Path], named: tuple[list[str], list[str]]) -> None:
    """The classes and other entries that differ over the jars mod_info names. A shipped jar must be readable; an original may be broken,
    which can be what the revival repaired, and is said."""
    old, new = {n: _jar(before[n]) for n in named[0]}, {n: _jar(after[n]) for n in named[1]}
    for name, entries in new.items():
        if entries is None:
            raise FixCoverageError(f"{after[name]} cannot be read as a jar")
    was, now = _jar_classes(old, named[0]), _jar_classes(new, named[1])
    classes, gone = _class_changes(was, now)
    for name, what in classes.items():
        entry = name.replace(".", "/")
        jars = {jar for e in {*was, *now} if e == f"{entry}.class" or e.startswith(f"{entry}$") for jar, _ in now.get(e) or was[e]}
        changes.add("class", name, ", ".join(sorted(jars)), what)
    changes.removed |= {("class", name) for name in gone}
    for name in changed:
        if name in old and old[name] is None:
            changes.files.append(f"{name} (the original cannot be read, so every class counts as changed)")
            continue
        a, b = old.get(name) or {}, new.get(name) or {}
        differing = [e for e in sorted({*a, *b}) if a.get(e) != b.get(e)]
        others = [e for e in differing if not e.endswith(".class") and not _SIGNATURE.fullmatch(e)]
        changes.files += [f"{name}!{entry}" for entry in others]
        if not others and not any(e.endswith(".class") for e in differing):
            changes.files.append(f"{name} (no class or other entry changed)")


def _compare_mod_info(changes: _Changes, before: dict, after: dict) -> None:
    """What a revival changed in mod_info.json besides the version stamp and texts: `modPlugin`, `jars` and `dependencies` decide what loads."""
    keys = sorted(k for k in {**before, **after} if before.get(k) != after.get(k) and k not in _MOD_INFO_TEXT)
    if keys:
        changes.files.append(f"mod_info.json ({', '.join(keys)})")


class _Ships:
    """What the ships that fought carry, read from the workspace's own files."""

    def __init__(self, working: Path, config: dict, log: _Log) -> None:
        self.files = shipped_files(working)
        hulls = self.hulls = log.hulls
        self.carried: dict[str, set[str]] = {kind: set() for kind in ("hull", "variant", "weapon", "wing", "system", "hullmod")}
        specs = {r: _json(p) or {} for r, p in self.files.items() if Path(r).suffix.lower() in (*_SPECS, ".proj")}
        self.specs = specs
        self.loadouts = {_spec_id(r, d): d for r, d in specs.items() if r.lower().endswith(".variant")}
        self.hull_files = {_spec_id(r, d): d for r, d in specs.items() if r.lower().endswith((".ship", ".skin"))}
        spelled = {name.lower(): path for name, path in self.files.items()}
        self.rows = {kind: _rows(spelled.get(table)) or {} for table, kind in _TABLES.items()}
        self.variants = {v for h, v in (config.get("variants") or {}).items() if h in log.planned} | log.loadouts
        modules = {m for v in self.variants for m in self._modules(v) if self._hull_of(m) in hulls}
        # The log names a module's hull, not its variant: of two variants on one hull, which was built is not known.
        self.variants |= {m for m in modules if sum(self._hull_of(o) == self._hull_of(m) for o in modules) == 1}
        self.carried["variant"] |= modules - self.variants
        for variant in self.variants | modules:
            self._loadout(variant)
        for hull in hulls:
            self._hull(hull)
        for wing in sorted(self.carried["wing"]):
            self._fighter(wing)

    def _hull_of(self, variant: str) -> str:
        return str((self.loadouts.get(variant) or {}).get("hullId") or "")

    def _modules(self, variant: str) -> set[str]:
        modules = (self.loadouts.get(variant) or {}).get("modules")
        slots = [modules] if isinstance(modules, dict) else modules if isinstance(modules, list) else []
        return {str(v) for slot in slots if isinstance(slot, dict) for v in slot.values()}

    def _loadout(self, variant: str) -> None:
        data = self.loadouts.get(variant) or {}
        for group in data.get("weaponGroups") or []:
            if isinstance(group, dict) and isinstance(group.get("weapons"), dict):
                self.carried["weapon"] |= {str(w) for w in group["weapons"].values()}
        self.carried["wing"] |= set(map(str, data.get("wings") or []))
        for key in ("hullMods", "permaMods", "sMods"):
            self.carried["hullmod"] |= set(map(str, data.get(key) or []))

    def _hull(self, hull: str) -> None:
        data, row = self.hull_files.get(hull) or {}, self.rows["hull"].get(hull) or {}
        weapons = data.get("builtInWeapons")
        self.carried["weapon"] |= {str(w) for w in weapons.values()} if isinstance(weapons, dict) else set()
        self.carried["wing"] |= set(map(str, data.get("builtInWings") or []))
        self.carried["hullmod"] |= set(map(str, data.get("builtInMods") or []))
        self.carried["system"] |= {str(s).strip() for s in (data.get("systemId"), row.get("system id"), row.get("defense id")) if s}

    def _fighter(self, wing: str) -> None:
        """The probe logs no fighters, so what one is and carries is aboard the ship that carries its wing."""
        variant = str((self.rows["wing"].get(wing) or {}).get("variant") or "").strip()
        hull = self._hull_of(variant)
        if variant:
            self.carried["variant"].add(variant)
            self._loadout(variant)
        if hull:
            self.carried["hull"].add(hull)
            self._hull(hull)

    def stats_script(self, system: str) -> str:
        """The class the game calls while the system runs."""
        return next((str(d.get("statsScript") or "") for r, d in self.specs.items() if r.lower().endswith(".system") and _spec_id(r, d) == system), "")

    def unseen(self, system: str) -> str:
        """Why the probe may have missed a use of this system, or "": one without time on, cooldown or ammunition (a drone launcher) leaves
        nothing to see between two frames."""
        row = self.rows["system"].get(system)
        if row is None:
            return "not seen in use, and its times are not in the mod's own table, so an instant use may have been missed"
        times = 0.0
        for column in ("charge up", "active", "down", "cooldown", "max uses"):
            try:
                times += float(str(row.get(column) or 0))
            except ValueError:
                return f"not seen in use, and its '{column}' cannot be read, so an instant use may have been missed"
        return "" if times >= _FRAME else "it starts and ends within a frame, so the probe cannot see it"

    def users_of(self, name: str) -> Iterator[tuple[str, str]]:
        """(kind, id) of the systems, weapons and hull mods whose data names the class, a weapon through its projectile too. A whole name
        only: `a.Fix` is not `a.FixTwo`. Comments are not data."""
        whole = re.compile(rf"(?<![\w.$]){re.escape(name)}(?![\w$])")
        shots = {str(d.get("id") or Path(r).stem) for r, d in self.specs.items() if r.lower().endswith(".proj") and whole.search(json.dumps(d))}
        for relative, data in self.specs.items():
            kind = _SPECS.get(Path(relative).suffix.lower(), ("", ""))[0]
            if kind in ("system", "weapon") and (whole.search(json.dumps(data)) or kind == "weapon" and data.get("projectileSpecId") in shots):
                yield kind, _spec_id(relative, data)
        for kind in ("hullmod", "system"):
            for ident, row in self.rows[kind].items():
                if any(isinstance(cell, str) and whole.search(cell) for cell in row.values()):
                    yield kind, ident


class _Log:
    """The probe's lines the evidence comes from."""

    def __init__(self, text: str, config: dict, mod_id: str) -> None:
        self.failed: set[tuple[str, str]] = set()
        self.hulls: set[str] = set()
        self.ran: set[str] = set()
        self.parity_missing: str = ""
        self.systems: dict[str, tuple[int, int]] = {}
        self.fired: set[str] = set()
        self.loadouts: set[str] = set()  # extra ones, named by the ship (93.30)
        self.planned: set[str] = set()  # hulls that fought other than with an extra loadout, so with the plan's variant
        first: dict[str, set[str]] = {}  # of the battle being read; its totals follow only if it reached its end
        battles = watched = 0
        for match in _LINE.finditer(text):
            # A check that looks at everything ends with a line of its own; without it the check stopped part way and vouches for nothing.
            if match["subject"] == _ENDS.get(match["check"], match["subject"]) or match["subject"] == f"mod={mod_id}":
                self.ran.add(match["check"])
            if match["status"] == "FAIL":
                self.failed.add((match["check"], match["subject"]))
            if match["check"] == "combat-deployment":
                hulls = set(_HULL.findall(match["detail"]))
                self.hulls |= hulls
                self.planned |= hulls if LOADOUT not in match["subject"] else set()
                self.loadouts |= {match["subject"].split(LOADOUT, 1)[1]} if LOADOUT in match["subject"] else set()
            if match["check"] == "combat-system" and (uses := _USES.match(match["detail"])):
                started, ended = self.systems.get(match["subject"], (0, 0))
                self.systems[match["subject"]] = (started + int(uses[1]), ended + int(uses[2]))
            if match["check"] == "combat-system-first":
                first.setdefault(match["subject"], set()).add(match["detail"].split(" ")[0])
            if match["check"] == "probe" and match["subject"] == "combat" and match["detail"].startswith("START"):
                battles += 1
            if match["check"] == "combat-use":
                watched += "problems=0" in match["detail"]
                first = {}
            if match["check"] == "combat-weapons":
                self.fired |= {w.strip() for w in match["detail"].split(",") if w.strip()}
            if match["check"] == "content-parity" and match["status"] == "FAIL" and match["subject"] == f"mod={mod_id}":
                self.parity_missing += " " + match["detail"]
        for ident, seen in first.items():  # all there is of a battle that crashed
            started, ended = self.systems.get(ident, (0, 0))
            self.systems[ident] = (started + 1, ended + int("ended" in seen))
        self.looked = 0 < battles == watched  # every battle was watched to its end, with no ship's use lost to an error
        self.expected = (config.get("content_parity") or {}).get(mod_id) or {}
        self.checked = {("variant", i) for kind in ("ship", "other") for i in (config.get("content_variants") or {}).get(kind) or []} \
            | {("wing", i) for i in config.get("content_wings") or []}
        self.classes = set(config.get("class_sweep") or [])

    def use(self, kind: str, ident: str) -> str | None:
        """How a system or weapon was used in battle, or None."""
        if kind == "system" and ident in self.systems:
            started, ended = self.systems[ident]
            return f"switched on {started}x" + (f", ended {ended}x" if ended else ", never seen to end")
        return "fired or began to" if kind == "weapon" and ident in self.fired else None

    def loaded(self, kind: str, ident: str) -> bool:
        """Whether a check that ran covers this id and did not report it."""
        if kind == "class":
            return "class-sweep" in self.ran and ident in self.classes and ("class-sweep", ident) not in self.failed
        if "content-ids" in self.ran and (kind, ident) in self.checked:
            return not any(check == "content-ids" and subject.split(":")[-1] == ident for check, subject in self.failed)
        if "content-parity" in self.ran and ident in (self.expected.get(_PARITY_KINDS.get(kind, "")) or []):
            return "..." not in self.parity_missing and re.search(rf"(?<![\w-]){re.escape(ident)}(?![\w-])", self.parity_missing) is None
        return False


def coverage(workspace: Path, log_text: str, config: dict) -> dict:
    """The evidence for each changed item: {"items": [{"kind", "id", "what", "evidence", "why"}], "removed", "files", "counts"}."""
    workspace = Path(workspace)
    changes, working = changed_items(workspace), workspace / "working"
    log = _Log(log_text, config, _mod_id(working))
    ships = _Ships(working, config, log)
    plugin = str(_mod_info(working).get("modPlugin") or "")
    rows = []
    for (kind, ident), item in sorted(changes["items"].items()):
        what = sorted(set(item["what"]))
        evidence, why = _evidence(kind, ident, log, ships)
        if kind == "class" and all(w.startswith("inner class") for w in what):  # the probe loads and follows outer classes
            if evidence == LOADED:
                evidence, why = NOT_SEEN, "only an inner class changed, and the probe loads outer ones"
            elif evidence == USED:
                evidence, why = ABOARD, f"{why}, but only an inner class changed; whether that ran is not shown"
        elif kind == "class" and evidence == LOADED:
            if ident == plugin:
                why = "loaded; it is the mod's plugin, which the game runs at start-up"
        rows.append({"kind": kind, "id": ident, "what": what, "files": item["files"], "evidence": evidence, "why": why,
                     "text_only": set(what) <= _TEXT})
    counts = {level: sum(1 for row in rows if row["evidence"] == level and not row["text_only"]) for level in _LEVELS}
    return {"schema_version": 1, "mode": "FIX_COVERAGE", "workspace": workspace.name, "items": rows, "counts": counts,
            "removed": [f"{kind} {ident}" for kind, ident in changes["removed"]], "files": changes["files"]}


def _evidence(kind: str, ident: str, log: _Log, ships: _Ships) -> tuple[str, str]:
    if kind == "hull" and ident in ships.hulls:
        return FOUGHT, "in a battle"
    if kind == "variant" and ident in ships.variants:
        return FOUGHT, "the variant deployed for its hull"
    used = log.use(kind, ident)
    if used:
        return USED, f"{used} in a battle"
    if ident in ships.carried.get(kind, ()):
        unused = log.looked and kind in ("system", "weapon")
        doubt = ships.unseen(ident) if unused and kind == "system" else ""
        return ABOARD, "with a ship that fought; " + (doubt or ("not used in the battle" if unused else "the log does not show it in use"))
    users = sorted(set(ships.users_of(ident))) if kind == "class" else []
    aboard = [f"{user_kind} {user}" for user_kind, user in users if user in ships.carried[user_kind]]
    in_use = [(user_kind, user, how) for user_kind, user in users if (how := log.use(user_kind, user))]
    runs = [f"{user_kind} {user} ({how})" for user_kind, user, how in in_use if user_kind == "system" and ships.stats_script(user) == ident]
    if runs:
        return USED, f"the script of {', '.join(runs)}"
    if in_use:
        return ABOARD, f"named by {', '.join(f'{k} {u} ({how})' for k, u, how in in_use)}; whether this code ran is not shown"
    if aboard:
        return ABOARD, f"used by {', '.join(aboard)} on a ship that fought; the log does not show it running"
    if not log.loaded(kind, ident):
        return NOT_SEEN, "nothing in the log is about it"
    if kind == "class":
        return LOADED, "loaded, not linked or run" + (f"; used by {', '.join(f'{k} {u}' for k, u in users)}, found on no ship that fought" if users else "")
    return LOADED, "resolved by the probe, found on no ship that fought"


def coverage_lines(result: dict, limit: int = 20) -> list[str]:
    """The result for a person: what was not seen first."""
    counts = result["counts"]
    judged = [row for row in result["items"] if not row["text_only"]]
    lines = [f"{result['workspace']}: {len(judged)} changed item(s): "
             + ", ".join(f"{counts[level]} {level}" for level in _LEVELS)]
    for level in reversed(_LEVELS):
        rows = [row for row in judged if row["evidence"] == level]
        lines += [f"  {level:<8} {row['kind']} {row['id']} ({', '.join(row['what'])[:80]}): {row['why']}" for row in rows[:limit]]
        if len(rows) > limit:
            lines.append(f"  {level:<8} and {len(rows) - limit} more (--json lists them)")
    if len(judged) < len(result["items"]):
        lines.append(f"  only their text changed: {len(result['items']) - len(judged)} more (--json lists them)")
    if result["removed"]:
        lines.append(f"  removed by the revival, so not looked for ({len(result['removed'])}): {', '.join(result['removed'][:limit])}"
                     + (f" and {len(result['removed']) - limit} more (--json lists them)" if len(result["removed"]) > limit else ""))
    code = [f for f in result["files"] if f.split(" (")[0].lower().endswith(_CODE) or f.split(" (")[0].lower() in (*_TABLES, "mod_info.json")]
    if code:  # never cut: a change here can matter as much as one above
        lines.append(f"  not judged, code and tables ({len(code)}): {', '.join(code)}")
    rest = [f for f in result["files"] if f not in code]
    if rest:
        shown = ", ".join(rest[:limit]) + (f" and {len(rest) - limit} more (--json lists them)" if len(rest) > limit else "")
        lines.append(f"  not judged, other files ({len(rest)}): {shown}")
    return lines


def fix_coverage(workspace: Path, rig: Path, test_id: str) -> dict:
    """`coverage` for one run on the rig, with a warning when the workspace's files are not the ones that ran."""
    from bridgeforge import run_manifest

    workspace, rig = Path(workspace).expanduser().resolve(), Path(rig).expanduser().resolve()
    if not _mod_id(workspace / "working"):
        raise FixCoverageError(f"{workspace} has no working copy with a mod id")
    config = json.loads(run_manifest.run_inputs(rig, test_id)["config"].decode("utf-8"))
    log = rig / "logs" / f"{test_id}.stdout.log"
    if not log.is_file():
        raise FixCoverageError(f"no log {log}")
    result = coverage(workspace, log.read_text(encoding="utf-8", errors="replace"), config)
    result["test_id"] = test_id
    manifest = run_manifest.read_manifest(rig, test_id)
    result["warning"] = _not_the_run(workspace, manifest) or not_staged(workspace, rig, manifest)
    return result


def not_staged(workspace: Path, rig: Path, manifest: dict) -> str | None:
    """Why the files the rig played are not the working copy the manifest names, or None. The manifest hashes that copy at launch: one edited after
    the install has the new files' hash beside the old files' run. The probe mission's row, which the installer adds, is no difference (104.22)."""
    from .probe_mission_row import hash_with_probe_row

    working = Path(workspace) / "working"
    mod_id = _mod_id(working)
    staged = {entry["id"]: entry["staged_sha256"] for entry in manifest["enabled"]}
    candidate = manifest["targets"][mod_id]["candidate_sha256"]
    if staged.get(mod_id) == candidate or ("bridgeforge_probe" in staged and staged.get(mod_id) == hash_with_probe_row(rig, working)):
        return None
    return "the files on the rig were not this working copy's; install it again and play the usual run"


def _not_the_run(workspace: Path, manifest: dict) -> str | None:
    from bridgeforge.run_manifest import _tree_hash

    working = workspace / "working"
    target = manifest["targets"].get(_mod_id(working))
    if target is None:
        return "this mod was not a target of the run"
    if _tree_hash(working) != target["candidate_sha256"]:
        return "the working copy has changed since the run, so what it shows is about the older files"
    return None
