"""`requalify`: may a new game build be called proven (ROADMAP-3 115.2).

`target-bump` makes a new build the one we work on. That is no proof: the registry the sister projects pin calls a build QUALIFIED only
when it is "live-proven", and until now that word was set by hand. This command reads what the other commands left on this machine and
gives each gate one answer; it runs none of them.

    core      the installed core is the build, with the files it was recorded with
    api       the API comparison was made with exactly this core
    archives  `target-impact` compared the archives, and `done-audit` scanned them against exactly this core
    live      every archived mod the new build touches was played on it, with the files it has now
    saves     Salvor's rehearsal on copied saves came out right against exactly this core

    PASSED       current evidence that it is right
    FAILED       current evidence that it is not
    OUTDATED     there is evidence, but what it speaks of changed since, or it does not say what it was made with
    NOT_DONE     nobody looked yet
    UNAVAILABLE  it cannot be found out on this machine (no core, no rig for this build)

`--promote` sets QUALIFIED only when every gate passed. The owner may let one go without evidence with `--except GATE=REASON`, which is
kept in the build's registry entry; a gate that FAILED cannot be let go.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from bridgeforge import evidence_audit, paths, suite_graph, targets
from bridgeforge.done_audit import CHECKPOINT as AUDIT_CHECKPOINT, RESULT_JSON as AUDIT_FILE
from bridgeforge.game_version import core_game_version
from bridgeforge.file_hash import tree_state
from bridgeforge.parallel import add_jobs_argument, jobs_of, side_by_side
from bridgeforge.report_status import closed_archive_status
from bridgeforge.safeio import atomic_write_json
from bridgeforge.set_aside import is_ours, not_ours

PASSED, FAILED, OUTDATED, NOT_DONE, UNAVAILABLE = "PASSED", "FAILED", "OUTDATED", "NOT_DONE", "UNAVAILABLE"
WORST_FIRST = (FAILED, OUTDATED, NOT_DONE, UNAVAILABLE, PASSED)
GATES = ("core", "api", "archives", "live", "saves")
READY, NOT_READY, INCOMPLETE = "READY", "NOT_READY", "INCOMPLETE"
EXITS = {READY: 0, NOT_READY: 1, INCOMPLETE: 3}
REHEARSAL = "save-rehearsal.json"
SHOWN = 12  # names a line of text lists; --json has all
_LIVE_STATE = {evidence_audit.CONTRADICTORY: FAILED, evidence_audit.STALE: OUTDATED, evidence_audit.INCOMPLETE: NOT_DONE}

Said = tuple[str, str]  # (state, what was found)


class RequalifyError(Exception):
    pass


def _read(path: Path, kind: type) -> tuple[Any, Said | None]:
    """The file's content, or why it is no evidence."""
    if not path.is_file():
        return None, (NOT_DONE, f"{path.name} is not there")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        return None, (NOT_DONE, f"{path} cannot be read: {error}")
    return (data, None) if isinstance(data, kind) else (None, (NOT_DONE, f"{path} does not hold what it should"))


def _named(names: list[str]) -> str:
    return ", ".join(names[:SHOWN]) + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else "")


def core_gate(entry: dict) -> list[Said]:
    core, build = Path(entry["core"]), entry["build"]
    if not core.is_dir():
        return [(UNAVAILABLE, f"{core} is not on this machine")]
    found = core_game_version(core)
    if found != build:
        return [(FAILED, f"{core} reports {found or 'no build'}, not {build}")]
    if targets.core_fingerprint(core) != entry.get("core_fingerprint"):
        return [(FAILED, f"{core} reports {build}, but its files are not the recorded ones")]
    return [(PASSED, f"{core} is {build}, with the recorded files")]


