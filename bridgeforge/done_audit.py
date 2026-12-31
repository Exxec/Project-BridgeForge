"""`bridgeforge done-audit`: re-scan every archived revival in Done/ (owner request 2026-10-04).

Two crashes in the owner's game that day came from Done/: RogueSynth's hull mod tooltip (NoSuchMethodError on
TooltipMakerAPI.addImageWithText(F)V, already relinked in the queue but never re-archived: Done/ held +bf.1 while the
working copy was +bf.2, as for Arkgneisis, Megastructures Tab and Slightly Better Tech Mining), and DNEEP's load
(an unguarded getStarSystem(name) that no check saw). Per archived mod this reports:

- STALE: the queue workspace's shipped files differ from the archived copy (a fix that never reached Done/).
- crash-class findings in the archived copy, scanned with the vanilla core and the queue's provider sources, that
  the mod's baseline does not accept: the ids in CRASH_CLASS, every MANUAL / UNKNOWN finding and every REVIEW finding of high
  or critical severity. A hand-kept list alone called a mod CLEAN whose class lacks a method the game calls
  (`jar-interface-method-missing`; review 106.3 area 7, 2026-12-29). The other unaccepted findings are counted beside the status.
- NO_CORE instead of CLEAN when no core was given: the checks against the game did not run, so nothing found is not clean.

Read-only. Writes Done/DONE_AUDIT.json and .md; progress per mod and a checkpoint (DONE_AUDIT.partial.jsonl).

With `all_findings` (`--all-findings`, ROADMAP-3 98.19) each record also lists every finding the scan gave, accepted ones
marked, so `findings-diff` can compare any check between two checkouts; the result and the checkpoint name the code that
ran (`code_identity`), so a resumed run under other code starts over.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import corpus_coverage as cov
from .file_hash import tree_state
from .progress import Checkpoint, report
from .report_status import closed_archive_status
from .targets import core_identity
from bridgeforge.zipsafe import entry_sha256, read_limited

CRASH_CLASS = frozenset({
    "jar-linkage-unresolved", "campaign-lookup-dereferenced-unguarded", "loose-script-compile-error",
    "nexerelin-corvus-mode-import", "json-missing-comma", "content-reference-unresolved", "builtin-wing-is-hullmod",
    "hard-coded-campaign-system-reference", "hard-coded-campaign-entity-reference", "personality-id-unknown",
    "spawned-ship-captain-personality-risk", "removed-api-call", "procgen-call-argument-suspect", "settings-key-missing", "faction-known-tag-unmatched",
    "rule-command-not-provided",  # a Fatal at load (RC8-71); REVIEW when a known provider is undeclared, so not MANUAL
})
GRAVE = frozenset({"critical", "high"})
NO_CORE = "NO_CORE"  # nothing found, but no core was given to check against
# Compatibility risks (owner question 2026-10-04, AoTD): reported per archive, not counted as findings.
COMPAT_CLASS = frozenset({"industry-plugin-override", "new-game-plugin-override", "temporary-market-fleet-source"})
RESULT_JSON, RESULT_MD, CHECKPOINT = "DONE_AUDIT.json", "DONE_AUDIT.md", "DONE_AUDIT.partial.jsonl"
# ROADMAP-3 104.1: the statuses of an archive done-audit did not scan, and why. Every other status was scanned.
FOLDER_ERROR = cov.Reason("folder could not be opened (ERROR)", cov.UNREAD)
NO_SINGLE_ROOT = cov.Reason("no single mod folder (no mod_info.json, or more than one)", cov.UNREAD)
SKIP_REASONS = {"NO_MOD_ROOT": NO_SINGLE_ROOT, "ERROR": FOLDER_ERROR}


def coverage(records: list[dict], underscore_folders: int = 0) -> dict:
    """The run's coverage tally: a closed archive is skipped by rule, NO_MOD_ROOT and ERROR could not be read."""
    skips = [cov.UNDERSCORE] * underscore_folders
    read = 0
    for record in records:
        if record.get("closed"):
            skips.append(cov.CLOSED)
        elif record["status"] in SKIP_REASONS:
            skips.append(SKIP_REASONS[record["status"]])
        else:
            read += 1
    return cov.tally(read, skips)


