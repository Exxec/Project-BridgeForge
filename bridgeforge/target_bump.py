"""`target-bump`, `target` and `retarget`: a new game build in one run (ROADMAP-3 item 90, 2026-11-15).

`target-bump NEW_CORE` diffs the API against the current target's core, runs `target-impact` over the archive and the
queue (resumable: its checkpoint lives in `targets/<build>/impact/`), merges an optional `finding-stats` result into a
per-mod catalogue (the scratch script of the 0.98.5a move made permanent), records the registry entry and makes the new
build the target. `retarget` then moves every workspace the delta leaves CLEAN to the new build: `gameVersion`, `+bf.N`,
a revival-report section ending READY_FOR_LIVE_TEST and a MOD_CHANGELOG line (`workspace_tools.bump_version`). It
plans by default and writes only with `--apply`. CLEAN is not live proof, which is what that report status says.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

from . import corpus_coverage as cov
from .game_version import core_game_version
from .progress import report
from .safeio import atomic_write_bytes, atomic_write_json, atomic_write_text
from .targets import (KNOWN_MOD_GAME_VERSIONS, STATUSES, TargetError, build_dir, core_build, load_build, load_target, mod_game_versions,
                      record_build, registry, set_target, state_dir)

ACTIVE = ("BREAKS", "RELINK", "REVIEW")
UNREAD_VERDICT = "UNREADABLE"  # target_impact's: a jar could not be read, so nothing is known


def _mod_key(record: dict) -> str:
    """The name finding-stats uses: the workspace or archive folder (`Done/X/X`, `In operation/X/working` and one mod of a pack,
    `In operation/X/working/A` -> X)."""
    holder = Path(record["path"]).parent
    return holder.parent.name if holder.name == "working" else holder.name


def catalogue(impact: dict, stats: dict | None = None) -> list[dict]:
    by_name = {m["workspace"]: m for m in (stats or {}).get("mods", [])}
    rows = []
    for record in impact["records"]:
        scanned = by_name.get(_mod_key(record), {})
        rows.append({"mod": record["mod"], "id": record.get("id"), "version": record.get("version"), "path": record["path"],
                     "delta": record["verdict"], "fixers_only": record.get("fixers_only", False), "next": record.get("next", []),
                     "tier": scanned.get("bucket", "unscanned" if stats else "-"), "blocking": scanned.get("blocking", []),
                     "touches": record.get("touches", {"classes": [], "members": []}), "resolved_on_new": record.get("resolved_on_new", []),
                     "leads": [d["detail"] for d in record.get("data", []) if d["kind"] == "vanilla-now-provides"]})
    return rows


def render_catalogue(build: str, previous: str | None, rows: list[dict], scanned: bool) -> str:
    deltas, tiers = Counter(r["delta"] for r in rows), Counter(r["tier"] for r in rows)
    blockers = Counter(b for r in rows for b in r["blocking"])
    fixable = [r["mod"] for r in rows if r["delta"] in ACTIVE and r["fixers_only"]]
    lines = [f"# Catalogue: {len(rows)} mods against {build}", "",
             f"Version delta from {previous or 'the previous target'} (`target-impact`)"
             + (", plus the full scan on the new core (`finding-stats --scan`)." if scanned else "; no full scan merged."),
             "Nothing here is live-tested on the new build.", "", "## Version delta", "",
             ", ".join(f"{k} {deltas.get(k, 0)}" for k in (*ACTIVE, "CLEAN", *([UNREAD_VERDICT] if deltas.get(UNREAD_VERDICT) else [])))
             + (" (a jar could not be read: neither clean nor broken)" if deltas.get(UNREAD_VERDICT) else ""), "",
             f"Gated fixers alone clear {len(fixable)} of {sum(deltas.get(k, 0) for k in ACTIVE)} affected mods."]
    if scanned:
        lines += ["", "## Hardest remaining work per mod (full scan)", "", "| Tier | Mods |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in tiers.most_common()]
        lines += ["", "## Most common blockers", "", "| Finding | Mods |", "|---|---|"]
        lines += [f"| `{k}` | {v} |" for k, v in blockers.most_common(20)]
    lines += ["", "## Affected mods", ""]
    for r in rows:
        if r["delta"] in (*ACTIVE, UNREAD_VERDICT):
            lines.append(f"### {r['mod']}: {r['delta']}" + (" (gated fixers alone clear it)" if r["fixers_only"] else ""))
            lines += [f"- {step}" for step in r["next"]] + [""]
    risky = sorted((r for r in rows if r["delta"] == "CLEAN" and r["touches"]["classes"]),
                   key=lambda r: (-len(r["touches"]["members"]), -len(r["touches"]["classes"]), r["mod"]))
    lines += ["## Live-test order for CLEAN mods", "",
              f"{len(risky)} CLEAN mods use API classes the new build changed; test these first. Members are calls to a name whose "
              "overloads or fields changed in that class.", "", "| Mod | Changed members used | Changed classes used |", "|---|---|---|"]
    lines += [f"| {r['mod']} | {len(r['touches']['members'])}: {', '.join(m.rsplit('.', 2)[-2] + '.' + m.rsplit('.', 1)[-1] for m in r['touches']['members'][:3])}"
              f"{' ...' if len(r['touches']['members']) > 3 else ''} | {len(r['touches']['classes'])} |" for r in risky[:60]]
    gained = [r for r in rows if r["resolved_on_new"]]
    leads = [r for r in rows if r["leads"]]
    if gained or leads:
        lines += ["", "## What the new build gives back", ""]
        lines += [f"- {r['mod']}: links on the new build where it failed on the old: {', '.join(r['resolved_on_new'][:4])}" for r in gained]
        lines += [f"- {r['mod']}: vanilla now has a method like its own helper (retire a workaround?): {'; '.join(r['leads'][:3])}" for r in leads]
    lines += ["", "## All mods", "", "| Mod | Delta | Tier | Blocking findings |", "|---|---|---|---|"]
    lines += [f"| {r['mod']} | {r['delta']} | {r['tier']} | {', '.join(r['blocking'][:4])}{' ...' if len(r['blocking']) > 4 else ''} |" for r in rows]
    return "\n".join(lines) + "\n"


def bump(new_core: Path, roots: list[Path], state: Path, *, old_core: Path | None = None, stats: dict | None = None,
         make_target: bool = True, restart: bool = False, progress=None,
         max_unread_share: float = cov.DEFAULT_MAX_UNREAD_SHARE) -> dict:
    """When target-impact could not read more than `max_unread_share` of the mods (ROADMAP-3 104.1), everything is still
    written but the new build is not made the target and the impact checkpoint is kept: the catalogue misses those mods, and
    a target already moved would make `target-bump` refuse the same build again. Fix them and run it again; the mods already
    checked come from the checkpoint."""
    from .api_diff import diff_api_jars
    from .target_impact import CHECKPOINT_NAME, render, target_impact

    previous_target = load_target(state)
    if old_core is None:
        if not previous_target:
            raise TargetError("no current target to diff against; pass --from OLD_CORE.")
        old_core = Path(previous_target["core"])
    previous, build = core_build(old_core), core_build(new_core)
    if previous == build:
        raise TargetError(f"{new_core} is the same build as the old core ({build}).")
    record_build(state, old_core)
    out = build_dir(state, build)
    api = diff_api_jars(old_core, new_core)
    atomic_write_json(out / "api-diff.json", api, indent=2, ensure_ascii=False)
    migration = None
    try:  # item 91: how vanilla moved its own calls; needs both cores' starfarer.api.zip
        from .vanilla_migration import VanillaMigrationError, render as render_migration, vanilla_migration

        migration = vanilla_migration(old_core, new_core, api)
        atomic_write_json(out / "VANILLA_MIGRATION.json", migration, indent=2, ensure_ascii=False)
        atomic_write_text(out / "VANILLA_MIGRATION.md", render_migration(migration))
    except VanillaMigrationError:
        pass
    checkpoint = out / "impact" / CHECKPOINT_NAME
    if restart and checkpoint.is_file():
        checkpoint.unlink()
    impact = target_impact(roots, old_core, new_core, checkpoint=checkpoint, progress=progress)
    atomic_write_json(out / "impact" / "TARGET_IMPACT.json", impact, indent=2, ensure_ascii=False)
    atomic_write_text(out / "impact" / "TARGET_IMPACT.md", render(impact))
    low_coverage = cov.exceeded(impact["coverage"], max_unread_share)
    if checkpoint.is_file() and not low_coverage:
        checkpoint.unlink()
    rows = catalogue(impact, stats)
    atomic_write_json(out / "CATALOGUE.json", rows, indent=2, ensure_ascii=False)
    atomic_write_text(out / "CATALOGUE.md", render_catalogue(build, previous, rows, stats is not None))
    entry = record_build(state, new_core, previous=previous)
    if make_target and not low_coverage:
        set_target(state, new_core)
    return {"build": build, "previous": previous, "folder": str(out), "verdicts": impact["verdicts"],
            "target_set": make_target and not low_coverage, "coverage": impact["coverage"],
            "api": {**api.get("summary", {}), "parameters_renamed": len(api.get("parameters_renamed", []))}, "status": entry["status"],
            "fixer_rules_vs_vanilla": migration["rule_verdicts"] if migration else None}


def impact_build(impact: dict) -> tuple[str | None, bool]:
    """(the build the impact's new core was, whether the impact says so itself). One from before 106.3 names only the core's
    path, and its build is read from the core as it is now."""
    recorded = impact.get("new_core_build")
    if recorded:
        return recorded, True
    return (core_game_version(Path(impact["new_core"])) if impact.get("new_core") else None), False


def _same_build(impact: dict, build: str) -> None:
    """Refuse an impact made against another build: its CLEAN says nothing about this one (106.3 area 7: RC9's impact retargeted
    to RC10)."""
    found, _recorded = impact_build(impact)
    if found == build:
        return
    raise TargetError(f"this target-impact was made against {found or 'a core whose build is not recorded and cannot be read now'}, "
                      f"not {build}; run `bridgeforge target-impact OLD_CORE CORE_OF_{build} --write DIR` and pass its TARGET_IMPACT.json with --impact.")


def _other_start(impact: dict, declared: object) -> str | None:
    """Why a workspace's own build is not the one the impact compared from, else None. CLEAN from RC9 to RC10 says nothing about a
    mod still on RC8 (review of 106.3 area 7). An impact from before 106.3 has its old core read now; one it cannot read is no pass."""
    old = impact.get("old_core_build") or (core_game_version(Path(impact["old_core"])) if impact.get("old_core") else None)
    if not old:
        return "the impact does not say which build it compared from, and its old core cannot be read now: run target-impact again"
    if isinstance(declared, str) and declared in mod_game_versions(old):
        return None
    named = declared if isinstance(declared, str) and declared else "no gameVersion"
    return f"the workspace declares {named}, the impact compared from {old}: run target-impact from the workspace's own build"


def _release_only(impact: dict, declared: object) -> dict:
    """A note for a workspace that names a release without its RC: `0.98.5a` is RC7, RC9 and RC10. `0.98a` is only RC8."""
    if not isinstance(declared, str) or "-RC" in declared or any(declared in names for names in KNOWN_MOD_GAME_VERSIONS.values()):
        return {}
    return {"assumed": f"it declares only {declared}: taken for {impact.get('old_core_build') or 'the build the impact compared from'}"}


def _changed_since_impact(record: dict, folder: Path) -> bool:
    """Whether the mod's files are no longer the ones checked; an unreadable file counts as changed."""
    from .target_impact_inputs import mod_inputs

    return "mod_files" in record and (record["mod_files"] is None or mod_inputs(folder, []) != record["mod_files"])


FILES_NOT_RECORDED = "this impact does not record the mod's files: a change made since it ran would not be seen"


def retarget_plan(impact: dict, build: str) -> list[dict]:
    """One row per mod: a CLEAN workspace not yet on `build` is `retarget`; everything else says why it is skipped. An impact made
    against another build is refused."""
    from .scan.scanner import _load_lenient_json_file

    _same_build(impact, build)
    rows = []
    for record in impact["records"]:
        folder = Path(record["path"])
        if folder.parent.name == "working":  # it was called an archive (106.3)
            rows.append({"mod": record["mod"], "action": "skip", "why": "one mod of a pack in a workspace: retarget takes a workspace with one mod, "
                         "so set its gameVersion by hand", "reason": PACK_MEMBER})
            continue
        if folder.name != "working":
            rows.append({"mod": record["mod"], "action": "skip", "why": "not a workspace (archives move with `archive --refresh`)",
                         "reason": NOT_WORKSPACE})
            continue
        if record["verdict"] != "CLEAN":
            rows.append({"mod": record["mod"], "action": "skip", "why": f"{record['verdict']}: fix first (target-impact steps)",
                         "reason": NOT_CLEAN})
            continue
        info = _load_lenient_json_file(folder / "mod_info.json")
        declared = info.get("gameVersion") if isinstance(info, dict) else None
        if declared == build:
            rows.append({"mod": record["mod"], "action": "skip", "why": f"already {build}", "reason": ALREADY_ON_BUILD})
            continue
        elsewhere = _other_start(impact, declared)
        if elsewhere:
            rows.append({"mod": record["mod"], "action": "skip", "why": elsewhere, "reason": OTHER_START})
            continue
        if _changed_since_impact(record, folder):
            rows.append({"mod": record["mod"], "action": "skip", "why": "changed since target-impact checked it: run target-impact again",
                         "reason": CHANGED_SINCE})
            continue
        rows.append({"mod": record["mod"], "action": "retarget", "workspace": str(folder.parent), "from": declared,
                     **_release_only(impact, declared),
                     **({} if "mod_files" in record else {"note": FILES_NOT_RECORDED})})
    return rows


# retarget's own skips (ROADMAP-3 104.1): each is by rule except a retarget that failed.
NOT_WORKSPACE = cov.Reason("an archive, not a workspace (archives move with archive --refresh)", cov.BY_RULE)
PACK_MEMBER = cov.Reason("one mod of a pack in a workspace (its gameVersion is set by hand)", cov.BY_RULE)
NOT_CLEAN = cov.Reason("not CLEAN on the new build (fix first)", cov.BY_RULE)
CHANGED_SINCE = cov.Reason("changed since target-impact checked it", cov.BY_RULE)
OTHER_START = cov.Reason("on another build than the one the impact compared from", cov.BY_RULE)
ALREADY_ON_BUILD = cov.Reason("already on the target build", cov.BY_RULE)
RETARGET_FAILED = cov.Reason("retarget failed", cov.UNREAD)


def retarget_coverage(rows: list[dict]) -> dict:
    """The rows retarget acted on (or plans to) are read; the rest are skipped with their reason."""
    skips = []
    for row in rows:
        if row["action"] == "failed":
            skips.append(RETARGET_FAILED)
        elif row["action"] == "skip":
            skips.append(row["reason"])
    return cov.tally(len(rows) - len(skips), skips)


LISTED_CHANGES = 5  # changed files a retarget note names; the rest are counted


def _file_digests(folder: Path) -> dict[str, str]:
    """{path: SHA-256} of the files `archive` would ship from `folder` (`copy_drift._collect`: no reports, sources or build
    folders), so a workspace and its archive are compared on the same files."""
    from .copy_drift import _collect

    found = {}
    for relative, path in _collect(folder).items():
        with path.open("rb") as handle:
            found[relative] = hashlib.file_digest(handle, "sha256").hexdigest()
    return found


def _archive_of(workspace: Path, done_root: Path) -> Path | None:
    """The mod's archive: the folder of the workspace's name, else the one whose shipped mod has its id (a workspace may be named
    otherwise than its archive, and "no archive" then carried a baseline over changed files; 106.3 area 7)."""
    from .mod_files import read_mod_info
    from .target_impact import _mod_folders

    if (done_root / workspace.name).is_dir():
        return done_root / workspace.name
    mod_id = (read_mod_info(workspace / "working") or {}).get("id")
    if not mod_id or not done_root.is_dir():
        return None
    named = [folder for folder in sorted(done_root.iterdir()) if folder.is_dir() and not folder.name.startswith("_")]
    return next((folder for folder in named if any((read_mod_info(mod) or {}).get("id") == mod_id for mod in _mod_folders(folder))), None)


def changed_since_archive(workspace: Path, done_root: Path | None) -> list[str] | None:
    """Files of `workspace/working` that differ from the mod's last archive, `<done_root>/<workspace name>` or, when no archive has
    that name, the one holding the mod's id (ROADMAP-3 98.10; 106.3): added, removed or changed. None when there is no such archive, or it holds no shipped mod folder to compare with.

    Neutrino Corporation and Station Augments were restored from Done/, their jars hand-ported to RC9, and then retargeted:
    `target-impact` found nothing left to change, and the record said it found no change at all."""
    from .workspace_tools import _shipped_folder

    archive = _archive_of(Path(workspace), Path(done_root)) if done_root is not None else None
    if archive is None:
        return None
    try:
        shipped = _shipped_folder(archive)
    except ValueError:
        return None
    mine, archived = _file_digests(Path(workspace) / "working"), _file_digests(shipped)
    return sorted(path for path in set(mine) | set(archived) if mine.get(path) != archived.get(path))


def retarget_note(old: str | None, build: str, changed: list[str] | None) -> str:
    """The revival-report and MOD_CHANGELOG line of a retarget: what `target-impact` found, and what had already changed."""
    head, tail = f"Retargeted to Starsector {build} (gameVersion {old} -> {build}): ", f" Not yet live-tested on {build}."
    if changed:
        shown = ", ".join(f"`{path}`" for path in changed[:LISTED_CHANGES])
        more = f" and {len(changed) - LISTED_CHANGES} more" if len(changed) > LISTED_CHANGES else ""
        return head + (f"{len(changed)} file(s) differ from the last archive ({shown}{more}), changed before this retarget; "
                       "`target-impact` found nothing left to change." + tail)
    if changed is None:
        return head + ("`target-impact` found no API, linkage or data change affecting this mod (no archive with a mod folder to "
                       "compare it with)." + tail)
    return head + "`target-impact` found no API, linkage or data change affecting this mod." + tail


def apply_retarget(row: dict, build: str, *, changelog: Path | None = None, done_root: Path | None = None) -> dict:
    """Retarget one planned workspace. `done_root` (the CLI passes `<data root>/Done`) is where its last archive is looked up,
    so the record names the files changed since then rather than claiming nothing changed (98.10)."""
    from .baseline_audit import audit_workspace
    from .fixers.mod_info import _fix_mod_info_game_version_inexact
    from .workspace_tools import bump_version

    working = Path(row["workspace"]) / "working"
    before = audit_workspace(Path(row["workspace"]))
    changed = changed_since_archive(Path(row["workspace"]), done_root)  # before mod_info.json is rewritten below
    change = _fix_mod_info_game_version_inexact(working, {"target_game_version": build})[0]
    atomic_write_bytes(change.path, change.after)
    note = retarget_note(row["from"], build, changed)
    try:
        result = bump_version(Path(row["workspace"]), note, changelog=changelog)
    except Exception:
        # Undo the gameVersion: a half-done retarget reads as "already <build>" to the next plan, so its version bump, report
        # section and changelog line would never happen (review 2026-11-17). bump_version writes mod_info.json first, so the
        # original bytes undo that write too.
        atomic_write_bytes(change.path, change.before)
        raise
    result["baseline_carried"] = _carry_baseline(working, before, build, changed)
    result["changed_since_archive"] = changed
    return result


def _carry_baseline(working: Path, before: dict, build: str, changed: list[str] | None = None) -> bool:
    """Keep accepted findings valid across a retarget (ROADMAP-3 item 95.10). A retarget changes only mod_info.json
    (gameVersion and the `+bf.N` version), so a baseline current before it is re-stamped at the new version, recording where
    it was carried from; each key keeps its own reason. A finding whose evidence the new build changes has a new key, so it
    still comes back for a ruling. A baseline already stale before the retarget stays the owner's to re-justify.

    Nor is a baseline carried when files changed since the last archive (98.10): its acceptances may have been given for the
    files before a hand port, and its version stamp cannot tell (review of 98.10). It goes stale, for `baseline-accept`."""
    if before["status"] != "OK" or not before.get("baseline") or changed:
        return False
    from .baseline_audit import stamp_baseline

    stamp_baseline(Path(before["baseline"]), working, carried={
        "from": before["current_version"], "why": f"retarget to {build} changed only mod_info.json (gameVersion and version)"})
    return True


def add_parser(subcommands) -> None:
    target = subcommands.add_parser("target", help="show, set or export the current target game build (bridgeforge-state/target.json); "
                                                   "`--vanilla-core @target` on any command resolves to its core")
    actions = target.add_subparsers(dest="target_action", required=True)
    actions.add_parser("show", help="the current target and every recorded build")
    set_cmd = actions.add_parser("set", help="make CORE the target (records its build entry)")
    set_cmd.add_argument("core", type=Path, help="a starsector-core folder")
    set_cmd.add_argument("--status", choices=STATUSES, help="registry status (default: keep, else OBSERVED)")
    export = actions.add_parser("export", help="write game-builds.json (the registry the sister repos pin by hash)")
    export.add_argument("--to", type=Path, required=True, help="file to write")

    bump_cmd = subcommands.add_parser("target-bump", help="move to a new game build in one run: api-diff, target-impact, catalogue, "
                                                          "registry entry, then make it the target (resumable)")
    bump_cmd.add_argument("new_core", type=Path, help="starsector-core of the new build")
    bump_cmd.add_argument("roots", type=Path, nargs="*", help="default <repo>/Done and <repo>/In operation")
    bump_cmd.add_argument("--from", dest="old_core", type=Path, help="old core (default: the current target)")
    bump_cmd.add_argument("--stats", type=Path, help="a FINDING_STATS.json from `finding-stats ... --scan --vanilla-core NEW_CORE` to merge")
    bump_cmd.add_argument("--no-set", action="store_true", help="record the build but keep the current target")
    bump_cmd.add_argument("--restart", action="store_true", help="ignore an interrupted run's checkpoint")
    bump_cmd.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
    cov.add_argument(bump_cmd)

    retarget = subcommands.add_parser("retarget", help="move every workspace the version delta leaves CLEAN to the target build "
                                                       "(gameVersion, +bf.N, report, mod changelog); plans unless --apply")
    retarget.add_argument("--impact", type=Path, help="TARGET_IMPACT.json (default: the target build's, from target-bump)")
    retarget.add_argument("--build", help="the build to retarget to, e.g. 0.98.5a-RC10 (default: the target's, from target.json); "
                          "revalidate-plan names its own")
    retarget.add_argument("--apply", action="store_true", help="write the changes")
    retarget.add_argument("--json", action="store_true")


def _run_target(args, state: Path) -> int:
    if args.target_action == "set":
        if args.status == "QUALIFIED" and (load_build(state, core_build(args.core)) or {}).get("status") != "QUALIFIED":
            raise TargetError("QUALIFIED is what `bridgeforge requalify BUILD --promote` sets, from the evidence (ROADMAP-3 115.2).")
        print(json.dumps(set_target(state, args.core, status=args.status), indent=2))
    elif args.target_action == "export":
        atomic_write_json(args.to, registry(state), indent=2)
        print(f"Written: {args.to}", file=sys.stderr)
    else:
        shown = registry(state)
        # The build the core itself reports, beside the registry entry: a folder named Starsector-0.98.5a-RC3 held RC7 on
        # Test1, and CLAUDE.md named the build by folder (ROADMAP-3 items 92.9/92.38, 2026-11-16).
        from .targets import load_target
        target = load_target(state)
        if isinstance(target, dict) and target.get("core"):
            from .game_version import core_game_version
            reported = core_game_version(Path(target["core"]))
            shown["target_core_reports"] = reported  # the version string only; the local path stays local
            if reported and target.get("build") and reported != target["build"]:
                shown["warning"] = (f"the target core now reports {reported}, the registry says {target['build']}: "
                                    "`bridgeforge target set` it again")
        print(json.dumps(shown, indent=2))
    return 0


def _run_bump(args, state: Path) -> int:
    from .substitutes import REPO_ROOT

    stats = json.loads(args.stats.read_text(encoding="utf-8")) if args.stats else None

    def progress(done: int, total: int, label: str, record: dict, seconds: float | None) -> None:
        report(done, total, label, record["verdict"], seconds)

    result = bump(args.new_core, args.roots or [REPO_ROOT / "Done", REPO_ROOT / "In operation"], state, old_core=args.old_core,
                  stats=stats, make_target=not args.no_set, restart=args.restart, progress=None if args.quiet else progress,
                  max_unread_share=cov.limit(args))
    print(json.dumps(result, indent=2))
    code = cov.finish(result["coverage"], cov.limit(args))
    if code:
        print(("Not made the target: " if not args.no_set else "")
              + f"the catalogue misses the mods target-impact could not read. Fix them and run target-bump again (its checkpoint "
              f"keeps the mods already checked). Written: {result['folder']}", file=sys.stderr)
        return code
    print(f"Catalogue: {Path(result['folder']) / 'CATALOGUE.md'}. Next: `bridgeforge retarget` (plan), then --apply. "
          f"Then `bridgeforge maintenance run --event game-version --key {result['build']}`: every archive and the test evidence against it.", file=sys.stderr)
    return 0


def _run_retarget(args, state: Path) -> int:
    from .fixers.common import FixerError

    # --build: the build a caller's plan names (revalidate-plan, owner 2026-12-19), so target.json is not needed to apply it.
    build = (getattr(args, "build", None) or "").strip()
    target = {"build": build} if build else load_target(state)
    if not target:
        raise TargetError("no target set; run `bridgeforge target set CORE` or `target-bump`, or pass --build.")
    path = args.impact or build_dir(state, target["build"]) / "impact" / "TARGET_IMPACT.json"
    if not path.is_file():
        raise TargetError(f"{path} not found; run `bridgeforge target-bump` first or pass --impact.")
    impact = json.loads(path.read_text(encoding="utf-8"))
    rows = retarget_plan(impact, target["build"])
    todo = [r for r in rows if r["action"] == "retarget"]
    if args.apply:
        from .paths import data_root

        for index, row in enumerate(todo, 1):
            started = time.monotonic()
            try:
                row["result"] = apply_retarget(row, target["build"], done_root=data_root() / "Done")
            except (ValueError, OSError, FixerError) as exc:
                row["action"], row["why"] = "failed", str(exc)
            # The item's own time: None would print "(from checkpoint)", and retarget keeps no checkpoint (100.1).
            report(index, len(todo), row["mod"], row.get("result", {}).get("new") or row["why"], time.monotonic() - started)
    coverage = retarget_coverage(rows)
    for row in rows:
        row.pop("reason", None)  # the JSON keeps `why`; the Reason is the tally's
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            print(f"{r['action']:9} {r['mod']}" + (f"  ({r['why']})" if r.get("why") else f"  {r.get('from')} -> {target['build']}")
                  + (f"  [{r['assumed']}]" if r.get("assumed") else ""))
        unrecorded = sum(1 for r in todo if r.get("note"))
        if unrecorded:
            print(f"{unrecorded} of them: {FILES_NOT_RECORDED}. Run target-impact again to be sure.")
        print(f"{len(todo)} to retarget to {target['build']}" + ("" if args.apply else "; nothing written (pass --apply)."))
    # The impact this plan comes from: a TARGET_IMPACT.json written before 104.1 has no coverage.
    impact_coverage = impact.get("coverage")
    print("target-impact " + (cov.line(impact_coverage) if impact_coverage else "coverage: not recorded (TARGET_IMPACT.json "
                              "predates ROADMAP-3 104.1)"), file=sys.stderr)
    # Its only could-not-read skip is a failed retarget, which already exits 1 (review 2026-12-19): the line reports, no share.
    print(cov.line(coverage), file=sys.stderr)
    return 1 if any(r["action"] == "failed" for r in rows) else 0


def run_cli(args: argparse.Namespace) -> int:
    from .fixers.common import FixerError

    state = state_dir()
    try:
        if args.command == "target":
            return _run_target(args, state)
        if args.command == "target-bump":
            return _run_bump(args, state)
        return _run_retarget(args, state)
    except (TargetError, FixerError, OSError, json.JSONDecodeError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