def api_gate(folder: Path, entry: dict) -> list[Said]:
    data, missing = _read(folder / "api-diff.json", dict)
    if missing:
        return [missing]
    new = data.get("new") or {}
    if new.get("sha256") != entry["core_fingerprint"].get("starfarer.api.jar"):
        return [(OUTDATED, "the API comparison was made with another starfarer.api.jar")]
    if new.get("unparseable"):
        return [(NOT_DONE, f"{len(new['unparseable'])} class(es) of the new API could not be read")]
    summary = data.get("summary") or {}
    return [(PASSED, "compared: " + ", ".join(f"{count} {name.replace('_', ' ')}" for name, count in summary.items()))]


def archives_of(done: Path) -> dict[str, list[str]]:
    """{archive: the ids of its mods}: our own revivals, without `_` folders and what the owner closed. A plain copy of somebody else's mod
    says nothing for or against a build (owner 2026-12-31); `requalify` only names those."""
    from bridgeforge.target_impact import _mod_folders, _mod_info

    return {folder.name: [str((_mod_info(mod) or {}).get("id") or "") for mod in _mod_folders(folder)]
            for folder in sorted(done.iterdir()) if folder.is_dir() and not folder.name.startswith("_") and is_ours(folder) and not closed_archive_status(folder)}


def _impact(folder: Path, build: str) -> tuple[Any, Said | None]:
    from bridgeforge.target_bump import impact_build

    data, missing = _read(folder / "impact" / "TARGET_IMPACT.json", dict)
    if missing:
        return None, missing
    found, _recorded = impact_build(data)
    if found != build:
        return None, (OUTDATED, f"TARGET_IMPACT.json was made against {found or 'an unknown build'}")
    if data.get("old_core_build") == build:
        return None, (OUTDATED, f"TARGET_IMPACT.json compared {build} with itself, which shows no change")
    if any("mod_files" not in record for record in data["records"] if str(record["mod"]).startswith("Done/")):
        return None, (OUTDATED, "TARGET_IMPACT.json does not say which files it compared, so a change since would not be seen")
    return data, None


def _asked_again(done: Path, archives: dict[str, list[str]], impact: Any) -> frozenset[str]:
    """The archives whose CLEAN says nothing: made for another build than the comparison started from (CLEAN from RC9 to RC10 says
    nothing about a mod last used on RC8), or not the files compared, whatever the time of the folder says (review of 2026-12-30)."""
    from bridgeforge.target_bump import _changed_since_impact, _other_start
    from bridgeforge.target_impact import _mod_folders, _mod_info

    records = _records_of(impact)
    again = set()
    for name in archives:
        clean = [record for record in records.get(name, []) if not _touched(record)]
        folders = {str(folder.resolve()): folder for folder in _mod_folders(done / name)}
        if len(clean) != len(records.get(name, [])):
            continue  # it is asked for anyhow
        for record in clean:
            folder = folders.pop(str(Path(record["path"]).resolve()), None)
            if folder is None:
                again.add(name)
                continue
            declared = (_mod_info(folder) or {}).get("gameVersion")
            if declared != impact["new_core_build"] and _other_start(impact, declared) or _changed_since_impact(record, folder):
                again.add(name)
        if folders:
            again.add(name)
    return frozenset(again)


def _compared(impact: Any, missing: Said | None) -> Said:
    if missing:
        return missing
    unread = [name for row in impact.get("not_read") or [] if (name := str(row.get("mod"))).startswith("Done/")]  # a locked workspace is no archive
    if unread:
        return NOT_DONE, f"target-impact could not read {len(unread)}: {_named(unread)}"
    return PASSED, "target-impact: " + ", ".join(f"{count} {verdict}" for verdict, count in impact["verdicts"].items())