def archived_root(folder: Path) -> Path | None:
    """The mod folder inside Done/<Mod>/ (beside original/ and workspace/, as `archive` writes it), or Done/<Mod>/ itself when
    mod_info.json sits at its top (a flat folder: 188 of 354 in the owner's Done/, 2026-12-18, ROADMAP-3 100.19). None when
    there is no mod_info.json, or more than one candidate (a top-level one and a nested one, or two nested)."""
    candidates = [p for p in sorted(Path(folder).iterdir()) if p.is_dir() and p.name not in ("original", "workspace")
                  and (p / "mod_info.json").is_file()]
    if (Path(folder) / "mod_info.json").is_file():
        candidates.append(Path(folder))
    return candidates[0] if len(candidates) == 1 else None


def _casefold_hash(root: Path) -> str:
    """shipped_hash with paths compared as Windows (and RC8 on Windows) resolves them: case-insensitively. Faction
    Relationships Uniquified's queue copy keeps `Data/campaign/rules.csv`, its archive `data/...`: the same file, not
    a stale archive (2026-10-04)."""
    import hashlib

    from bridgeforge.live.live_trust import _sha256, shipped_files

    digest = hashlib.sha256()
    for relative, path in sorted(shipped_files(root).items(), key=lambda kv: kv[0].casefold()):
        digest.update(f"{relative.casefold()}\0{_sha256(path)}\n".encode("utf-8"))
    return digest.hexdigest()


def packaging_problems(folder: Path, root: Path) -> list[str]:
    """The archive's zips against its mod folder (owner question 2026-10-04): the mod's zip (named
    <folder>-<version>.zip by `archive`; backups and other zips are not judged) must exist, hold no entry twice
    (Faction Relationships Uniquified's held Data/ and data/), name the version its mod_info.json declares (Zorg18's
    first V18+bf.5 zip still said V18+bf.7 inside), and hold the same files as the folder."""
    import zipfile

    from bridgeforge.live.live_trust import _mod_info, _sha256, shipped_files

    from .archive import _version_text

    problems = []
    # A {"major", "minor", "patch"} version is named as text (Anex Weapons 0.2.4), as `archive` names the zip.
    version = _version_text(_mod_info(root).get("version"))
    zips = sorted(p for p in Path(folder).glob("*.zip") if "backup" not in p.name.lower())
    if not zips:
        return ["no zip beside the mod folder"]
    expected = f"{folder.name}-{version}".replace(" ", "_")
    main = [z for z in zips if z.stem.replace(" ", "_") == expected]
    if not main:
        return [f"no zip named for mod_info version {version!r} (found: {', '.join(z.name for z in zips)})"]
    folder_files = {k.casefold(): _sha256(v) for k, v in shipped_files(root).items()}
    with zipfile.ZipFile(main[0]) as archive:
        names = [i.filename for i in archive.infolist() if not i.is_dir()]
        prefix = root.name + "/"
        inside = [n for n in names if n.startswith(prefix)]
        seen: dict[str, int] = {}
        for name in inside:
            seen[name.casefold()] = seen.get(name.casefold(), 0) + 1
        twice = sorted(n for n, c in seen.items() if c > 1)
        if twice:
            problems.append(f"{len(twice)} entr{'y' if len(twice) == 1 else 'ies'} twice (case-insensitive): {', '.join(twice[:3])}")
        info = read_limited(archive, prefix + "mod_info.json").decode("utf-8-sig", "replace") if prefix + "mod_info.json" in names else ""
        from bridgeforge.scan.scanner import _parse_json

        try:
            zipped_version = _version_text((_parse_json(info)[0] or {}).get("version")) if info else ""
        except ValueError:
            zipped_version = ""
        if version and zipped_version != version:
            problems.append(f"the zip's mod_info.json declares {zipped_version or 'no version'!r}, not {version!r}")
        zipped = {n[len(prefix):].casefold(): entry_sha256(archive, n) for n in inside}
    missing = sorted(set(folder_files) - set(zipped))
    extra = sorted(set(zipped) - set(folder_files))
    differ = sorted(k for k in set(folder_files) & set(zipped) if folder_files[k] != zipped[k])
    if missing or differ:
        problems.append(f"zip differs from the folder: {len(missing)} missing, {len(differ)} changed"
                        + (f" (e.g. {(missing + differ)[0]})" if missing or differ else ""))
    if extra:
        problems.append(f"zip has {len(extra)} file(s) the folder does not ship (e.g. {extra[0]})")
    return problems


