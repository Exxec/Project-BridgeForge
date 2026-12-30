"""Live-test trust (ROADMAP item 36, design in docs/LIVE_TEST_TRUST_DESIGN.md, 2026-10-04).

A live result is worth only as much as our certainty about what was tested. This module holds the pieces that
are not a scan check:

- `shipped_hash`: one SHA-256 over the shipped file set of a working copy (copy_drift's set), the identity of a build.
- `write_run_record`: `<queue>/_live/<TESTID>.json` joining a run's inputs (members, versions, shipped hashes, core
  baseline, probe config) and outputs (triage counts, JVM crashes, verdicts), plus one line per member in the
  workspace's `reports/live_runs.jsonl` (36.6).
- `live_status`: CURRENT / STALE / UNKNOWN_BUILD / NOT_TESTED for a workspace (36.7).
- the known-noise budget: a run's KNOWN-NOISE count against the previous run of the same members (36.9).
- `audit_shipped`: every file of the shipped copy that differs from `original/` explained by a recorded change (36.3),
  `explain_shipped` to record a person's explanation.
- `archive_gate`: the archive refuses a stale or unaudited mod unless an explanation is recorded (36.11).
Nothing here edits a mod.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any
from bridgeforge.file_hash import sha256_file as _sha256  # 96.5 A10
from bridgeforge.jsonl_log import append_record, read_records, unreadable_after
from bridgeforge.corpus.corpus_releases import version_text  # an object version joined, as the game shows it (100.6)

LIVE_DIR = "_live"
RUN_LOG = "live_runs.jsonl"
SHIPPED_CHANGES = "SHIPPED_CHANGES.json"
# Files every revival writes on purpose: the report pair, the accepted-findings baseline and the version bump.
DECLARED_GENERATED = ("mod_info.json", "reports/REVIVAL_REPORT.md", "reports/REVIVAL_PLAN.md", "reports/baseline.json")
NOISE_JUMP = (1.5, 20)  # a KNOWN-NOISE count over 1.5x the last run of the same members and 20 more is REVIEW



def summary_for_record(manifest: dict) -> dict:
    from bridgeforge.run_manifest import summary_for_record as summarize

    return summarize(manifest)


def shipped_files(working: Path) -> dict[str, Path]:
    from bridgeforge.copy_drift import _collect

    return dict(sorted(_collect(Path(working)).items()))


def shipped_hash(working: Path, replaced: dict[str, str] | None = None) -> str:
    """SHA-256 over `relative path NUL file sha256 LF` for every shipped file, in path order. `replaced` gives the sha256 to use
    for a file instead of its own: the hash the folder would have with that file changed (104.22)."""
    from bridgeforge.file_hash import sha256_many

    files = shipped_files(working)
    digests = sha256_many(list(files.values()))  # through a run's hash cache when one is open (95.5)
    digest = hashlib.sha256()
    for relative, path in files.items():
        digest.update(f"{relative}\0{(replaced or {}).get(relative, digests[path])}\n".encode("utf-8"))
    return digest.hexdigest()


def _mod_info(working: Path) -> dict:
    from bridgeforge.mod_files import read_mod_info

    return read_mod_info(working) or {}


# ---------------------------------------------------------------------------------------------------------------
# 36.6 run record, 36.9 noise budget
# ---------------------------------------------------------------------------------------------------------------

def _previous_noise(live_dir: Path, members: list[str], test_id: str) -> tuple[str, int] | None:
    best = None
    for record_path in sorted(live_dir.glob("*.json")):
        if record_path.stem == test_id:
            continue
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if sorted(m["workspace"] for m in record.get("members") or []) == sorted(members):
            stamp = record.get("recorded_at", "")
            if best is None or stamp >= best[0]:
                best = (stamp, record_path.stem, int((record.get("triage") or {}).get("KNOWN-NOISE", 0)))
    return (best[1], best[2]) if best else None


_OF_THE_RUN = ("core_baseline_sha256", "probe_config_sha256", "save_made_with", "rig_state", "campaign_perf")  # not looked at again for one mod
_BY_MOD = ("scenario", "exercised")
_EXIT = ("process_exit_code", "process_exit_observed")  # one fact in two fields


def _earlier_record(path: Path, manifest_id: str | None) -> dict:
    """What was recorded before under this name and manifest; {} for none and for a run without a manifest."""
    if not manifest_id or not path.is_file():
        return {}
    try:
        earlier = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"{path.name} cannot be read, so what it held is written anew: {error}", file=sys.stderr)
        return {}
    return earlier if isinstance(earlier, dict) and earlier.get("manifest_id") == manifest_id else {}


def _log_of(evidence: object) -> str | None:
    log = evidence.get("log") if isinstance(evidence, dict) else None
    return log.get("sha256") if isinstance(log, dict) else None


def _kept_facts(record: dict, earlier: dict) -> dict:
    """What an earlier record of the same launch observed and this one did not look at."""
    kept = {key: earlier[key] for key in _OF_THE_RUN if record.get(key) is None and earlier.get(key) is not None}
    kept |= {key: {**earlier[key], **(record.get(key) or {})} for key in _BY_MOD if isinstance(earlier.get(key), dict)}
    if all(record.get(key) is None for key in _EXIT):
        kept |= {key: earlier[key] for key in _EXIT if earlier.get(key) is not None}
    return kept


def write_run_record(queue: Path, test_id: str, workspaces: list[Path], *, triage: dict, verdicts: dict[str, str],
                     probe_config: dict | None = None, core_baseline: Path | None = None, save_made_with: dict | None = None,
                     today: str | None = None, rig_state: dict | None = None, evidence: dict | None = None,
                     manifest: dict | None = None, process_exit_code: int | None = None,
                     process_exit_observed: str | None = None, campaign_perf: dict | None = None,
                     scenario: dict | None = None, exercised: dict | None = None) -> dict:
    """Record one live run (36.6) and its noise check (36.9); returns the record. `rig_state` is what `rig-up` last recorded.

    `evidence` is `run_manifest.evaluate_run`'s result and `manifest` the run's pre-launch manifest (ROADMAP item 75 R1). A member's
    provenance is BOUND only when the evaluator found that member's staged bytes, candidate, log and milestones all matching; without
    them it is UNKNOWN, which `live_status` never reports as CURRENT.

    Recording one mod of a group again keeps the group's other members (after the ones recorded now) and what was observed of the run:
    until 2026-12-30 it replaced them, and 34 lines named a record that no longer named them. The same launch means the same manifest and
    the same log: a manifest names the plan, and a second launch of it writes over the log. Then the others are only named, as `replaced_members`."""
    from datetime import datetime, timezone

    if process_exit_code is not None and (not isinstance(process_exit_code, int) or isinstance(process_exit_code, bool)):
        raise ValueError("process_exit_code must be an observed integer or None")
    from bridgeforge.exit_observation import check_observation

    if process_exit_observed is not None:  # absent unless the caller observed an exit: the record shape is shared with Project Go
        check_observation(process_exit_observed, process_exit_code)
    queue = Path(queue)
    live_dir = queue / LIVE_DIR
    live_dir.mkdir(parents=True, exist_ok=True)
    members = []
    for workspace in workspaces:
        working = workspace / "working"
        info = _mod_info(working)
        digest = shipped_hash(working)
        judged = ((evidence or {}).get("members") or {}).get(str(info.get("id"))) if (evidence or {}).get("status") == "ACCEPTABLE" else None
        bound = judged is not None and bool(judged.get("ok")) and judged.get("candidate_sha256") == digest
        members.append({"workspace": workspace.name, "mod_id": info.get("id"), "version": version_text(info.get("version")),
                        "shipped_sha256": digest, "verdict": verdicts.get(str(info.get("id")), "UNKNOWN"),
                        "provenance": "BOUND" if bound else "UNKNOWN",
                        **({"staged_additions": judged["staged_additions"]} if judged is not None and bound and judged.get("staged_additions") else {})})
    earlier = _earlier_record(live_dir / f"{test_id}.json", (manifest or {}).get("manifest_id"))
    now = {m["workspace"] for m in members}
    others = [m for m in earlier.get("members") or [] if isinstance(m, dict) and isinstance(m.get("workspace"), str) and m["workspace"] not in now] if isinstance(earlier.get("members"), list) else []
    same_launch = _log_of(evidence) is not None and _log_of(evidence) == _log_of(earlier.get("evidence"))
    everyone = [*members, *(others if same_launch else [])]
    replaced = sorted({*map(str, earlier.get("replaced_members") or []), *(m["workspace"] for m in others if not same_launch)} - now)
    counts = dict(triage.get("counts") or {})
    noise = counts.get("KNOWN-NOISE", 0)
    previous = _previous_noise(live_dir, [m["workspace"] for m in everyone], test_id)
    noise_check = {"count": noise, "previous_run": previous[0] if previous else None, "previous_count": previous[1] if previous else None,
                   "status": "NO_PREVIOUS"}
    if previous:
        jump = noise > previous[1] * NOISE_JUMP[0] and noise - previous[1] >= NOISE_JUMP[1]
        noise_check["status"] = "REVIEW" if jump else "OK"
    record = {
        "schema_version": 1, "mode": "LIVE_RUN_RECORD", "test_id": test_id, "date": today or date.today().isoformat(),
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "members": everyone,
        "core_baseline_sha256": _sha256(core_baseline) if core_baseline and Path(core_baseline).is_file() else None,
        "probe_config_sha256": hashlib.sha256(json.dumps(probe_config, sort_keys=True).encode("utf-8")).hexdigest() if probe_config else None,
        "save_made_with": save_made_with,
        "rig_state": rig_state,
        "manifest_id": (manifest or {}).get("manifest_id"),
        "manifest": summary_for_record(manifest) if manifest else None,
        "process_exit_code": process_exit_code,
        "evidence": {k: evidence.get(k) for k in ("status", "run_id", "manifest_id", "log", "milestones", "expected_milestones", "problems")} if evidence else None,
        "triage": counts,
        "jvm_crashes": [{k: c.get(k) for k in ("file", "message", "top_mod")} for c in triage.get("jvm_crash_logs") or [] if c.get("during_this_log")],
        "known_noise": noise_check,
    }
    if campaign_perf:  # 77.17b: the run's campaign frame-time summary; absent when the probe logged none
        record["campaign_perf"] = campaign_perf
    if process_exit_observed is not None:
        record["process_exit_observed"] = process_exit_observed
    if scenario:  # per-mod PROBE_SCENARIO.json results (bridgeforge/probe_scenario.py); absent when no member had one
        record["scenario"] = scenario
    if exercised is not None:  # absent when the log has no exercised lines (older probe)
        record["exercised"] = exercised
    if same_launch:
        record |= _kept_facts(record, earlier)
    if replaced:  # absent in every other record: the shape is shared with Project Go
        record["replaced_members"] = replaced
    (live_dir / f"{test_id}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for workspace, member in zip(workspaces, members):
        append_record(workspace / "reports" / RUN_LOG, {
            "test_id": test_id, "date": record["date"], "verdict": member["verdict"], "shipped_sha256": member["shipped_sha256"],
            "version": member["version"], "provenance": member["provenance"], "manifest_id": record["manifest_id"],
            **_build_line(evidence, manifest),
            **({"staged_additions": member["staged_additions"]} if "staged_additions" in member else {})})
    return record


# ---------------------------------------------------------------------------------------------------------------
# 36.7 stale results
# ---------------------------------------------------------------------------------------------------------------

def _tested_version(run: dict) -> str | None:
    from bridgeforge.mod_info_version import stored_version  # a pre-100.6 record holds an object version's repr

    return None if run.get("version") is None else stored_version(run["version"])


def tested_build(workspace: Path, run: dict) -> str | None:
    """The game build a recorded run used, or None when it cannot be told. A run from before 106.3 does not name it, but its log in a rig
    of the same queue does (`build_of_run`)."""
    if run.get("game_build"):
        return str(run["game_build"])
    from bridgeforge.run_manifest import build_of_run

    logs = sorted(Path(workspace).parent.glob("_rig*/logs")) if run.get("manifest_id") else []
    return next((build for folder in logs if (build := build_of_run(folder, run.get("test_id"), run["manifest_id"]))), None)


def _build_line(evidence: dict | None, manifest: dict | None) -> dict[str, str]:
    """{"game_build": ...} for a run's line: what its log named (`evaluate_run`), else what the manifest recorded before launch."""
    said = (evidence or {}).get("game_build")
    build = said if said and said != "NOT_RECORDED" else ((manifest or {}).get("core") or {}).get("build")
    return {"game_build": build} if build else {}