def _scanned(done: Path, archives: dict[str, list[str]], entry: dict) -> list[Said]:
    path = done / AUDIT_FILE
    data, missing = _read(path, dict)
    if missing:
        return [missing]
    core = data.get("core")
    if not core:
        return [(OUTDATED, "DONE_AUDIT.json does not say which core it was made with")]
    if (core.get("build"), core.get("fingerprint")) != (entry["build"], entry["core_fingerprint"]):
        return [(OUTDATED, f"DONE_AUDIT.json was made against {core.get('build') or 'an unknown build'}, or other files of it")]
    said: list[Said] = []
    if (done / AUDIT_CHECKPOINT).is_file():
        said.append((OUTDATED, "a newer done-audit was interrupted: run it again to finish it"))
    rows = {row["mod"]: row for row in data["mods"]}
    # Its files, not the time of its folder: a file changed further down, or a copy that keeps its times, leaves that as it was.
    newer = [name for name in archives if name not in rows or rows[name].get("archive_state") != tree_state(done / name)]
    if newer:
        said.append((OUTDATED, f"{len(newer)} archive(s) are not the files the audit scanned: {_named(newer)}"))
    by_status: dict[str, list[str]] = {}
    for name in archives:
        if name not in newer:
            by_status.setdefault(rows[name]["status"], []).append(name)
    for status, names in sorted(by_status.items()):
        # STALE is the workspace being ahead of its archive, no fault of the archive on this build, but then nobody looked at its findings.
        state = PASSED if status == "CLEAN" else FAILED if status in ("FINDINGS", "PACKAGING") else NOT_DONE
        said.append((state, f"done-audit: {len(names)} {status}" + ("" if state == PASSED else f": {_named(names)}")))
    return said or [(NOT_DONE, f"no archive in {done}")]


def _records_of(impact: Any) -> dict[str, list[dict]]:
    records: dict[str, list[dict]] = {}
    for record in impact["records"]:
        root, _, name = str(record["mod"]).partition("/")
        if root == "Done":
            records.setdefault(name.split("/")[0], []).append(record)
    return records


def _touched(record: dict) -> bool:
    return bool(record["verdict"] != "CLEAN" or (record.get("touches") or {}).get("members"))


def must_be_played(archives: dict[str, list[str]], impact: Any, later: frozenset[str] = frozenset()) -> tuple[list[str], int]:
    """The archives the new build touches (a verdict other than CLEAN, or a call to a changed member) or of which it does not
    speak: archived after the comparison, or in `later`; and how many are left, which it does not touch."""
    records = _records_of(impact)
    touched = [name for name in archives if name not in records or name in later or any(map(_touched, records[name]))]
    return touched, len(archives) - len(touched)


def _workspaces_by_id(queue: Path) -> tuple[dict[str, list[str]], list[str]]:
    """{mod id: the open workspaces that hold it}, and the workspaces that could not be read (a folder Windows has locked)."""
    from bridgeforge.target_impact import _mod_folders, _mod_info

    found: dict[str, list[str]] = {}
    unread: list[str] = []
    for workspace in evidence_audit.workspaces_of(queue)[0]:
        try:
            ids = [str((_mod_info(mod) or {}).get("id") or workspace.name) for mod in _mod_folders(workspace)]
        except OSError as error:
            print(f"requalify: {workspace.name} is left out: {error}", file=sys.stderr)
            unread.append(workspace.name)
            continue
        for mod_id in ids:
            found.setdefault(mod_id, []).append(workspace.name)
    return found, unread


def rigs_of(queue: Path, build: str) -> list[str]:
    return [rig.name for rig in sorted(queue.glob("_rig*")) if (rig / "starsector-core").is_dir() and core_game_version(rig / "starsector-core") == build]


def _played(row: dict) -> Said:
    """What the evidence of one workspace is worth here. A log that is not on this machine does not take a recorded run back."""
    if row["verdict"] in _LIVE_STATE:
        return _LIVE_STATE[row["verdict"]], next(problem["text"] for problem in row["problems"] if problem["kind"] == row["verdict"])
    if row["evidence"] == evidence_audit.LIVE:
        return PASSED, str(row["test_id"])
    if row["evidence"] == evidence_audit.UNREADABLE:
        return UNAVAILABLE, "the files of its run are not on this machine"
    return NOT_DONE, "it was only started, never played"


def _mods_in(folder: Path) -> dict[str, Path]:
    from bridgeforge.target_impact import _mod_folders, _mod_info

    return {str((_mod_info(mod) or {}).get("id") or folder.name): mod for mod in _mod_folders(folder)}


