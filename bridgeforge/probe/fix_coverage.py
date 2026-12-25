"""`probe-group fix-coverage`: what a live run shows about the things a revival changed (ROADMAP-3 93.10).

A PASS says the run found nothing wrong, not that it looked at the change. FSF ExtendPack passed after its ship-system crash was fixed, and
so did the build before the fix (AB-FSF-20261225): the crash comes and goes, and nothing in the log says whether the changed class ran.

The changes are read from the files, original/ against working/ (`live_trust.audit_shipped`'s two trees), not from the revive ledger, which
holds the last pass only. Each changed hull, variant, weapon, wing, ship system, hull mod and jar class gets the strongest evidence in the
run's log and its own probe config:

- FOUGHT: the hull, or the variant the probe deploys for it, was in a battle.
- ABOARD: a weapon, wing, system, hull mod or class belongs to a ship that fought. The log does not show it firing or running.
- LOADED: the probe resolved it, or loaded and linked the class.
- NOT_SEEN: nothing in the log is about it. These are what a person can try by hand.

An item whose shown text alone changed (a translated name) is counted apart. Other changed files (rules, texts, factions, pictures) are
listed as not judged. Read-only.
"""
from __future__ import annotations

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
_OWN_FILES = ("mod_info.json", "BRIDGEFORGE_CREDITS.txt")  # every revival writes these


class FixCoverageError(ValueError):
    """The workspace's changes cannot be read."""


def _json(path: Path) -> dict:
    from bridgeforge.scan.scan_json import _load_lenient_json_file

    data = _load_lenient_json_file(path)
    return data if isinstance(data, dict) else {}


def _mod_id(working: Path) -> str:
    from bridgeforge.mod_files import read_mod_info

    return str((read_mod_info(working) or {}).get("id") or "")


def _rows(path: Path | None) -> dict[str, dict]:
    from bridgeforge.scan.scan_json import _read_csv_rows_lenient

    rows = (_read_csv_rows_lenient(path) or []) if path is not None else []
    return {row["id"].strip(): row for row in rows if isinstance(row.get("id"), str) and row["id"].strip() and not row["id"].startswith("#")}


def _outer(entry: str) -> str:
    """A jar entry as the dotted name of its outermost class."""
    return entry[:-len(".class")].split("$")[0].replace("/", ".")


def _changed_classes(before: Path | None, after: Path) -> set[str]:
    from bridgeforge.archive import _jar_entries

    new = _jar_entries(after)
    if new is None:
        raise FixCoverageError(f"{after} cannot be read as a jar")
    old = (_jar_entries(before) or {}) if before is not None else {}
    return {_outer(name) for name, digest in new.items() if name.endswith(".class") and old.get(name) != digest}


def _changed_keys(before: dict, after: dict) -> list[str]:
    """The top-level keys that differ; "layout" when only the file's writing does."""
    return sorted(k for k in {**before, **after} if before.get(k) != after.get(k)) or ["layout"]