def live_status(workspace: Path) -> dict:
    """CURRENT: the newest PASS run tested exactly the files shipped now, on the build `game_build` names. STALE: something changed since.
    CONTRADICTED: the same files failed in a later run. UNREADABLE: a line of the run log after that PASS cannot be read, and it may
    be such a failure. UNKNOWN_BUILD: the report says LIVE_VALIDATED but no run record holds a hash (runs before 2026-10-04).
    NOT_TESTED: neither."""
    workspace = Path(workspace)
    runs = read_records(workspace / "reports" / RUN_LOG).records
    passes = [r for r in runs if r.get("verdict") == "PASS" and r.get("shipped_sha256")]
    # R1: a record written since manifests exist says its provenance. BOUND is bound to staged inputs; an explicit UNKNOWN was
    # accepted without a manifest and is never CURRENT. A line with no provenance key is a legacy run: readable, provenance UNKNOWN.
    trusted = [r for r in passes if r.get("provenance", "LEGACY") != "UNKNOWN"]
    if not trusted and passes:
        last = passes[-1]
        return {"status": "UNBOUND", "test_id": last["test_id"], "tested_version": _tested_version(last), "date": last.get("date"),
                "provenance": "UNKNOWN", "reason": "the run was recorded without a pre-launch manifest binding it to the staged inputs"}
    if trusted:
        last = trusted[-1]
        current = shipped_hash(workspace / "working")
        # 106.2: a later run of these same bytes that failed takes the PASS back until they pass again.
        failed = [r for r in runs[runs.index(last) + 1:] if r.get("verdict") == "FAIL" and r.get("shipped_sha256") == current]
        if failed and current == last["shipped_sha256"]:
            return {"status": "CONTRADICTED", "test_id": last["test_id"], "tested_version": _tested_version(last), "date": last.get("date"),
                    "failed_by": failed[-1]["test_id"], "reason": f"the same files failed later, in {failed[-1]['test_id']}"}
        lost = unreadable_after(workspace / "reports" / RUN_LOG, runs.index(last)) if current == last["shipped_sha256"] else 0
        if lost:
            return {"status": "UNREADABLE", "test_id": last["test_id"], "tested_version": _tested_version(last), "date": last.get("date"),
                    "reason": f"{lost} line(s) of {workspace / 'reports' / RUN_LOG} after that run cannot be read, and one may record a failure; mend them, or run the test again"}
        return {"status": "CURRENT" if current == last["shipped_sha256"] else "STALE", "test_id": last["test_id"],
                "tested_version": _tested_version(last), "date": last.get("date"), "game_build": tested_build(workspace, last) or "not recorded",
                "provenance": "BOUND" if last.get("provenance") == "BOUND" else "UNKNOWN", "manifest_id": last.get("manifest_id")}
    report = workspace / "working" / "reports" / "REVIVAL_REPORT.md"
    if report.is_file() and "LIVE_VALIDATED" in report.read_text(encoding="utf-8", errors="replace"):
        return {"status": "UNKNOWN_BUILD", "test_id": None}
    return {"status": "NOT_TESTED", "test_id": None}


