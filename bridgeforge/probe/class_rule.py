"""`probe-group class-rule`: settle a run's class-sweep FAILs by the owner's standing rule (ROADMAP-3 95.1).

The owner, 2026-11-27: "UAF/nex is accepted since it initially declares it as required. This can be set rule for everything else." A
class that extends another mod's class cannot load while that mod is not enabled. The rule accepts such a line when
1. that mod was not enabled in the run,
2. the mod under test integrates with it: mod_info.json names it as a dependency, or the class is named in a data file only that mod
   reads (`data/config/exerelin/customStarts.json`); and nothing else in the mod leads to the class: no other data file, loose script,
   rules-command package, mod_info.json or class in its jars,
3. the class loaded in the newest finished run with that mod enabled: the same mod files, as shipped and as staged, on the same build.
Whatever fails a condition is left for a person. Each acceptance carries its condition (`only_while_missing`), so it stops covering the
line when that mod is enabled or the error is another one. The total line is not accepted here: `group_accept._covered_summaries` covers
it when every line it counts is covered (104.19).
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from bridgeforge import run_manifest, zipsafe
from bridgeforge.live.live_variants import refusal_for
from bridgeforge.probe import probe_record
from bridgeforge.probe.probe_group import _mod_info
from bridgeforge.safeio import atomic_write_json

RULE = ("Owner's standing class-sweep rule (2026-11-27: 'UAF/nex is accepted since it initially declares it as required. This can be set "
        "rule for everything else.').")
ALL_CLASSES = "all-classes"
# The folder under data/ whose files only that mod reads. A mod without one here needs a mod_info.json dependency.
ONLY_READ_BY = {"nexerelin": re.compile(r"^data/config/exerelin", re.IGNORECASE), "lw_console": re.compile(r"^data/console/", re.IGNORECASE)}
TEXT_SUFFIXES = {".json", ".csv", ".faction", ".variant", ".ship", ".skin", ".wpn", ".proj", ".system", ".java"}
_BUILD = re.compile(r"Starting Starsector (\S+) launcher")


@dataclass(frozen=True)
class Run:
    run_id: str
    enabled: frozenset[str]
    sweep: dict[str, tuple[str, str]]  # {class or `all-classes`: (status, detail)}
    classes: frozenset[str]  # the classes of the mod under test that the run was to sweep

    def finished_on(self, name: str) -> bool:
        return ALL_CLASSES in self.sweep and name in self.classes


def _read_log(rig: Path, run_id: str) -> tuple[dict[str, tuple[str, str]], str | None]:
    """The log's class-sweep lines, and the build the game says it is."""
    text = (rig / "logs" / f"{run_id}.stdout.log").read_text(encoding="utf-8", errors="replace")
    lines = map(probe_record._PROBE_LINE.search, text.splitlines())
    build = _BUILD.search(text)
    return {m["subject"]: (m["status"], m["detail"].strip()) for m in lines if m and m["check"] == "class-sweep"}, build[1] if build else None


def _config(rig: Path, run_id: str) -> dict:
    return json.loads(run_manifest.run_inputs(rig, run_id)["config"].decode("utf-8"))


def _classes(config: dict, mod_id: str) -> list[str]:
    return ((config.get("group_members") or {}).get(mod_id) or {}).get("classes") or []


def _missing(detail: str) -> tuple[str, str] | None:
    """(the optional mod, its missing class), when the line fails for a class of a known optional mod."""
    found = probe_record._NO_CLASS_DEF.search(detail)
    if found is None:
        return None
    return next(((mod, found[1]) for prefix, mod in probe_record.OPTIONAL_LIBRARY_PACKAGES.items() if found[1].startswith(prefix)), None)


def _named_in_jars(working: Path, name: str, also_missing: set[str]) -> str | None:
    """The first class in the mod's jars that names `name`, other than itself, its inner classes and classes that fail as it does."""
    whole = re.compile(rb"(?<![\w/.$])L?" + re.escape(name).replace(r"\.", "[./]").encode() + rb"(?![\w$/.])")
    for jar in sorted(working.rglob("*.jar")):
        with zipfile.ZipFile(jar) as archive:
            for entry in archive.namelist():
                other = zipsafe.javap_class_name(entry)
                if other is None or other.split("$", 1)[0] == name.split("$", 1)[0] or other in also_missing:
                    continue
                data = zipsafe.read_class(archive, entry)
                if data is None or whole.search(data):  # one too large to read is not shown to be harmless
                    return f"{jar.name}!{entry}"
    return None


