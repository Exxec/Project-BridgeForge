"""`probe-group fix-coverage`: what a live run shows about the things a revival changed (ROADMAP-3 93.10).

A PASS says the run found nothing wrong, not that it looked at the change. FSF ExtendPack passed after its ship-system crash was fixed, and
so did the build before the fix (AB-FSF-20261225): the crash comes and goes, and nothing in the log says whether the changed class ran.

The changes are read from the files, original/ against working/ (`live_trust.audit_shipped`'s two trees), not from the revive ledger, which
holds the last pass only. Each changed hull, variant, weapon, wing, ship system, hull mod and jar class gets the strongest evidence in the
run's log and its own probe config:

- FOUGHT: the hull, or the variant the probe deploys for it, or a module of that variant, was in a battle.
- ABOARD: it belongs to a ship that fought: a weapon, wing, system, hull mod or class, or a fighter of a wing it carries. The log does not
  show it firing or running.
- LOADED: the probe resolved it, or loaded the class. Loading links nothing: a call to a method the game no longer has does not show.
- NOT_SEEN: nothing in the log is about it. These are what a person can try by hand.

An item whose shown text alone changed (a translated name) is counted apart. What cannot be judged is listed: loose code, a table or jar that
changed without a changed id, and other files (rules, texts, factions, pictures). Nothing that changed is left out. Read-only.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

from bridgeforge.live.live_trust import original_root, shipped_files

FOUGHT, ABOARD, LOADED, NOT_SEEN = "FOUGHT", "ABOARD", "LOADED", "NOT_SEEN"
_TABLES = {"data/hulls/ship_data.csv": "hull", "data/weapons/weapon_data.csv": "weapon", "data/hulls/wing_data.csv": "wing",
           "data/shipsystems/ship_systems.csv": "system", "data/hullmods/hull_mods.csv": "hullmod"}
_SPECS = {".ship": ("hull", "hullId"), ".skin": ("hull", "skinHullId"), ".variant": ("variant", "variantId"), ".wpn": ("weapon", "id"),
          ".system": ("system", "id")}
_PARITY_KINDS = {"hull": "hulls", "weapon": "weapons", "wing": "wings", "hullmod": "hullmods"}
_ENDS = {"content-ids": "all-content", "class-sweep": "all-classes", "content-parity": ""}  # parity: one line per mod, matched by its id
_LINE = re.compile(r"BF-PROBE\|[^|\r\n]*\|(?P<check>[^|\r\n]*)\|(?P<status>[A-Z]+)\|(?P<subject>[^|\r\n]*)\|(?P<detail>[^\r\n]*)")
_HULL = re.compile(r"hull=(\S+)")
# Columns and keys that only change what the player reads.
_TEXT = frozenset({"name", "designation", "tech/manufacturer", "role desc", "primaryRoleStr", "speedStr", "trackingStr", "turnRateStr", "accuracyStr",
                   "customPrimary", "customPrimaryHL", "customAncillary", "customAncillaryHL", "desc", "short", "sModDesc", "displayName",
                   "hullName", "weaponName", "descriptionPrefix"})
_CODE = (".java", ".kt", ".proj", ".jar", ".class")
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


def _jar_classes(files: dict[str, Path], jars: list[str]) -> dict[str, str]:
    """{class entry: sha256} over the jars mod_info names, so a jar that was only renamed or split changes nothing."""
    from bridgeforge.archive import _jar_entries

    found: dict[str, str] = {}
    for name in jars:
        path = files.get(name.replace("\\", "/"))
        entries = _jar_entries(path) if path is not None else {}
        if entries is None:
            raise FixCoverageError(f"{path} cannot be read as a jar")
        found.update({entry: digest for entry, digest in entries.items() if entry.endswith(".class")})
    return found


def _class_changes(old: dict[str, str], new: dict[str, str]) -> tuple[dict[str, list[str]], list[str]]:
    """({outer class: what changed in it}, classes that are gone). A change to an inner class alone says so: the probe loads outer ones only."""
    changed: dict[str, list[str]] = {}
    gone: list[str] = []
    for entry in sorted(set(old) | set(new)):
        if old.get(entry) == new.get(entry):
            continue
        name = entry[:-len(".class")].replace("/", ".")
        outer = name.split("$")[0]
        if entry in new:
            changed.setdefault(outer, []).append("code" if name == outer else f"inner class {name[len(outer) + 1:]}")
        elif name != outer and f"{outer.replace('.', '/')}.class" in new:
            changed.setdefault(outer, []).append(f"inner class {name[len(outer) + 1:]} removed")
        elif name == outer:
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
    jars = {str(j).replace("\\", "/") for tree in (root, working) for j in _mod_info(tree).get("jars") or []}
    for relative in sorted(set(before) | set(after)):
        old, new = before.get(relative), after.get(relative)
        if old is not None and new is not None and old.read_bytes() == new.read_bytes() or relative in _OWN_FILES:
            continue
        table = _TABLES.get(relative.lower())
        if table:
            changes.table(table, relative, old, new)
        elif Path(relative).suffix.lower() in _SPECS:
            changes.spec(relative, old, new)
        elif relative in jars:
            changes.files += _other_entries(relative, old, new)
        else:
            changes.files.append(relative)
    changed, gone = _class_changes(_jar_classes(before, _mod_info(root).get("jars") or []), _jar_classes(after, _mod_info(working).get("jars") or []))
    for name, what in changed.items():
        changes.add("class", name, "jars", what)
    changes.removed |= {("class", name) for name in gone}
    return {"items": changes.items, "removed": sorted(changes.removed - set(changes.items)), "files": changes.files}


def _other_entries(relative: str, old: Path | None, new: Path | None) -> list[str]:
    """Changed jar entries that are no class, as `jar!entry` (a config or a text a class reads); the manifest is the jar tool's own."""
    from bridgeforge.archive import _jar_entries

    was = (_jar_entries(old) or {}) if old is not None else {}
    now = (_jar_entries(new) or {}) if new is not None else {}
    return [f"{relative}!{name}" for name in sorted(set(was) | set(now))
            if was.get(name) != now.get(name) and not name.endswith(".class") and not name.upper().startswith("META-INF/")]