def changed_items(workspace: Path) -> dict:
    """{"items": {(kind, id): {"files", "what"}}, "removed": [(kind, id)], "files": [other changed paths]} of working/ against original/."""
    root = original_root(workspace)
    if root is None:
        raise FixCoverageError(f"{workspace} has no single original/ mod root to compare with")
    before, after = shipped_files(root), shipped_files(Path(workspace) / "working")
    items: dict[tuple[str, str], dict] = {}
    removed: list[tuple[str, str]] = []
    others: list[str] = []

    def add(kind: str, ident: str, relative: str, what: list[str]) -> None:
        item = items.setdefault((kind, ident), {"files": [], "what": []})
        item["files"].append(relative)
        item["what"] += what

    for relative in sorted(set(before) | set(after)):
        old, new = before.get(relative), after.get(relative)
        if old is not None and new is not None and old.read_bytes() == new.read_bytes() or relative in _OWN_FILES:
            continue
        table, spec = _TABLES.get(relative), _SPECS.get(Path(relative).suffix.lower())
        if table:
            was, now = _rows(old), _rows(new)
            for ident in sorted(now):
                columns = sorted(c for c in now[ident] if c and (was.get(ident) or {}).get(c) != now[ident][c])
                if ident not in was or columns:
                    add(table, ident, relative, ["added"] if ident not in was else columns)
            removed += [(table, ident) for ident in sorted(set(was) - set(now))]
        elif spec:
            kind, key = spec
            ident = str(_json(new or old).get(key) or Path(relative).stem)  # type: ignore[arg-type]
            if new is None:
                removed.append((kind, ident))
            else:
                add(kind, ident, relative, ["added"] if old is None else _changed_keys(_json(old), _json(new)))
        elif relative.lower().endswith(".jar") and new is not None:
            for name in sorted(_changed_classes(old, new)):
                add("class", name, relative, ["code"])
        else:
            others.append(relative)
    return {"items": items, "removed": [r for r in removed if r not in items], "files": others}


class _Ships:
    """What the ships that fought carry, read from the workspace's own files."""

    def __init__(self, working: Path, config: dict, hulls: set[str]) -> None:
        files = shipped_files(working)
        self.working = working
        self.hulls = hulls
        self.variants = {v for h, v in (config.get("variants") or {}).items() if h in hulls}
        self.carried: dict[str, set[str]] = {"weapon": set(), "wing": set(), "system": set(), "hullmod": set()}
        for relative, path in files.items():
            suffix = Path(relative).suffix.lower()
            if suffix == ".variant":
                data = _json(path)
                if data.get("variantId") in self.variants:
                    self._variant(data)
            elif suffix in (".ship", ".skin"):
                data = _json(path)
                if data.get("hullId" if suffix == ".ship" else "skinHullId") in hulls:
                    self._hull(data)
        for ident, row in _rows(files.get("data/hulls/ship_data.csv")).items():
            if ident in hulls:
                self.carried["system"] |= {str(row.get(c) or "").strip() for c in ("system id", "defense id")}

    def _variant(self, data: dict) -> None:
        for group in data.get("weaponGroups") or []:
            if isinstance(group, dict) and isinstance(group.get("weapons"), dict):
                self.carried["weapon"] |= {str(w) for w in group["weapons"].values()}
        self.carried["wing"] |= set(map(str, data.get("wings") or []))
        for key in ("hullMods", "permaMods", "sMods"):
            self.carried["hullmod"] |= set(map(str, data.get(key) or []))

    def _hull(self, data: dict) -> None:
        weapons = data.get("builtInWeapons")
        self.carried["weapon"] |= {str(w) for w in weapons.values()} if isinstance(weapons, dict) else set()
        self.carried["wing"] |= set(map(str, data.get("builtInWings") or []))
        self.carried["hullmod"] |= set(map(str, data.get("builtInMods") or []))
        self.carried["system"] |= {str(data[k]) for k in ("systemId",) if data.get(k)}

    def users_of(self, name: str) -> Iterator[tuple[str, str]]:
        """(kind, id) of the systems, weapons and hull mods whose files name the class. A whole name only: `a.Fix` is not `a.FixTwo`."""
        whole = re.compile(rf"(?<![\w.$]){re.escape(name)}(?![\w$])")
        for relative, path in shipped_files(self.working).items():
            table, spec = _TABLES.get(relative), _SPECS.get(Path(relative).suffix.lower())
            if spec and spec[0] in ("system", "weapon") and whole.search(path.read_text(encoding="utf-8", errors="replace")):
                yield spec[0], str(_json(path).get(spec[1]) or Path(relative).stem)
            elif table in ("hullmod", "system"):
                for ident, row in _rows(path).items():
                    if any(isinstance(cell, str) and whole.search(cell) for cell in row.values()):
                        yield table, ident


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
        self.checked = {i for kind in ("ship", "other") for i in (config.get("content_variants") or {}).get(kind) or []} \
            | set(config.get("content_wings") or []) | set(config.get("content_ship_hulls") or {})
        self.classes = set(config.get("class_sweep") or [])

    def loaded(self, kind: str, ident: str) -> bool:
        """Whether a check that ran covers this id and did not report it."""
        if kind == "class":
            swept = {c for c in self.classes if c.split("$")[0] == ident}
            return "class-sweep" in self.ran and bool(swept) and not any(("class-sweep", c) in self.failed for c in swept)
        if "content-ids" in self.ran and ident in self.checked:
            return not any(check == "content-ids" and subject.endswith(ident) for check, subject in self.failed)
        if "content-parity" in self.ran and ident in (self.expected.get(_PARITY_KINDS.get(kind, "")) or []):
            return "..." not in self.parity_missing and re.search(rf"(?<![\w-]){re.escape(ident)}(?![\w-])", self.parity_missing) is None
        return False


