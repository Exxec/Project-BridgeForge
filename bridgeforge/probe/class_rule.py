"""`probe-group class-rule`: settle a run's class-sweep FAILs by the owner's standing rule (ROADMAP-3 95.1).

The owner, 2026-11-27: "UAF/nex is accepted since it initially declares it as required. This can be set rule for everything else." A
class that extends another mod's class cannot load while that mod is not enabled. The rule accepts such a line when
1. that mod was not enabled in the run,
2. the mod under test integrates with it: mod_info.json names it as a dependency, or the class is named in a data file only that mod
   reads (`data/config/exerelin/customStarts.json`), and in no data file the game itself reads,
3. the class loaded in a run with that mod enabled: the same mod files (the manifests' candidate hash) on the same core.
Whatever fails a condition is left for a person. Done by hand for Bultach, UAF, SEEKER and Sunrider before this.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from bridgeforge import run_manifest
from bridgeforge.probe import probe_record
from bridgeforge.probe.probe_group import _mod_info
from bridgeforge.safeio import atomic_write_json

RULE = ("Owner's standing class-sweep rule (2026-11-27: 'UAF/nex is accepted since it initially declares it as required. This can be set "
        "rule for everything else.').")
ALL_CLASSES = "all-classes"
# The folder under data/ whose files only that mod reads. A mod without one here needs a mod_info.json dependency.
ONLY_READ_BY = {"nexerelin": re.compile(r"^config/exerelin", re.IGNORECASE), "lw_console": re.compile(r"^console/", re.IGNORECASE)}
DATA_SUFFIXES = {".json", ".csv", ".faction", ".variant", ".ship", ".skin", ".wpn", ".proj", ".system"}


def _sweep(log: Path) -> dict[str, tuple[str, str]]:
    """{class or `all-classes`: (status, detail)} from a log's class-sweep lines."""
    lines = map(probe_record._PROBE_LINE.search, log.read_text(encoding="utf-8", errors="replace").splitlines())
    return {m["subject"]: (m["status"], m["detail"].strip()) for m in lines if m and m["check"] == "class-sweep"}


def _provider(detail: str) -> str | None:
    missing = probe_record._NO_CLASS_DEF.search(detail)
    if missing is None:
        return None
    return next((mod for prefix, mod in probe_record.OPTIONAL_LIBRARY_PACKAGES.items() if missing[1].startswith(prefix)), None)


def _integration(working: Path, name: str, provider: str) -> tuple[str | None, str | None]:
    """(what shows the integration, why it is not optional): one of them, or neither when nothing is found."""
    own_folder, shown = ONLY_READ_BY.get(provider), None
    whole = re.compile(rf"(?<![\w.$]){re.escape(name)}(?![\w$]|\.\w)")
    data = working / "data"
    for path in sorted(p for p in data.rglob("*") if p.suffix.lower() in DATA_SUFFIXES and p.is_file()):
        if not whole.search(path.read_text(encoding="utf-8", errors="replace")):
            continue
        relative = path.relative_to(data).as_posix()
        if own_folder is None or not own_folder.match(relative):
            return None, f"data/{relative} names it, and the game may read that file without {provider}"
        shown = shown or f"data/{relative} names it, which only {provider} reads"
    if any(isinstance(d, dict) and d.get("id") == provider for d in _mod_info(working).get("dependencies") or []):
        shown = shown or f"mod_info.json names {provider} as a dependency"
    return shown, None


def _enabled(manifest: dict) -> set[str]:
    return {entry["id"] for entry in manifest["enabled"]}


def _earlier_runs(rig: Path, test_id: str, manifest: dict, mod_id: str) -> list[tuple[str, set[str], dict]]:
    """(run id, enabled mods, class-sweep lines) of other runs of the same files of `mod_id` on the same core, newest first."""
    same = manifest["targets"][mod_id]["candidate_sha256"]
    found = []
    for path in (rig / "logs").glob("*.manifest.json"):
        run_id = path.name[:-len(".manifest.json")]
        log = rig / "logs" / f"{run_id}.stdout.log"
        if run_id == test_id or not log.is_file():
            continue
        try:
            other = run_manifest.read_manifest(rig, run_id)
        except run_manifest.ManifestError:  # an old or edited manifest proves nothing
            continue
        if (other["targets"].get(mod_id) or {}).get("candidate_sha256") == same and other["rig_core"] == manifest["rig_core"]:
            found.append((other["created_epoch"], run_id, _enabled(other), log))
    return [(run_id, enabled, _sweep(log)) for _, run_id, enabled, log in sorted(found, key=lambda run: run[0], reverse=True)]