# ---------------------------------------------------------------------------------------------------------------
# 36.3 shipped-copy audit
# ---------------------------------------------------------------------------------------------------------------

def original_root(workspace: Path) -> Path | None:
    """`original/` usually nests the mod one folder down (`original/<Mod Name>/`, CLAUDE.md)."""
    original = Path(workspace) / "original"
    if (original / "mod_info.json").is_file():
        return original
    nested = [p for p in sorted(original.iterdir()) if p.is_dir() and (p / "mod_info.json").is_file()] if original.is_dir() else []
    if len(nested) == 1:
        return nested[0]
    # original/archive/ + original/extracted/<Mod Name>/ (yunruindustries, 2026-10-05)
    extracted_in_original = [p for p in sorted((original / "extracted").iterdir()) if p.is_dir() and (p / "mod_info.json").is_file()] \
        if (original / "extracted").is_dir() else []
    if len(extracted_in_original) == 1:
        return extracted_in_original[0]
    # One download that holds a whole pack (the Yunru Core pack: Core, Arsenal, Hullmods, Worlds, ...): the original is the
    # root whose mod_info id is the working copy's id (yunruhullmods and yunruworlds, GRP1B-20261006).
    # original/<archive name>/<Mod Name>/ (Blackrock Drive Yards, 104.61 c): only by id, since it may be a library or an addon.
    # A pack unpacked straight into original/ (several mod folders there) is told apart the same way (106.3 B3).
    wanted_id = _mod_info(Path(workspace) / "working").get("id")
    for candidates in (nested, extracted_in_original or sorted(p.parent for p in original.glob("*/*/mod_info.json"))):
        same = [p for p in candidates if _mod_info(p).get("id") == wanted_id] if wanted_id else []
        if len(same) == 1:
            return same[0]
    # original/ that keeps only the downloaded archives (Arkgneisis) is compared with their extraction in
    # scratch/original-extracted/, which leaves original/ byte-for-byte as received (2026-10-04).
    extracted = sorted(p.parent for p in (Path(workspace) / "scratch" / "original-extracted").rglob("mod_info.json"))
    return extracted[0] if len(extracted) == 1 else None