def _same_mods(archive: Path, workspace: Path) -> list[str]:
    """The ids of the mods both hold with the same shipped files. A pass in the workspace is one of the archive only then: an archive
    changed on its own, or another workspace with its id, passed for the archive itself (review of 2026-12-30)."""
    from bridgeforge.done_audit import _casefold_hash

    ours, theirs = _mods_in(archive), _mods_in(workspace)
    return [mod_id for mod_id, folder in ours.items() if mod_id in theirs and _casefold_hash(folder) == _casefold_hash(theirs[mod_id])]


def _of_this_archive(done: Path, queue: Path, name: str, ids: list[str], by_id: dict[str, list[str]], rows: dict[str, Said]) -> Said:
    """What the workspaces that passed say of this archive."""
    passed = {space for mod_id in ids for space in by_id.get(mod_id, []) if rows[space][0] == PASSED}
    same = {space: _same_mods(done / name, queue / space) for space in passed}
    said = {(space, mod_id): rows[space] if space not in same or mod_id in same[space]
            else (OUTDATED, f"{rows[space][1]} played other files than the archive's (workspace {space})")
            for mod_id in ids for space in by_id.get(mod_id, [])}
    return _of_archive(ids, by_id, said)


def _of_archive(ids: list[str], by_id: dict[str, list[str]], said: dict[tuple[str, str], Said]) -> Said:
    """A mod is as good as the best workspace that holds it; an archive of several mods is as good as the worst of them."""
    nowhere = (NOT_DONE, "it has no open workspace, so no run is recorded")
    each = [max((said[space, mod_id] for space in by_id.get(mod_id, [])), key=lambda one: WORST_FIRST.index(one[0]), default=nowhere) for mod_id in ids]
    return min(each, key=lambda one: WORST_FIRST.index(one[0]), default=nowhere)


def live_gate(done: Path, queue: Path, build: str, archives: dict[str, list[str]], impact: Any, jobs: int = 1, quiet: bool = True) -> tuple[list[Said], dict[str, Said]]:
    if impact is None:
        return [(NOT_DONE, "which mods have to be played is known only after target-impact")], {}
    wanted, untouched = must_be_played(archives, impact, _asked_again(done, archives, impact))
    by_id, unread = _workspaces_by_id(queue) if queue.is_dir() else ({}, [])
    spaces = sorted({space for name in wanted for mod_id in archives[name] for space in by_id.get(mod_id, [])})
    rows = {row["mod"]: _played(row) for row in evidence_audit.audit(queue, build, names=spaces, jobs=jobs, quiet=quiet)["mods"]} if spaces else {}
    asked = [(name, (done, queue, name, archives[name], by_id, rows)) for name in wanted]
    found = {name: said for name, said, _seconds in side_by_side(_of_this_archive, asked, jobs)}
    mods = {name: found[name] for name in wanted}
    said: list[Said] = []
    for state in WORST_FIRST:
        names = [name for name in wanted if mods[name][0] == state]
        if names:
            said.append((state, f"{len(names)} of {len(wanted)} mod(s) the new build touches" + ("" if state == PASSED else f": {_named(names)}")))
    if any(state in (OUTDATED, NOT_DONE) for state, _text in said) and not rigs_of(queue, build):
        said.append((UNAVAILABLE, f"no rig in {queue} runs {build}, so they cannot be played here"))
    if unread and any(state != PASSED for state, _text in said):
        said.append((UNAVAILABLE, f"{len(unread)} open workspace(s) could not be read, and may hold a missing run: {_named(unread)}"))
    if untouched:
        said.append((PASSED, f"{untouched} other archive(s) use nothing the new build changed, so no run is asked of them"))
    return said or [(NOT_DONE, "there is no archive")], mods