def _integration(working: Path, name: str, provider: str, also_missing: set[str]) -> tuple[str | None, str | None]:
    """(what shows the integration, why it is not optional): one of them, or neither when nothing is found."""
    own_folder, shown = ONLY_READ_BY.get(provider), None
    whole = re.compile(rf"(?<![\w.$]){re.escape(name)}(?![\w$]|\.\w)")
    package = re.compile(rf"[\"']{re.escape(name.rpartition('.')[0])}[\"']")
    for path in sorted(p for p in working.rglob("*") if p.suffix.lower() in TEXT_SUFFIXES and p.is_file()):
        relative = path.relative_to(working).as_posix()
        if not relative.lower().startswith("data/") and relative.lower() != "mod_info.json":
            continue  # our reports, and sources the game does not compile (the jars are read below)
        text = path.read_text(encoding="utf-8", errors="replace")
        if relative.lower() == "data/config/settings.json" and package.search(text):
            return None, f"{relative} names its package, so rules.csv may call it by its short name"
        if not whole.search(text):
            continue
        if own_folder is None or not own_folder.match(relative):
            return None, f"{relative} names it, and the game may read that file without {provider}"
        if whole.search(re.sub(r"(?m)#.*$", "", text)):  # a commented-out line shows nothing
            shown = shown or f"{relative} names it, which only {provider} reads"
    if ".rulecmd." in name:
        return None, "it is a rules command, which rules.csv may call by its short name"
    if caller := _named_in_jars(working, name, also_missing):
        return None, f"{caller} names it, and may use it without {provider}"
    if any(isinstance(d, dict) and d.get("id") == provider for d in _mod_info(working).get("dependencies") or []):
        shown = shown or f"mod_info.json names {provider} as a dependency"
    return shown, None


def _staged(manifest: dict, mod_id: str) -> str | None:
    return next((entry.get("staged_sha256") for entry in manifest["enabled"] if entry["id"] == mod_id), None)


def _earlier_runs(rig: Path, manifest: dict, build: str | None, mod_id: str) -> list[Run]:
    """The other runs of the same files of `mod_id` (its working copy and what the rig held) on the same build, newest first."""
    same, found = manifest["targets"][mod_id]["candidate_sha256"], []
    for path in sorted((rig / "logs").glob("*.manifest.json")):
        run_id = path.name[:-len(".manifest.json")]
        if run_id == manifest["run_id"] or not (rig / "logs" / f"{run_id}.stdout.log").is_file():
            continue
        try:
            other = run_manifest.read_manifest(rig, run_id)
            if ((other["targets"].get(mod_id) or {}).get("candidate_sha256") != same or other["rig_core"] != manifest["rig_core"]
                    or _staged(other, mod_id) != _staged(manifest, mod_id)):
                continue
            classes = frozenset(_classes(_config(rig, run_id), mod_id))
        except (run_manifest.ManifestError, ValueError):  # an edited manifest, or a run whose own config is gone, proves nothing
            continue
        sweep, its_build = _read_log(rig, run_id)
        if build is not None and its_build == build:
            found.append((other["created_epoch"], Run(run_id, frozenset(e["id"] for e in other["enabled"]), sweep, classes)))
    return [run for _, run in sorted(found, key=lambda item: item[0], reverse=True)]


def _judge(run: Run, earlier: list[Run], working: Path, name: str, alike: dict[str, str]) -> tuple[dict | None, str]:
    """(the acceptance, "") or (None, why a person must look). `alike`: the run's failed classes and their details."""
    missing = _missing(alike[name])
    if missing is None:
        return None, "it does not fail for a known optional mod's class"
    provider, needs = missing
    if provider in run.enabled:
        return None, f"{provider} was enabled in this run"
    also = {other for other, detail in alike.items() if (_missing(detail) or ("",))[0] == provider}
    shown, needed = _integration(working, name, provider, also)
    if needed or not shown:
        return None, needed or f"nothing in the mod's files shows an optional integration with {provider}"
    proof = next((other for other in earlier if provider in other.enabled and other.finished_on(name)), None)
    if proof is None:
        return None, f"no run of these mod files on this build swept it with {provider} enabled"
    if name in proof.sweep:
        return None, f"it failed in {proof.run_id} too, the newest such run with {provider} enabled"
    return {"check": "class-sweep", "subject": name, "only_while_missing": {"mod": provider, "class": needs},
            "reason": f"Setup-dependent: it needs {provider}, which was not enabled in {run.run_id}; {shown}. It loaded in {proof.run_id}, a run "
                      f"of the same mod files on the same build with {provider} enabled. {RULE}"}, ""