def comparison_root(workspace: Path) -> Path | None:
    """`original_root`, or the one mod folder lying deeper in original/ than it looks. Several mod folders with none of the working
    copy's id give None: the first of a pack is another mod, and a comparison with it says nothing (106.3 B3)."""
    root = original_root(workspace)
    original = Path(workspace) / "original"
    if root is not None or not original.is_dir():
        return root
    found = sorted((p.parent for p in original.rglob("mod_info.json")), key=lambda p: len(p.parts))
    tops = [p for p in found if not any(other in p.parents for other in found)]  # a mod_info.json inside a mod is not a mod of its own
    return tops[0] if len(tops) == 1 else None


def _recorded_changes(workspace: Path) -> dict[str, str]:
    """{relative path or jar: how it was changed} from every record BridgeForge keeps."""
    from bridgeforge.explain_proofs import patched_jar

    workspace = Path(workspace)
    working = workspace / "working"
    found: dict[str, str] = {}
    for backup in sorted(working.rglob("*.pre-bf-fix-*.bak*")):
        relative = backup.relative_to(working).as_posix()
        target, _, rest = relative.partition(".pre-bf-fix-")
        found.setdefault(target, f"fixer {rest.split('.bak', 1)[0]}")
    # Any other BridgeForge backup (`.pre-bf-<tag>.bak`: declare-providers, the jar-source edits): the file beside it was
    # edited by that tool (60b). Not `crafted`: that is the descriptions apply backup, proven separately.
    for backup in sorted(working.rglob("*.pre-bf-*")):
        relative = backup.relative_to(working).as_posix()
        target, _, rest = relative.partition(".pre-bf-")
        tag = rest.split(".bak", 1)[0]
        if target and not tag.startswith(("fix-", "crafted")) and (working / target).is_file():
            found.setdefault(target, f"tool edit {tag} (backup {backup.name})")
    for jar in sorted(working.rglob("*.jar")) if any((workspace / "scratch").glob("jar-patch-*/PATCH-*.json")) else []:
        relative = jar.relative_to(working).as_posix()
        if relative not in found and (patched := patched_jar(workspace, relative, jar)):
            found[relative] = f"patch-jar-class {patched[0]} ({patched[1]})"  # held against the jar that is there now (106.3 C4)
    revive = workspace / "reports" / "revive" / "REVIVE.json"
    if revive.is_file():
        try:
            for applied in json.loads(revive.read_text(encoding="utf-8")).get("applied") or []:
                for relative in applied.get("files") or []:
                    found.setdefault(str(relative).replace("\\", "/"), f"revive {applied.get('finding')}")
        except (OSError, ValueError):
            pass
    for entry in read_records(workspace / "reports" / "escalations" / "ledger.jsonl").records:
        if entry.get("outcome") != "APPLIED":
            continue
        # An agent packet names one "file"; a fixer run names its "files" (93.44: Bultach's star_gen_data.csv, added by the
        # procgen-star-row-missing fixer, stayed unexplained because only "file" was read).
        names = [entry["file"]] if entry.get("file") else []
        names += [name for name in entry.get("files") or [] if isinstance(name, str)]
        why = f"escalation {entry['packet']}" if entry.get("packet") else f"fixer {entry.get('finding')} (escalation ledger)"
        for name in names:
            found.setdefault(str(name).split("!", 1)[0], why)
    # REVIVE.json and ledger entries carried from an earlier workspace of the mod (carry-records, ROADMAP-3 98.23 d)
    from bridgeforge.carry_records import carried_changes

    for relative, why in carried_changes(workspace).items():
        found.setdefault(relative, why)
    manual = workspace / "reports" / SHIPPED_CHANGES
    if manual.is_file():
        try:
            for relative, entry in (json.loads(manual.read_text(encoding="utf-8")).get("files") or {}).items():
                if isinstance(entry, dict) and _still_bound(working, relative, entry):
                    found[relative] = f"explained: {entry.get('reason')}"
        except (OSError, ValueError, AttributeError):
            pass
    return found