def _packaging(folder: Path, root: Path) -> list[str]:
    """`packaging_problems`, with a broken zip as one of them: it ended the audit of every archive after it (106.3 B16)."""
    import zipfile
    import zlib

    try:
        return packaging_problems(folder, root)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
        return [f"the mod's zip cannot be read as a zip: {exc}"]


def code_identity() -> dict:
    """{"checkout", "head"}: the source tree this code was imported from and its git HEAD (None outside git)."""
    import subprocess

    from .paths import checkout_root

    root = checkout_root()
    try:
        done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=30, check=False)
        head = done.stdout.strip() if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        head = None
    return {"checkout": str(root), "head": head}


def audit_one(folder: Path, queue: Path, vanilla_core: Path | None, provider_roots: list[Path], all_findings: bool = False) -> dict:
    try:
        return _audit_one(folder, queue, vanilla_core, provider_roots, all_findings)
    except OSError as exc:  # a folder another process holds open (Windows 'Access is denied'): report, go on
        return {"mod": folder.name, "status": "ERROR", "stale": None, "findings": [], "error": str(exc)[:300]}


def _archive_state(folder: Path, queue: Path) -> str:
    return tree_state(folder, queue / folder.name / "working", queue / folder.name / "reports")


def _audit_with_state(folder: Path, queue: Path, *rest) -> dict:
    """`audit_one` with the state of what it read, taken before it: an archive or workspace changed after that is audited again by a
    resumed run (106.3 B10). Read here, not for every folder first, which walked all of Done/ before the first progress line."""
    state = _archive_state(folder, queue)
    archive_state = tree_state(folder)  # kept in the result, for `requalify`: are these still the files that were scanned?
    return {**audit_one(folder, queue, *rest), "state": state, "archive_state": archive_state}


def _is_hit(data: dict) -> bool:
    """Whether an unaccepted finding keeps an archive from CLEAN. What the owner accepted for every mod is no hit by its severity, and
    nothing is one that the scan itself calls SAFE: a lookup the mod null-checks survives a missing system (104.71)."""
    from .standing_acceptance import accepts

    if data["classification"] == "SAFE":
        return False
    if data["id"] in CRASH_CLASS or data["classification"] in ("MANUAL", "UNKNOWN"):
        return True
    return data["classification"] == "REVIEW" and data["severity"] in GRAVE and not accepts(data)


def _status(stale: bool | None, packaging: list, hits: list, behind: str | None, vanilla_core: Path | None) -> str:
    if stale:
        return "STALE"
    if packaging:
        return "PACKAGING"
    if hits:
        return "FINDINGS"
    return "STATUS_BEHIND" if behind else "CLEAN" if vanilla_core is not None else NO_CORE


