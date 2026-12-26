"""`probe-group live-queue --variant NAME=FOLDER`: one planned group played once per build of a member (ROADMAP-3 88.4).

Comparing two builds of a mod (RC3 against RC4, 2026-10-26) needed the rig's mod folder swapped by hand, and the probe's class list
then named the wrong build. Here the plan's group is written out once per build: the member's files come from the build's own folder,
go into the rig folder `<workspace>--<NAME>`, and the probe's config is made from that same folder. The live queue then plays the
groups like any others, so the pause flag, the interruption rule and the checkpoint hold. The build folders are only read.

A comparison is not a validation: the run's manifest and its config name the build, and `run_manifest.evaluate_run`, which `accept` and
`record` both ask, refuses such a run. Nor may it change what later runs play: the rig folders it sets aside and stages are written to
`<rig>/live_variants.json` first, and `restore_rig` undoes them when the queue ends, or at the next install when it was killed.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path

from bridgeforge.copy_drift import _collect
from bridgeforge.safeio import atomic_write_json, safe_rmtree, safe_unlink

_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,28}[A-Za-z0-9_-])?")  # no dot at the end: Windows drops it from a folder name
STATE_FILE = "live_variants.json"
PARKED = "_live-variants"
CUT_AT = 160  # group_report cuts a crash message at 160 characters and a probe line's detail at 200


class LiveVariantError(ValueError):
    """The builds named on the command line cannot be compared."""


def parse_variants(specs: list[str]) -> dict[str, Path]:
    """{NAME: FOLDER} from `NAME=FOLDER` arguments, in the order given."""
    found: dict[str, Path] = {}
    for spec in specs:
        name, separator, folder = spec.partition("=")
        if not separator or not folder.strip():
            raise LiveVariantError(f"--variant {spec!r}: write NAME=FOLDER")
        if not _NAME.fullmatch(name):
            raise LiveVariantError(f"--variant {spec!r}: a name is up to 30 letters, digits, '.', '_' or '-', not ending in a dot (it names a rig folder)")
        if name.casefold() in {known.casefold() for known in found}:
            raise LiveVariantError(f"--variant {name}: the name is used twice")
        found[name] = Path(folder.strip())
    if len(found) < 2:
        raise LiveVariantError("--variant needs at least two builds to compare")
    return found


def build_root(folder: Path) -> Path:
    """The mod folder of a build: a workspace's `working/`, the folder itself, or the one mod folder inside it (an archive)."""
    folder = Path(folder).expanduser().resolve()
    if not folder.is_dir():
        raise LiveVariantError(f"{folder} is not a folder (extract an archive first)")
    for candidate in (folder / "working", folder):
        if (candidate / "mod_info.json").is_file():
            return candidate.resolve()
    nested = [child for child in sorted(folder.iterdir()) if (child / "mod_info.json").is_file()]
    if len(nested) != 1:
        raise LiveVariantError(f"{folder} holds {len(nested)} mod folders; name the folder with the build's mod_info.json")
    return nested[0].resolve()