def _still_bound(working: Path, relative: str, entry: dict) -> bool:
    """An entry `restore-from-done` bound to the restored bytes (`sha256`, ROADMAP-3 100.25) explains its file only while the
    file still has those bytes: after a rebuild it says why the file differed then, not now (as carried records do). An entry
    `audit-explain` wrote has no `sha256` and stands as before, but not an automatic one about a patched jar: `--auto` proved the jar
    of that day, and any jar put there later would pass (106.3 C4). `--auto` proves the present one again."""
    bound = entry.get("sha256")
    if not bound:
        return not str(entry.get("reason")).startswith("auto-explained: jar patched in place")
    path = working / str(relative).split("!", 1)[0]
    return path.is_file() and _sha256(path) == bound


def audit_shipped(workspace: Path) -> dict:
    """PASS when every shipped file is identical to original/ or explained; FAIL lists the rest; UNKNOWN without
    original/ (never a pass)."""
    workspace = Path(workspace)
    root = original_root(workspace)
    if root is None:
        return {"status": "UNKNOWN", "reason": "no single original/ mod root to compare with", "unexplained": []}
    from bridgeforge.explain_proofs import NOT_PROVEN

    shipped = shipped_files(workspace / "working")
    before = shipped_files(root)
    recorded = _recorded_changes(workspace)
    rows, unexplained = [], []
    for relative in sorted(set(shipped) | set(before)):
        if relative in shipped and relative in before:
            if _sha256(shipped[relative]) == _sha256(before[relative]):
                continue
            kind = "changed"
        else:
            kind = "added" if relative in shipped else "removed"
        why = recorded.get(relative) or ("declared generated" if relative in DECLARED_GENERATED else None)
        if why is None and relative.endswith(".jar"):
            why = recorded.get(relative)
        rows.append({"file": relative, "kind": kind, "explained_by": why})
        if why is None:
            unexplained.append(relative)
    return {"status": "FAIL" if unexplained else "PASS", "original_root": str(root), "differences": rows, "unexplained": unexplained,
            "not_proven_by_content": [row["file"] for row in rows if NOT_PROVEN in str(row["explained_by"])]}


def explain_shipped(workspace: Path, files: list[str], reason: str, today: str | None = None, live: bool = False,
                    bound: dict[str, str] | None = None) -> Path:
    """Record why shipped files differ from original/ (`audit-explain`), in reports/SHIPPED_CHANGES.json. With
    `live`, record why the mod may be archived without a CURRENT live result (a pre-2026-10-04 validation). `bound`: {file: SHA-256}
    for those the reason explains only while they keep those bytes (`_still_bound`)."""
    if not reason.strip():
        raise ValueError("an explanation needs a reason.")
    if not files and not live:
        raise ValueError("name the files to explain, or pass live.")
    if not (Path(workspace) / "working").is_dir():
        # a relative name resolved against the wrong folder once created a stray <name>/reports/ in the repository root (2026-10-12)
        raise ValueError(f"{workspace} is not a workspace (no working/ folder); give the path, e.g. \"In operation/<name>\".")
    path = Path(workspace) / "reports" / SHIPPED_CHANGES
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"schema_version": 1, "files": {}}
    if live:
        data["live"] = {"reason": reason.strip(), "date": today or date.today().isoformat()}
    for relative in files:
        # strip: a list read from a CRLF file left "\r" on every key, so none matched (SEEKER, 2026-10-05)
        data["files"][relative.strip().replace("\\", "/")] = {"reason": reason.strip(), "date": today or date.today().isoformat(),
                                                              **({"sha256": bound[relative]} if bound and relative in bound else {})}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path