def _loaded_in(rig: Path, runs: list[tuple[str, set[str], dict]], mod_id: str, name: str, provider: str) -> str | None:
    """The newest run that had `provider` enabled, swept this class of this mod to the end, and did not fail on it."""
    for run_id, enabled, sweep in runs:
        if provider not in enabled or ALL_CLASSES not in sweep or name in sweep:
            continue
        try:
            config = json.loads(run_manifest.run_inputs(rig, run_id)["config"].decode("utf-8"))
        except (run_manifest.ManifestError, ValueError):  # without the run's own config it is not shown that the class was swept
            continue
        if name in ((config.get("group_members") or {}).get(mod_id) or {}).get("classes", []):
            return run_id
    return None


def _judge(rig: Path, run: tuple[str, set[str]], runs: list, mod_id: str, working: Path, name: str, detail: str) -> tuple[str | None, str]:
    """(the acceptance's reason, "") or (None, why a person must look)."""
    test_id, enabled = run
    provider = _provider(detail)
    if provider is None:
        return None, "it does not fail for a known optional mod's class"
    if provider in enabled:
        return None, f"{provider} was enabled in this run"
    shown, needed = _integration(working, name, provider)
    if needed or not shown:
        return None, needed or f"nothing in the mod's data shows an optional integration with {provider}"
    loaded = _loaded_in(rig, runs, mod_id, name, provider)
    if loaded is None:
        return None, f"no run of these mod files on this core loaded it with {provider} enabled"
    return (f"Setup-dependent: it needs {provider}, which was not enabled in {test_id}; {shown}. It loaded in {loaded}, a run of the same mod "
            f"files on the same core with {provider} enabled. {RULE}"), ""


def class_rule(rig: Path, queue: Path, test_id: str, *, apply: bool = False) -> dict:
    """What the rule settles in run `test_id`, per mod; with `apply`, the settled lines are added to each mod's probe_accepted.json."""
    manifest = run_manifest.read_manifest(rig, test_id)
    config = json.loads(run_manifest.run_inputs(rig, test_id)["config"].decode("utf-8"))
    sweep = _sweep(rig / "logs" / f"{test_id}.stdout.log")
    failed = {name: detail for name, (status, detail) in sweep.items() if status == "FAIL" and name != ALL_CLASSES}
    workspaces = probe_record._workspaces_by_mod_id(queue, rig / "mods")
    accepted = probe_record.accepted_probe_findings(queue, rig / "mods")
    owners = {mod_id: [n for n in member.get("classes") or [] if n in failed] for mod_id, member in (config.get("group_members") or {}).items()}
    mods, unowned = [], sorted(set(failed) - {name for names in owners.values() for name in names})
    for mod_id, names in owners.items():
        workspace = workspaces.get(mod_id)
        if not names or mod_id not in manifest["targets"] or workspace is None:
            unowned += names
            continue
        known = {item["subject"] for item in accepted.get(mod_id, []) if item["check"] == "class-sweep"}
        runs = _earlier_runs(rig, test_id, manifest, mod_id)
        settled, left = [], []
        for name in (n for n in names if n not in known):
            reason, why = _judge(rig, (test_id, _enabled(manifest)), runs, mod_id, workspace / "working", name, failed[name])
            if reason:
                settled.append({"check": "class-sweep", "subject": name, "reason": reason})
            else:
                left.append({"class": name, "why": why})
        # The total counts every member's classes, so it is settled only when this mod owns every failed line.
        if settled and not left and len(names) == len(failed) and ALL_CLASSES not in known:
            settled.append({"check": "class-sweep", "subject": ALL_CLASSES, "reason": f"The total of the {len(names)} accepted class(es) of "
                            f"{test_id} ({sweep.get(ALL_CLASSES, ('', 'no total'))[1]}). {RULE}"})
        if apply and settled:
            _write(workspace, settled)
        mods.append({"mod_id": mod_id, "workspace": workspace.name, "settled": settled, "left": left, "already_accepted": sorted(known & set(names))})
    return {"schema_version": 1, "mode": "CLASS_RULE", "test_id": test_id, "failed": len(failed), "applied": apply, "mods": mods, "unowned": sorted(unowned)}


def _write(workspace: Path, settled: list[dict]) -> None:
    path = workspace / "working" / probe_record.ACCEPTED_PROBE_FILE
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, {**data, "accepted": [*data.get("accepted", []), *settled]})


def render(result: dict) -> list[str]:
    if not result["failed"]:
        return [f"{result['test_id']}: no class-sweep FAIL line"]
    lines = []
    for mod in result["mods"]:
        lines.append(f"{mod['workspace']}: {len(mod['settled'])} line(s) {'accepted' if result['applied'] else 'the rule would accept'}, "
                     f"{len(mod['left'])} left for a person, {len(mod['already_accepted'])} accepted before")
        lines += [f"  {item['subject']}: {item['reason']}" for item in mod["settled"]]
        lines += [f"  LEFT {item['class']}: {item['why']}" for item in mod["left"]]
    lines += [f"LEFT {name}: no tested workspace owns it" for name in result["unowned"]]
    if not result["applied"] and any(mod["settled"] for mod in result["mods"]):
        lines.append("Nothing written; add --apply to accept them.")
    return lines