def saves_gate(folder: Path, entry: dict) -> list[Said]:
    data, missing = _read(folder / REHEARSAL, dict)
    if missing:
        return [missing]
    if data.get("mode") != "MIGRATION_REHEARSAL" or not data.get("cases"):
        return [(NOT_DONE, f"{REHEARSAL} is not the result of `salvor rehearse --json`, or holds no case")]
    said: list[Said] = []
    for case in data["cases"]:
        name = case.get("case")
        if case.get("state") == "NOT_REHEARSED":
            said.append((NOT_DONE, f"{name}: {'; '.join(case.get('problems') or [])}"))
        elif not case.get("target_core"):
            said.append((OUTDATED, f"{name}: does not say which core it was rehearsed with"))
        elif case["target_core"] != entry["core_fingerprint"]:
            said.append((OUTDATED, f"{name}: was rehearsed with another core"))
        else:
            said.append((PASSED, f"{name}: rehearsed") if case.get("state") == "REHEARSED" else (FAILED, f"{name}: {case.get('state')}"))
    return said


def _next_steps(build: str, entry: dict) -> dict[str, str]:
    core = entry["core"]
    return {"core": f'bridgeforge target set "{core}"', "api": f'bridgeforge target-bump "{core}" --from OLD_CORE --no-set',
            "archives": f"bridgeforge maintenance run --event game-version --key {build}",
            "live": "bridgeforge revalidate-plan, then probe-group live for the mods it names",
            "saves": f'in Salvor: python -m salvor rehearse CASES --work NEW --json > "{REHEARSAL}", beside this build\'s build.json'}


def known_good(state: Path) -> dict | None:
    """The newest suite record labelled KNOWN_GOOD (113): what to compare with, and to go back to."""
    from bridgeforge.suite_restore import RecordError, read_record

    for path in sorted((state / "suite-snapshots").glob("*-KNOWN_GOOD.json"), reverse=True):
        try:
            record = read_record(path)
        except RecordError as error:
            print(f"requalify: {path.name}: {error}", file=sys.stderr)
            continue
        game = record.get("game") or {}
        return {"file": path.name, "at": record.get("at"), "build": game.get("build")}
    return None


def requalify(state: Path, done: Path, queue: Path, build: str, *, excepted: dict[str, str] | None = None, jobs: int = 1, quiet: bool = True) -> dict:
    entry = targets.load_build(state, build)
    if not entry or not entry.get("core") or not entry.get("core_fingerprint"):
        raise RequalifyError(f"{build} is not recorded with its core; run `bridgeforge target-bump CORE --no-set` first")
    if not done.is_dir():
        raise RequalifyError(f"{done} is not a folder")
    folder, archives = targets.build_dir(state, build), archives_of(done)
    impact, missing = _impact(folder, build)
    live, mods = live_gate(done, queue, build, archives, impact, jobs, quiet)
    said = {"core": core_gate(entry), "api": api_gate(folder, entry), "archives": [_compared(impact, missing), *_scanned(done, archives, entry)],
            "live": live, "saves": saves_gate(folder, entry)}
    steps, gates = _next_steps(build, entry), []
    for name in GATES:
        state_of = min((one[0] for one in said[name]), key=WORST_FIRST.index)
        gate = {"gate": name, "state": state_of, "said": [{"state": one, "text": text} for one, text in said[name]], "next": None if state_of == PASSED else steps[name]}
        reason = (excepted or {}).get(name)
        if reason and state_of == FAILED:
            raise RequalifyError(f"{name} failed: that is evidence against the build, not a lack of it, and cannot be let go")
        gates.append({**gate, "excepted": reason} if reason and state_of != PASSED else gate)
    open_ones = [gate for gate in gates if gate["state"] != PASSED and not gate.get("excepted")]
    verdict = READY if not open_ones else NOT_READY if any(gate["state"] == FAILED for gate in open_ones) else INCOMPLETE
    return {"schema_version": 1, "mode": "REQUALIFY", "build": build, "previous": entry.get("previous"), "status": entry.get("status"), "verdict": verdict, "gates": gates,
            "mods": {name: {"state": one, "text": text} for name, (one, text) in mods.items()}, "not_ours": not_ours(done), "last_known_good": known_good(state),
            "consumers": suite_graph.affected(suite_graph.GAME)}