def _audit_one(folder: Path, queue: Path, vanilla_core: Path | None, provider_roots: list[Path], all_findings: bool = False) -> dict:
    from .baseline import is_accepted, mod_baseline_keys
    from bridgeforge.scan.scanner import scan_mod

    root = archived_root(folder)
    if root is None:
        return {"mod": folder.name, "status": "NO_MOD_ROOT", "stale": None, "findings": []}
    working = Path(queue) / folder.name / "working"
    stale = None
    if working.is_dir():
        stale = _casefold_hash(working) != _casefold_hash(root)
    accepted = mod_baseline_keys(root) | (mod_baseline_keys(working) if working.is_dir() else set())
    hits, compat, every, others = [], [], [], 0
    for finding in scan_mod(root, vanilla_core=vanilla_core, compile_check=vanilla_core is not None, provider_roots=provider_roots or None).findings:
        data = asdict(finding)
        covered = is_accepted(data, accepted)
        if all_findings:
            every.append({"id": data["id"], "classification": data["classification"], "file": data.get("file"),
                          "evidence": (data.get("evidence") or [])[:3], "accepted": covered,
                          **({"explanation": data["explanation"]} if data["classification"] == "UNKNOWN" else {})})  # only it says why
        if covered:
            continue
        if data["id"] in COMPAT_CLASS:
            compat.append({"id": data["id"], "file": data.get("file"), "evidence": (data.get("evidence") or [])[:1]})
            continue
        if _is_hit(data):
            hits.append({"id": data["id"], "classification": data["classification"], "file": data.get("file"),
                         "evidence": (data.get("evidence") or [])[:3]})
        else:
            others += 1
    # The zip rule describes `archive`'s layout; a flat folder was not made by `archive` and has no zip beside its mod folder.
    packaging = [] if root == Path(folder) else _packaging(folder, root)
    behind = status_behind_live_record(folder, working)
    record = {"mod": folder.name, "status": _status(stale, packaging, hits, behind, vanilla_core), "stale": stale, "status_behind": behind,
              "packaging": packaging, "findings": hits, "other_findings": others, "compat": compat}
    if all_findings:
        record["all_findings"] = every
    return record


def status_behind_live_record(folder: Path, working: Path) -> str | None:
    """Text when the archive's ARCHIVE_NOTE.md still gives a status short of LIVE_VALIDATED although the queue workspace's live
    status is CURRENT (its last PASS ran on exactly the shipped files): six archives made on 2026-10-04 as READY_FOR_LIVE_TEST
    passed their runs on 2026-10-05 and were never refreshed, because `record` without `--archive` updates the workspace only
    (found 2026-10-11 from Done/MASTER_LOG.md). Re-archive with `probe-group record <id> --archive --refresh` or
    `archive <workspace> --refresh --readme-copy`."""
    import re

    from bridgeforge.live.live_trust import live_status

    note = Path(folder) / "ARCHIVE_NOTE.md"
    try:
        text = note.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"Revival report status: \*\*([A-Z_]+)\*\*", text)
    if not match or match.group(1) == "LIVE_VALIDATED" or not Path(working).is_dir():
        return None
    live = live_status(Path(working).parent)
    if live.get("status") != "CURRENT":
        return None
    return f"archive note says {match.group(1)}, live record {live.get('test_id')} ({live.get('date')}) is current"


def _others(record: dict) -> str:
    return f", {record['other_findings']} other unaccepted finding(s)" if record.get("other_findings") else ""


def _core_line(core: dict | None) -> str:
    if core is None:
        return "Checked without a game core: linkage, vanilla ids and compile checks did not run. Give `--vanilla-core @target`."
    return f"Checked against {core['build'] or 'a core that reports no build'} (`{core['core']}`)."