def coverage(workspace: Path, log_text: str, config: dict) -> dict:
    """The evidence for each changed item: {"items": [{"kind", "id", "what", "evidence", "why"}], "removed", "files", "counts"}."""
    workspace = Path(workspace)
    changes, working = changed_items(workspace), workspace / "working"
    log = _Log(log_text, config, _mod_id(working))
    ships = _Ships(working, config, log.hulls)
    rows = []
    for (kind, ident), item in sorted(changes["items"].items()):
        evidence, why = _evidence(kind, ident, log, ships)
        what = sorted(set(item["what"]))
        rows.append({"kind": kind, "id": ident, "what": what, "files": item["files"], "evidence": evidence, "why": why,
                     "text_only": set(what) <= _TEXT | {"layout"}})
    counts = {level: sum(1 for row in rows if row["evidence"] == level and not row["text_only"]) for level in (FOUGHT, ABOARD, LOADED, NOT_SEEN)}
    return {"schema_version": 1, "mode": "FIX_COVERAGE", "workspace": workspace.name, "items": rows, "counts": counts,
            "removed": [f"{kind} {ident}" for kind, ident in changes["removed"]], "files": changes["files"]}


def _evidence(kind: str, ident: str, log: _Log, ships: _Ships) -> tuple[str, str]:
    if kind == "hull" and ident in ships.hulls:
        return FOUGHT, "in a battle"
    if kind == "variant" and ident in ships.variants:
        return FOUGHT, "the variant deployed for its hull"
    if ident in ships.carried.get(kind, ()):
        return ABOARD, "on a ship that fought; the log does not show it in use"
    if kind == "class":
        users = sorted(set(ships.users_of(ident)))
        aboard = [f"{user_kind} {user}" for user_kind, user in users if user in ships.carried.get(user_kind, ())]
        if aboard:
            return ABOARD, f"used by {', '.join(aboard)} on a ship that fought; the log does not show it running"
        if log.loaded(kind, ident):
            return LOADED, "loaded and linked" + (f"; used by {', '.join(f'{k} {u}' for k, u in users)}, on no ship that fought" if users else "")
        return NOT_SEEN, "not among the classes the probe loaded"
    if log.loaded(kind, ident):
        return LOADED, "resolved by the probe, on no ship that fought"
    return NOT_SEEN, "nothing in the log is about it"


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
        lines.append(f"  removed by the revival, so not looked for: {', '.join(result['removed'][:limit])}")
    if result["files"]:
        shown = ", ".join(result["files"][:limit]) + (f" and {len(result['files']) - limit} more" if len(result["files"]) > limit else "")
        lines.append(f"  not judged ({len(result['files'])} other changed file(s)): {shown}")
    return lines


def fix_coverage(workspace: Path, rig: Path, test_id: str) -> dict:
    """`coverage` for one run on the rig, with a warning when the workspace's files are not the ones that ran."""
    import json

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