class _Ships:
    """What the ships that fought carry, read from the workspace's own files."""

    def __init__(self, working: Path, config: dict, hulls: set[str]) -> None:
        self.files = shipped_files(working)
        self.hulls = hulls
        self.carried: dict[str, set[str]] = {kind: set() for kind in ("hull", "variant", "weapon", "wing", "system", "hullmod")}
        specs = {r: _json(p) or {} for r, p in self.files.items() if Path(r).suffix.lower() in (*_SPECS, ".proj")}
        self.specs = specs
        self.loadouts = {_spec_id(r, d): d for r, d in specs.items() if r.lower().endswith(".variant")}
        self.hull_files = {_spec_id(r, d): d for r, d in specs.items() if r.lower().endswith((".ship", ".skin"))}
        self.rows = {kind: _rows(self.files.get(table)) or {} for table, kind in _TABLES.items()}
        self.variants = {v for h, v in (config.get("variants") or {}).items() if h in hulls}
        self.variants |= {module for v in self.variants for module in self._modules(v) if (self.loadouts.get(module) or {}).get("hullId") in hulls}
        for variant in self.variants:
            self._loadout(variant)
        for hull in hulls:
            self._hull(hull)
        for wing in sorted(self.carried["wing"]):
            self._fighter(wing)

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
        hull = str((self.loadouts.get(variant) or {}).get("hullId") or "")
        if variant:
            self.carried["variant"].add(variant)
            self._loadout(variant)
        if hull:
            self.carried["hull"].add(hull)
            self._hull(hull)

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
        for match in _LINE.finditer(text):
            # A check that looks at everything ends with a line of its own; without it the check stopped part way and vouches for nothing.
            if match["subject"] == _ENDS.get(match["check"], match["subject"]) or match["subject"] == f"mod={mod_id}":
                self.ran.add(match["check"])
            if match["status"] == "FAIL":
                self.failed.add((match["check"], match["subject"]))
            if match["check"] == "combat-deployment":
                self.hulls |= set(_HULL.findall(match["detail"]))
            if match["check"] == "content-parity" and match["status"] == "FAIL" and match["subject"] == f"mod={mod_id}":
                self.parity_missing += " " + match["detail"]
        self.expected = (config.get("content_parity") or {}).get(mod_id) or {}
        self.checked = {("variant", i) for kind in ("ship", "other") for i in (config.get("content_variants") or {}).get(kind) or []} \
            | {("wing", i) for i in config.get("content_wings") or []}
        self.classes = set(config.get("class_sweep") or [])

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
    ships = _Ships(working, config, log.hulls)
    plugin = str(_mod_info(working).get("modPlugin") or "")
    rows = []
    for (kind, ident), item in sorted(changes["items"].items()):
        what = sorted(set(item["what"]))
        evidence, why = _evidence(kind, ident, log, ships)
        if kind == "class" and evidence == LOADED:
            if all(w.startswith("inner class") for w in what):  # the probe loads no inner class by itself
                evidence, why = NOT_SEEN, "only an inner class changed, and the probe loads outer ones"
            elif ident == plugin:
                why = "loaded; it is the mod's plugin, which the game runs at start-up"
        rows.append({"kind": kind, "id": ident, "what": what, "files": item["files"], "evidence": evidence, "why": why,
                     "text_only": set(what) <= _TEXT})
    counts = {level: sum(1 for row in rows if row["evidence"] == level and not row["text_only"]) for level in (FOUGHT, ABOARD, LOADED, NOT_SEEN)}
    return {"schema_version": 1, "mode": "FIX_COVERAGE", "workspace": workspace.name, "items": rows, "counts": counts,
            "removed": [f"{kind} {ident}" for kind, ident in changes["removed"]], "files": changes["files"]}