# ---------------------------------------------------------------------------------------------------------------
# Auto-explain: the shipped-copy differences that can be proven from the files themselves (ROADMAP item 55f)
# ---------------------------------------------------------------------------------------------------------------

_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_JSONLIKE = (".json", ".faction", ".ship", ".variant", ".wpn", ".proj", ".skin", ".system")
_UNLOADED_ARCHIVES = (".rar", ".zip", ".7z")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


# Files whose translated display text the translation proof can check line by line or cell by cell; never a jar or an image.
_TRANSLATABLE = (".csv",) + _JSONLIKE


def _translation_only(before: Path, after: Path) -> bool:
    """Every difference replaces display text where the original held Chinese:
    - a CSV keeps its rows, and each changed cell held CJK;
    - a JSON-like file keeps its structure, and each changed value is a string that held CJK. Values are compared, not lines,
      so an id changed on the same line as a name does not pass.

    Until the 2026-11-17 review the proof was only CJK counts plus some record in reports/translation/. That passed a CSV that
    lost a Chinese row, and jars whose compressed bytes happen to decode as CJK. ROADMAP-3 96.6."""
    if before.suffix.lower() == ".csv":
        import csv
        import io

        try:
            rows_a, rows_b = list(csv.reader(io.StringIO(_text(before)))), list(csv.reader(io.StringIO(_text(after))))
        except csv.Error:
            return False
        if len(rows_a) != len(rows_b):
            return False
        changed: list[Any] = []
        for row_a, row_b in zip(rows_a, rows_b):
            width = max(len(row_a), len(row_b))
            changed += [old for old, new in zip(row_a + [""] * (width - len(row_a)), row_b + [""] * (width - len(row_b))) if old != new]
    else:
        from bridgeforge.scan.scanner import _load_lenient_json_file

        a, b = _load_lenient_json_file(before), _load_lenient_json_file(after)
        values = _changed_values(a, b) if a is not None and b is not None else None
        if values is None:
            return False
        changed = values
    return bool(changed) and all(isinstance(old, str) and _CJK.search(old) for old in changed)