def done_audit(done: Path, queue: Path, vanilla_core: Path | None = None, quiet: bool = False, all_findings: bool = False,
               jobs: int = 1) -> dict:
    from .parallel import side_by_side
    from .revive import outside_provider_sources
    from .rig.queue_rig import queue_rig_mods

    done, queue = Path(done).resolve(), Path(queue).resolve()
    providers = [p for p in (queue_rig_mods(queue, vanilla_core), queue, *outside_provider_sources(queue)) if p and p.is_dir()]
    every = [p for p in sorted(done.iterdir()) if p.is_dir()]
    folders = sorted(p for p in every if not p.name.startswith("_"))
    code, core = code_identity(), core_identity(vanilla_core)
    header = {"done": str(done), "queue": str(queue), "vanilla_core": str(vanilla_core) if vanilla_core else None,
              "all_findings": all_findings, "code": code, "core": core}
    with Checkpoint(done / CHECKPOINT, header) as checkpoint:
        by_name: dict[str, dict] = {}

        def finished(record: dict, seconds: float | None) -> None:
            by_name[record["mod"]] = {key: value for key, value in record.items() if key != "state"}  # the checkpoint's own mark
            if not quiet:
                detail = record["status"] + (f" ({len(record['findings'])} finding(s))" if record["findings"] else "") + _others(record)
                report(len(by_name), len(folders), record["mod"], detail, seconds)

        pending = []
        for folder in folders:
            cached = checkpoint.get(folder.name)
            # The owner closed it (ROADMAP-3 item 95.15): listed, not audited. Read before the checkpoint, so a close made while
            # a run was interrupted wins over the record cached before it, and a reopened archive is audited again (review).
            closed = closed_archive_status(folder)
            if closed:
                closed_record: dict[str, Any] = {"mod": folder.name, "status": closed, "stale": None, "findings": [], "closed": True}
                checkpoint.add(folder.name, closed_record)
                finished(closed_record, 0.0)
            elif cached is not None and not cached.get("closed") and cached.get("state") == _archive_state(folder, queue):
                finished(cached, None)
            else:
                pending.append((folder.name, (folder, queue, vanilla_core, providers, all_findings)))
        for name, record, seconds in side_by_side(_audit_with_state, pending, jobs):
            checkpoint.add(name, record)
            finished(record, seconds)
        records = [by_name[folder.name] for folder in folders]
        counts: dict[str, int] = {}
        for record in records:
            counts[record["status"]] = counts.get(record["status"], 0) + 1
        covered = coverage(records, len(every) - len(folders))
        result = {"schema_version": 1, "mode": "DONE_AUDIT", "done": str(done), "queue": str(queue), "counts": counts, "mods": records,
                  "all_findings": all_findings, "code": code, "core": core, "coverage": covered}
        (done / RESULT_JSON).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        lines = ["# Done/ audit", "", "Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), "",
                 _core_line(core), "", cov.line(covered), ""]
        quiet_ones = [r for r in records if r.get("other_findings") and r["status"] in ("CLEAN", NO_CORE) and not r.get("compat")]
        if quiet_ones:
            lines += ["Nothing here blocks these, but they have other unaccepted findings (`--all-findings` lists them): "
                      + ", ".join(f"{r['mod']} {r['other_findings']}" for r in quiet_ones) + ".", ""]
        for record in records:
            if record["status"] in ("CLEAN", NO_CORE) and not record.get("compat"):
                continue
            lines.append(f"## {record['mod']}: {record['status']}{_others(record)}")
            if record.get("closed"):
                lines.append("- closed by the owner (`close`): listed, not audited")
            if record["stale"]:
                lines.append("- the queue's working copy differs from the archive: re-archive it (fixes never reached Done/)")
            if record.get("status_behind"):
                lines.append(f"- archive status behind the live record: {record['status_behind']}; refresh the archive")
            for problem in record.get("packaging") or []:
                lines.append(f"- packaging: {problem}")
            for hit in record["findings"]:
                lines.append(f"- `{hit['id']}` ({hit['classification']}) {hit['file'] or ''}: {'; '.join(map(str, hit['evidence']))}")
            for hit in record.get("compat") or []:
                lines.append(f"- compatibility: `{hit['id']}` {hit['file'] or ''}: {'; '.join(map(str, hit['evidence']))}")
            lines.append("")
        (done / RESULT_MD).write_text("\n".join(lines), encoding="utf-8")
        checkpoint.finish()
    return result