def _evidence(kind: str, ident: str, log: _Log, ships: _Ships) -> tuple[str, str]:
    if kind == "hull" and ident in ships.hulls:
        return FOUGHT, "in a battle"
    if kind == "variant" and ident in ships.variants:
        return FOUGHT, "the variant deployed for its hull"
    if ident in ships.carried.get(kind, ()):
        return ABOARD, "with a ship that fought; the log does not show it in use"
    users = sorted(set(ships.users_of(ident))) if kind == "class" else []
    aboard = [f"{user_kind} {user}" for user_kind, user in users if user in ships.carried[user_kind]]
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
             + ", ".join(f"{counts[level]} {level}" for level in (FOUGHT, ABOARD, LOADED, NOT_SEEN))]
    for level in (NOT_SEEN, LOADED, ABOARD, FOUGHT):
        rows = [row for row in judged if row["evidence"] == level]
        lines += [f"  {level:<8} {row['kind']} {row['id']} ({', '.join(row['what'])[:80]}): {row['why']}" for row in rows[:limit]]
        if len(rows) > limit:
            lines.append(f"  {level:<8} and {len(rows) - limit} more (--json lists them)")
    if len(judged) < len(result["items"]):
        lines.append(f"  only their text changed: {len(result['items']) - len(judged)} more (--json lists them)")
    if result["removed"]:
        lines.append(f"  removed by the revival, so not looked for ({len(result['removed'])}): {', '.join(result['removed'][:limit])}"
                     + (f" and {len(result['removed']) - limit} more (--json lists them)" if len(result["removed"]) > limit else ""))
    code = [f for f in result["files"] if f.split(" (")[0].lower().endswith(_CODE) or f.split(" (")[0].lower() in _TABLES]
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
    result["warning"] = _not_the_run(workspace, run_manifest.read_manifest(rig, test_id))
    return result


def _not_the_run(workspace: Path, manifest: dict) -> str | None:
    from bridgeforge.run_manifest import _tree_hash

    working = workspace / "working"
    target = manifest["targets"].get(_mod_id(working))
    if target is None:
        return "this mod was not a target of the run"
    if _tree_hash(working) != target["candidate_sha256"]:
        return "the working copy has changed since the run, so what it shows is about the older files"
    return None