def _changed_values(a: object, b: object) -> list | None:
    """The original value of every leaf that differs between two parsed documents; None when their shapes differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return None
        found: list = []
        for key in a:
            inner = _changed_values(a[key], b[key])
            if inner is None:
                return None
            found += inner
        return found
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return None
        found = []
        for x, y in zip(a, b):
            inner = _changed_values(x, y)
            if inner is None:
                return None
            found += inner
        return found
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return None
    return [] if a == b else [a]


def _same_parsed_json(before: Path, after: Path) -> bool:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    a, b = _load_lenient_json_file(before), _load_lenient_json_file(after)
    return a is not None and a == b


def _only_manufacturer_column_added(before: Path, after: Path) -> bool:
    import csv
    import io

    try:
        old = list(csv.reader(io.StringIO(_text(before))))
        new = list(csv.reader(io.StringIO(_text(after))))
    except csv.Error:
        return False
    if not old or not new or old[0] == new[0]:
        return False
    added = [h for h in new[0] if h not in old[0]]
    if added != ["tech/manufacturer"] or [h for h in old[0] if h not in new[0]]:
        return False
    keep = [new[0].index(h) for h in old[0]]

    def padded(row: list[str], width: int) -> list[str]:
        return [cell.strip() for cell in (row + [""] * width)[:width]]

    old_rows = [padded(row, len(old[0])) for row in old[1:] if row]
    new_rows = [padded(row, len(new[0])) for row in new[1:] if row]
    return old_rows == [[row[i] for i in keep] for row in new_rows]


def _kept_in_work_files(scratch: Path, relative: str, original: Path) -> bool:
    kept = scratch / "work-files" / relative
    try:
        return kept.is_file() and _sha256(kept) == _sha256(original)
    except OSError:
        return False


def _only_rows_added(before: Path, after: Path) -> bool:
    """A CSV whose header is unchanged and whose every original row is present, cell for cell, in the shipped file, which only
    has extra rows (a description or content row added by BridgeForge or by hand)."""
    import csv
    import io

    try:
        old = list(csv.reader(io.StringIO(_text(before))))
        new = list(csv.reader(io.StringIO(_text(after))))
    except csv.Error:
        return False
    if not old or not new or [c.strip() for c in old[0]] != [c.strip() for c in new[0]]:
        return False

    def cells(row: list[str]) -> tuple[str, ...]:
        trimmed = [c.strip() for c in row]
        while trimmed and not trimmed[-1]:
            trimmed.pop()
        return tuple(trimmed)

    old_rows = [cells(r) for r in old[1:] if any(c.strip() for c in r)]
    new_rows = [cells(r) for r in new[1:] if any(c.strip() for c in r)]
    remaining = list(new_rows)
    for row in old_rows:
        if row not in remaining:
            return False
        remaining.remove(row)
    return len(new_rows) > len(old_rows)


def auto_explain_shipped(workspace: Path, today: str | None = None) -> dict[str, list[str]]:
    """Record the reason for every unexplained shipped difference whose category the files prove, and return
    {reason: files}. What stays unexplained still fails the audit. Categories:
    - credits: BRIDGEFORGE_CREDITS.txt added;
    - syntax-only JSON: the original and shipped file parse to equal values;
    - manufacturer column: tech/manufacturer added to a CSV, every other cell unchanged;
    - unloaded archive: a .rar/.zip/.7z of the original dropped from the shipped copy and kept under scratch/;
    - moved work file: a file the original shipped is gone from working/ and a byte-identical copy sits under scratch/work-files/
      (the shippable-work-file fixer's move);
    - rows added: a CSV's header and every original row are unchanged and it only gained rows;
    - translation: the original holds CJK text, the shipped file less of it, and reports/translation/ exists;
    - descriptions: the descriptions.csv `descriptions apply` wrote (saved author file, credits, rows only added);
    - moved aside: a file gone from working/ with a byte-identical copy in scratch/work-files, translator-workspace or removed-src;
    - copied: a file recorded in reports/COPIES.json (vendor-copy, sibling-pack fixer) whose bytes and source still match;
    - patched jar: a jar named by a scratch/jar-patch-* or anchor-fix record, and not another jar since.
    The copy-only archive steps (zip original extracted, translation records copied) run first."""
    from bridgeforge import explain_proofs as proofs

    workspace = Path(workspace)
    proofs.prepare_for_audit(workspace)
    audit = audit_shipped(workspace)
    root = original_root(workspace)
    if root is None or not audit.get("unexplained"):
        return {}
    working = workspace / "working"
    scratch = workspace / "scratch"
    kept_names = {p.name for p in scratch.rglob("*") if p.is_file()} if scratch.is_dir() else set()
    translated = (workspace / "reports" / "translation").is_dir() and any((workspace / "reports" / "translation").glob("*.json"))
    groups: dict[str, list[str]] = {}
    for relative in audit["unexplained"]:
        before, after = root / relative, working / relative
        reason = None
        suffix = Path(relative).suffix.lower()
        if relative == "BRIDGEFORGE_CREDITS.txt" and after.is_file() and not before.is_file():
            reason = "revival credits file added by BridgeForge"
        elif proofs.descriptions_applied(workspace, relative, before, after):
            reason = "codex descriptions written by `descriptions apply` (author file kept in scratch/descriptions.csv.pre-bf-crafted; rows only added)"
        elif relative.lower().endswith(".csv") and after.is_file() and proofs.copied_rows_proof(workspace, relative, before, after):
            reason = proofs.copied_rows_proof(workspace, relative, before, after)
        elif not before.is_file() and after.is_file() and proofs.copy_proof(workspace, relative, after):
            reason = proofs.copy_proof(workspace, relative, after)
        elif relative.lower().endswith(".jar") and (patched := proofs.patched_jar(workspace, relative, after, auto=True)):
            reason = f"jar patched in place; the old jar and sources are kept in scratch/{patched[0]}/ ({patched[1]})"
        elif before.is_file() and after.is_file():
            if suffix == ".csv" and _only_rows_added(before, after):
                reason = "CSV rows added (the header and every original row are unchanged)"
            elif suffix in _JSONLIKE and _same_parsed_json(before, after):
                reason = "JSON syntax made strict for the game's parser; the parsed values are identical to the original"
            elif suffix == ".csv" and _only_manufacturer_column_added(before, after):
                reason = "game schema: tech/manufacturer column added; every other value is unchanged"
            elif translated and suffix in _TRANSLATABLE and len(_CJK.findall(_text(before))) > len(_CJK.findall(_text(after))) \
                    and _translation_only(before, after):
                reason = "Chinese -> English translation (reports/translation/); the original holds the Chinese text"
        elif before.is_file() and not after.is_file() and _kept_in_work_files(scratch, relative, before):
            reason = "an author work file moved out of the shipped copy by the shippable-work-file fixer; a byte-identical copy is kept in scratch/work-files/"
        elif before.is_file() and not after.is_file() and (folder := proofs.kept_elsewhere(workspace, relative, before)):
            reason = f"a file moved out of the shipped copy; a byte-identical copy is kept in scratch/{folder}/"
        elif before.is_file() and not after.is_file() and suffix in _UNLOADED_ARCHIVES and before.name in kept_names:
            reason = "an archive the author bundled in the mod, never loaded by the game; kept under scratch/"
        if reason:
            groups.setdefault(reason, []).append(relative)
    for reason, files in groups.items():
        jars = [name for name in files if name.lower().endswith(".jar")]  # bound to its bytes: another jar put there later is not explained
        explain_shipped(workspace, files, "auto-explained: " + reason, today, bound={name: _sha256(working / name) for name in jars if (working / name).is_file()})
    return groups


# ---------------------------------------------------------------------------------------------------------------
# 36.5 save baselines bound to their mod set
# ---------------------------------------------------------------------------------------------------------------

def save_made_with(save_dir: Path) -> dict | None:
    """The game build and enabled mods (id -> version) a save records in its descriptor.xml. RC8 writes
    `<enabledMods>` of `EnabledModData/spec` (XStream; a spec may be a `ref` to an earlier `z` id) beside
    `<allModsEverEnabled>` (read from a rig save, 2026-10-04). None when there is no descriptor or no list: an
    unknown mod set is never guessed, e.g. from folder names."""
    import xml.etree.ElementTree as ElementTree

    descriptor = Path(save_dir) / "descriptor.xml"
    if not descriptor.is_file():
        return None
    try:
        root = ElementTree.parse(descriptor).getroot()
    except (ElementTree.ParseError, OSError):
        return None
    by_z = {element.get("z"): element for element in root.iter() if element.get("z")}
    enabled = root.find("enabledMods")
    if enabled is None:
        return None
    mods = {}
    for entry in enabled.findall("EnabledModData"):
        spec = entry.find("spec")
        if spec is not None and spec.get("ref"):
            spec = by_z.get(spec.get("ref"))
        mod_id = (spec.findtext("id") or "").strip() if spec is not None else ""
        if spec is None or not mod_id:
            continue
        version = spec.find("versionInfo")
        if version is not None and version.get("ref"):
            version = by_z.get(version.get("ref"))
        text = ""
        if version is not None:
            # A mod_info "version" given as {major, minor, patch} has no <string> (MagicLib 1.5.6 on a rig save).
            text = (version.findtext("string") or "").strip() or ".".join(
                part for part in ((version.findtext(k) or "").strip() for k in ("major", "minor", "patch")) if part)
        mods[mod_id] = text
    return {"game_version": (root.findtext("gameVersion") or "").strip() or None, "mods": dict(sorted(mods.items()))}


def compare_made_with(made_with: dict | None, ran_with: dict | None) -> dict:
    """COMPARABLE: same build and mods at the same versions. REVIEW: a version differs. UNKNOWN: a mod set is
    missing, or a mod is missing or extra, so behaviour cannot be compared. Never PASS by default."""
    if not made_with or not ran_with:
        return {"status": "UNKNOWN", "reason": "no mod list for the save or the run"}
    made, ran = made_with.get("mods") or {}, ran_with.get("mods") or {}
    missing, extra = sorted(set(made) - set(ran)), sorted(set(ran) - set(made))
    versions = sorted(m for m in set(made) & set(ran) if made[m] != ran[m])
    build = made_with.get("game_version") != ran_with.get("game_version")
    if missing or extra:
        return {"status": "UNKNOWN", "missing": missing, "extra": extra, "versions": versions}
    if versions or build:
        return {"status": "REVIEW", "versions": versions, "build_differs": build}
    return {"status": "COMPARABLE"}


# ---------------------------------------------------------------------------------------------------------------
# 36.11 archive gate
# ---------------------------------------------------------------------------------------------------------------

def archive_gate(workspace: Path) -> dict:
    """Allow archiving only when the shipped-copy audit passes and the live result is CURRENT (or the result's
    staleness is explained in SHIPPED_CHANGES.json under "live")."""
    audit = audit_shipped(workspace)
    live = live_status(workspace)
    problems = []
    if audit["status"] != "PASS":
        problems.append(f"shipped-copy audit {audit['status']}: " + (", ".join(audit["unexplained"][:10]) or audit.get("reason", "")))
    if live["status"] != "CURRENT":
        manual = Path(workspace) / "reports" / SHIPPED_CHANGES
        waived = manual.is_file() and json.loads(manual.read_text(encoding="utf-8")).get("live")
        if not waived:
            problems.append(f"live result {live['status']}" + (f" (last PASS {live['test_id']})" if live.get("test_id") else ""))
    # An accepted-findings baseline that was not re-justified since the mod's version changed (owner decision 2026-10-12: any version
    # change expires it). Override: a written reason under "baseline" in reports/SHIPPED_CHANGES.json, like the live waiver above.
    from bridgeforge.baseline_audit import audit_workspace, staleness

    baseline = audit_workspace(Path(workspace))
    if baseline["status"] in ("STALE_VERSION", "UNSTAMPED"):
        manual = Path(workspace) / "reports" / SHIPPED_CHANGES
        waived = manual.is_file() and str(json.loads(manual.read_text(encoding="utf-8")).get("baseline") or "").strip()
        if not waived:
            problems.append(f"accepted-findings baseline {staleness(baseline)}: "
                            f"`bridgeforge baseline-accept \"{workspace}\" --reason \"...\"`, or give a written reason "
                            f"under \"baseline\" in reports/{SHIPPED_CHANGES}")
    return {"allowed": not problems, "problems": problems, "audit": audit, "live": live, "baseline": baseline}