def build_digest(root: Path) -> str:
    """One hash over the names and bytes of the files a build ships."""
    total = hashlib.sha256()
    for name, path in sorted(_collect(root).items()):
        total.update(f"{name}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode("utf-8"))
    return total.hexdigest()


def member_working(member: dict, queue: Path) -> Path:
    """The folder a member is installed from: a compared build's own, else its workspace's working copy."""
    return Path(member["source"]) if member.get("source") else Path(queue) / member["workspace"] / "working"


def variant_plan(plan: dict, group_number: int, variants: dict[str, Path], queue: Path, rig: Path) -> dict:
    """`plan` reduced to one group per build of the member the builds belong to. The other members are played in every group; one that
    would stage the compared mod as a provider gets the build instead."""
    from bridgeforge.probe.probe_group import _mod_info

    group = next((g for g in plan.get("groups", []) if g["group"] == group_number), None)
    if group is None:
        raise LiveVariantError(f"no group {group_number} in the plan")
    roots = {name: build_root(folder) for name, folder in variants.items()}
    for name, root in roots.items():
        if root.is_relative_to(Path(rig).resolve()):
            raise LiveVariantError(f"--variant {name}: {root} is inside the rig, which a run changes; name a copy outside it")
    ids = {name: _mod_info(root).get("id") for name, root in roots.items()}
    if len(set(ids.values())) != 1:
        raise LiveVariantError("the builds are of different mods: " + ", ".join(f"{name} is {mod_id}" for name, mod_id in ids.items()))
    mod_id = next(iter(ids.values()))
    if mod_id not in {m["mod_id"] for m in group["members"]}:
        raise LiveVariantError(f"group {group_number} has no member with the mod id {mod_id}")
    digests: dict[str, str] = {}
    for name, root in roots.items():
        digest = build_digest(root)
        same = next((other for other, known in digests.items() if known == digest), None)
        if same is not None:
            raise LiveVariantError(f"{same} and {name} ship the same files; there is nothing to compare")
        digests[name] = digest
    # The queue resumes a stopped comparison only while every file it played is the same, the other members' too.
    others = "".join(build_digest(member_working(m, queue)) for m in group["members"] if m["mod_id"] != mod_id)
    groups = []
    for number, (name, root) in enumerate(roots.items(), 1):
        one = copy.deepcopy(group)
        one.update(group=number, variant=name, build=hashlib.sha256((digests[name] + others).encode("ascii")).hexdigest())
        members = [{**m, "stage_providers": [p for p in m["stage_providers"] if p["mod_id"] != mod_id]} if m.get("stage_providers") else m
                   for m in one["members"]]
        one["members"] = [{**m, "workspace": f"{m['workspace']}--{name}", "tested_for": m["workspace"], "source": str(root), "variant": name}
                          if m["mod_id"] == mod_id else m for m in members]
        groups.append(one)
    return {**{k: v for k, v in plan.items() if k != "groups"}, "groups": groups,
            "compares": {"mod_id": mod_id, "group": group_number, "scenarios_differ": _scenarios_differ(roots)}}


def _scenarios_differ(roots: dict[str, Path]) -> bool:
    """Whether the builds carry different PROBE_SCENARIO.json files: an extracted release usually has none, a workspace may."""
    from bridgeforge.probe.probe_scenario import scenario_path

    paths = [Path(scenario_path(root)) for root in roots.values()]
    return len({path.read_bytes() if path.is_file() else b"" for path in paths}) > 1


# ---- the rig: what a comparison stages and sets aside -----------------------------------------------------------

def _state(rig: Path) -> dict:
    path = Path(rig) / STATE_FILE
    if not path.is_file():
        return {}
    problem = "it is not what this command writes"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if all(isinstance(row["for"], str) and isinstance(row["mod_id"], str) and isinstance(row["name"], str) for row in state["staged"].values()) \
                and all(isinstance(name, str) for name in state["parked"]):
            return state
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        problem = f"{type(exc).__name__}: {exc}"
    raise LiveVariantError(f"{path} cannot be read ({problem}). It says what a comparison of builds changed in this rig: remove the <workspace>--<NAME> "
                           f"folders from mods, move what is in {PARKED} back to mods, then delete the file")


def staged_for(rig: Path) -> dict[str, str]:
    """{rig folder of a staged build: the workspace it is compared for}."""
    return {folder: row["for"] for folder, row in (_state(rig).get("staged") or {}).items()}


def staged_builds(rig: Path) -> dict[str, str]:
    """{mod id: NAME} of the builds staged in the rig now, from before the first folder is touched until the rig is put back."""
    return {row["mod_id"]: row["name"] for row in (_state(rig).get("staged") or {}).values()}


def restore_rig(rig: Path) -> list[str]:
    """Undo a comparison's staging: remove the builds' rig folders and bring back the folders set aside for them. The names brought back.
    A folder is renamed, never copied: with a file in it open, a copy stops halfway and leaves two partial mods (review of 88.4). The state
    file goes last, so whatever stops this is tried again by the next install."""
    rig = Path(rig)
    state, mods = _state(rig), rig / "mods"
    if not state:
        return []
    parked = [name for name in state["parked"] if (rig / PARKED / name).exists()]
    both = [name for name in parked if (mods / name).exists()]
    if both:
        raise LiveVariantError(f"{', '.join(both)} is both in {mods} and in {rig / PARKED}, where a comparison of builds had put it; keep the right "
                               "copy in one of the two and run this again")
    for folder in state["staged"]:
        safe_rmtree(mods / folder, [mods])
    for name in parked:
        os.rename(rig / PARKED / name, mods / name)
    safe_unlink(rig / STATE_FILE, [rig])
    return parked


def prepare_rig(group: dict, rig: Path) -> None:
    """Before a group is installed: undo an earlier comparison, then set aside the rig's own copies of a mod this group compares.
    What will be moved is written down first, so a stop in between can be undone."""
    from bridgeforge.probe.probe_group import _rig_folders_by_id

    rig = Path(rig)
    restore_rig(rig)
    compared = [m for m in group["members"] if m.get("variant")]
    if not compared:
        return
    mods, folders = rig / "mods", _rig_folders_by_id(rig / "mods")
    parked = [folder.name for m in compared for folder in folders.get(m["mod_id"], [])]
    taken = [str(mods / m["workspace"]) for m in compared if (mods / m["workspace"]).exists()]
    taken += [str(rig / PARKED / name) for name in parked if (rig / PARKED / name).exists()]
    if taken:
        raise LiveVariantError(f"{', '.join(taken)} already exists and is not a build this command staged; move it away or use another NAME")
    staged = {m["workspace"]: {"for": m["tested_for"], "mod_id": m["mod_id"], "name": m["variant"]} for m in compared}
    atomic_write_json(rig / STATE_FILE, {"staged": staged, "parked": parked})
    (rig / PARKED).mkdir(exist_ok=True)
    for name in parked:
        os.rename(mods / name, rig / PARKED / name)


# ---- never recorded ---------------------------------------------------------------------------------------------

def compared_builds(group: dict) -> dict[str, str]:
    """{mod id: NAME} of the builds a group compares."""
    return {m["mod_id"]: m["variant"] for m in group["members"] if m.get("variant")}


def refusal_for(builds: dict[str, str] | None) -> str | None:
    """Why a run of these compared builds is never recorded or accepted, or None when it compared nothing."""
    if not builds:
        return None
    named = ", ".join(f"{mod_id} ({name})" for mod_id, name in sorted(builds.items()))
    return (f"a comparison run of a named build ({named}) is never recorded, accepted or archived; to validate a build, make it the "
            "workspace's working copy and run its group without --variant")


# ---- the comparison ---------------------------------------------------------------------------------------------

def _outcome(row: dict) -> str:
    if row.get("error"):
        return f"ERROR {row['error']}"
    live = row.get("live") or {}
    if live.get("verdict") != "LIVE_DONE":
        return f"{live.get('verdict')} at {live.get('stage')}: {live.get('detail')}"
    return ", ".join(f"{mod_id} {verdict}" for mod_id, verdict in sorted((row.get("verdicts") or {}).items()))


def _gaps(row: dict) -> list[str]:
    """What a finished run did not cover, for the reader."""
    gaps = [] if row.get("covered", True) else ["the probe's content checks never ran"]
    if row.get("parity_unseen"):
        gaps.append("the check of loaded against shipped content never ran for " + ", ".join(row["parity_unseen"]))
    if not row.get("combat_seen", True):
        gaps.append("no combat round was logged")
    if row.get("rounds_missing"):
        gaps.append("combat rounds that never started: " + ", ".join(str(n) for n in row["rounds_missing"]))
    if row.get("undeployed"):
        gaps.append(f"{len(row['undeployed'])} planned hull(s) never deployed: " + ", ".join(row["undeployed"][:10]))
    if row.get("loadouts_missing"):
        gaps.append(f"{len(row['loadouts_missing'])} extra loadout(s) never fought: " + ", ".join(row["loadouts_missing"][:10]))
    return gaps


def _finished(row: dict) -> bool:
    return (row.get("live") or {}).get("verdict") == "LIVE_DONE" and not row.get("error") and bool(row.get("covered", True))


def comparison_facts(report: dict) -> dict:
    """What a comparison needs of a group report (probe_record.group_report), for the queue's row. Missing content is one line per id: the
    report's own line lists at most 40 ids and is cut, so two builds missing different ones read the same (review of 88.4)."""
    members = report["members"].values()
    lines = [line for v in members for line in [*(v.get("failures") or []), *(v.get("crashes") or [])] if not line.startswith("content-parity|")]
    parity = report.get("content_parity") or {}
    for entry in parity.values():
        for kind, ids in sorted((entry.get("missing") or {}).items()):
            lines += [f"content-parity|{kind}:{ident}|missing" for ident in ids]
            unlisted = (entry.get("missing_counts") or {}).get(kind, len(ids)) - len(ids)
            if unlisted > 0:
                lines.append(f"content-parity|{kind}, not listed by the probe|{unlisted} more missing; which ones is not known")
    undeployed = report.get("combat_undeployed", {})
    return {"findings": [*lines, *(report.get("unattributed") or [])], "accepted": [line for v in members for line in v.get("accepted") or []],
            "covered": bool(report.get("content_ids_ran", True)), "rounds_missing": list((report.get("combat_rounds") or {}).get("missing") or []),
            "undeployed": list((undeployed or {}).get("missing") or []), "combat_seen": undeployed is not None,
            "loadouts_missing": list(((undeployed or {}).get("loadouts") or {}).get("missing") or []),
            "parity_unseen": sorted(mod for mod, entry in parity.items() if entry.get("status") == "NOT_OBSERVED")}


def _key(finding: str) -> str:
    """What a finding is about: `check|subject`, or a crash line without its numbers."""
    return "|".join(finding.split("|")[:2]) if "|" in finding else re.sub(r"\d+", "#", finding)


def _by_key(row: dict) -> dict[str, list[str]]:
    """A run's findings by what they are about. The build's own rig folder reads as the workspace's, and a finding the owner accepted
    for the workspace is listed as such: it is still something this build does."""
    found: dict[str, set[str]] = {}
    own = [name for name in row.get("members") or [] if name.endswith(f"--{row['variant']}")]
    lines = [*(row.get("findings") or []), *(f"{line} (accepted for the workspace)" for line in row.get("accepted") or [])]
    for line in lines:
        text = line
        for name in own:
            text = text.replace(name, name[:-len(f"--{row['variant']}")])
        if len(line.split("|", 2)[-1]) >= CUT_AT:
            text += " [cut here; what follows is not compared]"
        found.setdefault(_key(text), set()).add(text)
    return {key: sorted(texts) for key, texts in found.items()}


def compare_rows(rows: list[dict]) -> dict:
    """How the builds' runs differ. Findings are compared only between runs that finished and ran the content checks: a run that crashed
    or stopped never reached the later ones, so a finding missing from it says nothing. A finding all of them have with another text
    (3 missing against 40) is `changed`, not the same."""
    finished = [r for r in rows if _finished(r)]
    found = {r["variant"]: _by_key(r) for r in finished}
    everywhere = set.intersection(*(set(f) for f in found.values())) if len(found) > 1 else set()
    changed = {key: {name: f[key] for name, f in found.items()} for key in sorted(everywhere)
               if len({tuple(f[key]) for f in found.values()}) > 1}
    builds = [{"variant": r["variant"], "test_id": r["test_id"], "outcome": _outcome(r), "finished": _finished(r), "gaps": _gaps(r),
               "not_in_every_run": [t for key, texts in sorted(found[r["variant"]].items()) if key not in everywhere for t in texts]
               if len(finished) > 1 and _finished(r) else None}
              for r in rows]
    return {"builds": builds, "changed": changed, "same_in_every_run": [t for key in sorted(everywhere - set(changed)) for t in found[finished[0]["variant"]][key]],
            "findings_compared": len(finished) > 1}


def comparison_lines(comparison: dict) -> list[str]:
    """The comparison for a person."""
    lines = []
    for build in comparison["builds"]:
        lines.append(f"  {build['variant']}: {build['outcome']} ({build['test_id']})")
        lines += [f"    not covered: {gap}" for gap in build["gaps"]]
        lines += [f"    not in every run: {finding}" for finding in build["not_in_every_run"] or []]
    if not comparison["findings_compared"]:
        return [*lines, "  fewer than two runs finished their checks, so their findings are not compared"]
    for key, texts in comparison["changed"].items():
        lines.append(f"  differs: {key}")
        lines += [f"    {name}: {text}" for name, found in texts.items() for text in found]
    return [*lines, *(f"  same in every run: {finding}" for finding in comparison["same_in_every_run"])]