def _existing(workspace: Path) -> dict:
    """The workspace's probe_accepted.json; ValueError when it is not one, so nothing is written over it."""
    path = workspace / "working" / probe_record.ACCEPTED_PROBE_FILE
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"accepted": []}
    if not isinstance(data, dict) or not isinstance(data.get("accepted"), list):
        raise ValueError(f"{path} does not hold a list under \"accepted\"")
    return data


def class_rule(rig: Path, queue: Path, test_id: str, *, apply: bool = False) -> dict:
    """What the rule settles in run `test_id`, per mod; with `apply`, the settled lines are added to each mod's probe_accepted.json."""
    manifest, config = run_manifest.read_manifest(rig, test_id), _config(rig, test_id)
    comparison = refusal_for(manifest.get("compared_builds"))
    if comparison:  # 88.4: it says nothing about the workspace's own build
        raise ValueError(comparison)
    sweep, build = _read_log(rig, test_id)
    failed = {name: detail for name, (status, detail) in sweep.items()
              if status == "FAIL" and name != ALL_CLASSES and not probe_record._SWEEP_ARTEFACT.search(detail)}
    workspaces = probe_record._workspaces_by_mod_id(queue, rig / "mods")
    enabled = frozenset(entry["id"] for entry in manifest["enabled"])
    mods, unowned, writes = [], set(failed), []
    for mod_id in config.get("group_members") or {}:
        names, workspace = [n for n in _classes(config, mod_id) if n in failed], workspaces.get(mod_id)
        if not names or mod_id not in manifest["targets"] or workspace is None:
            continue
        unowned -= set(names)
        existing, working = _existing(workspace), workspace / "working"
        known = {item["subject"] for item in existing["accepted"] if isinstance(item, dict) and item.get("check") == "class-sweep"
                 and item.get("subject") in failed and probe_record.condition_met(item, [failed[item["subject"]]], set(enabled))}
        run = Run(test_id, enabled, sweep, frozenset(names))
        changed = run_manifest._tree_hash(working) != manifest["targets"][mod_id]["candidate_sha256"]
        earlier = [] if changed else _earlier_runs(rig, manifest, build, mod_id)
        settled, left = [], []
        for name in (n for n in names if n not in known):
            entry, why = (None, "the working copy changed since this run") if changed else _judge(run, earlier, working, name, failed)
            if entry:
                settled.append(entry)
            else:
                left.append({"class": name, "why": why})
        if settled:
            writes.append((working / probe_record.ACCEPTED_PROBE_FILE, {**existing, "accepted": [*existing["accepted"], *settled]}))
        mods.append({"mod_id": mod_id, "workspace": workspace.name, "settled": settled, "left": left, "already_accepted": sorted(known & set(names))})
    for path, data in writes if apply else []:  # only once every member's file was read
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, data)
    return {"schema_version": 1, "mode": "CLASS_RULE", "test_id": test_id, "failed": len(failed), "applied": apply, "mods": mods, "unowned": sorted(unowned)}


def render(result: dict) -> list[str]:
    if not result["failed"]:
        return [f"{result['test_id']}: no class-sweep FAIL line to settle"]
    lines = []
    for mod in result["mods"]:
        lines.append(f"{mod['workspace']}: {len(mod['settled'])} line(s) {'accepted' if result['applied'] else 'the rule would accept'}, "
                     f"{len(mod['left'])} left for a person, {len(mod['already_accepted'])} accepted before")
        lines += [f"  {item['subject']}: {item['reason']}" for item in mod["settled"]]
        lines += [f"  LEFT {item['class']}: {item['why']}" for item in mod["left"]]
    lines += [f"LEFT {name}: the run's config names no tested workspace for it" for name in result["unowned"]]
    if not result["applied"] and any(mod["settled"] for mod in result["mods"]):
        lines.append("Nothing written; add --apply to accept them.")
    return lines