def promote(state: Path, result: dict) -> dict:
    """QUALIFIED, with what was let go and why, in the build's own entry."""
    if result["verdict"] != READY:
        raise RequalifyError(f"{result['build']} is {result['verdict']}: it keeps the status {result['status']}")
    entry = targets.load_build(state, result["build"]) or {}
    let_go = {gate["gate"]: gate["excepted"] for gate in result["gates"] if gate.get("excepted")}
    kept = {**entry, "status": "QUALIFIED", "qualified": {"without_evidence": let_go}}
    atomic_write_json(targets.build_dir(state, result["build"]) / "build.json", kept, indent=2)
    return kept


def render(result: dict) -> str:
    lines = [f"{result['build']} (before it: {result['previous'] or 'not recorded'}; status {result['status']}): {result['verdict']}", ""]
    for gate in result["gates"]:
        lines.append(f"{gate['state']:<12}{gate['gate']}" + (f"  (let go: {gate['excepted']})" if gate.get("excepted") else ""))
        lines += [f"            {'' if one['state'] == gate['state'] else one['state'] + ': '}{one['text']}" for one in gate["said"]]
        if gate["next"]:
            lines.append(f"            next: {gate['next']}")
    if result["not_ours"]:
        lines += ["", f"Not judged, {len(result['not_ours'])} folder(s) in Done/ that are not our archives (`set-aside` moves them out of the way): {_named(result['not_ours'])}"]
    good = result["last_known_good"]
    lines += ["", f"To compare with and go back to (`suite-snapshot compare`): {good['file']} ({good['build'] or 'no game build recorded'})." if good
              else "No suite record is KNOWN_GOOD, so there is nothing to compare with or go back to (`suite-snapshot`)."]
    lines += ["Projects that use the game's files, to be looked at for the new build (`suite-graph` checks their pins):",
              *(f"  {' -> '.join(name.removeprefix('Exxec/') for name in row['way'])}: {row['what']}" for row in result["consumers"])]
    return "\n".join(lines) + "\n"


def _exception(text: str) -> tuple[str, str]:
    gate, _, reason = text.partition("=")
    if gate not in GATES or not reason.strip():
        raise argparse.ArgumentTypeError(f"needs GATE=REASON, with one of {', '.join(GATES)}")
    return gate, reason.strip()


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("requalify", help="may a new game build be called proven? One answer per gate (core, API comparison, archives, live runs, copied saves) from what is on this machine; "
                                     "`--promote` sets QUALIFIED only when all hold")
    command.add_argument("build", nargs="?", help="the build, e.g. 0.98.5a-RC10 (default: the target)")
    command.add_argument("--except", dest="excepted", action="append", type=_exception, metavar="GATE=REASON", default=[], help="let a gate without evidence go, on the owner's word; kept in the build's entry")
    command.add_argument("--promote", action="store_true", help="set the build's status to QUALIFIED when every gate passed or was let go")
    command.add_argument("--json", action="store_true")
    command.add_argument("--quiet", action="store_true", help="no progress lines")
    add_jobs_argument(command)


def run_cli(args: argparse.Namespace) -> int:
    state, data = targets.state_dir(), paths.data_root()
    try:
        build = args.build or (targets.load_target(state) or {}).get("build")
        if not build:
            raise RequalifyError("no build named and no target set")
        result = requalify(state, data / "Done", data / "In operation", build, excepted=dict(args.excepted), jobs=jobs_of(args), quiet=args.quiet)
        print(json.dumps(result, indent=2, ensure_ascii=False) + "\n" if args.json else render(result), end="")
        if args.promote:
            promote(state, result)
            print(f"{build} is QUALIFIED. Next: `bridgeforge target export`, for the projects that pin the registry.", file=sys.stderr)
    except (RequalifyError, targets.TargetError, OSError, ValueError) as error:
        print(f"requalify: {error}", file=sys.stderr)
        return 2
    return EXITS[result["verdict"]]
