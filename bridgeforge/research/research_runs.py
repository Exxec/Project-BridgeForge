"""Recorded live runs and gates of `research report` (82.1): what was observed and what is validated. Reads only.

A label stands on evidence that is there and is about this mod (106.3 B13): a gate is VALIDATED only when its evidence is found, a group run
names the feature only in this member's part of the record, and a run that did not pass shows nothing working."""
from __future__ import annotations

import json
from pathlib import Path

from ..content_parity import pick_zip
from ..gates import RECORDABLE, load_gates
from bridgeforge.live.live_ledger import read_runs
from .research_terms import OBSERVED, STATIC, VALIDATED, Matcher

OPEN_STATES = ("LIVE_PENDING", "NOT_TESTED", "BLOCKED")
RUN_FOLDERS = {"record": "_live", "regress": "_regress"}
# What a record says about the mods and the machine, not about what happened: a mod's own name is no sign that the feature was looked at.
_ABOUT_THE_SETUP = {"mod_id", "workspace", "version", "save_made_with", "rig_state", "manifest", "schema_version", "mode"}


def _run_files(queue: Path) -> tuple[dict[tuple[str, str, str], list[tuple[str, dict]]], list[str]]:
    """({(source, test id, date): [(file as `_live/X.json`, its content or the group's)]}, the files that cannot be read). A regress file is named by date, not by test id."""
    out: dict[tuple[str, str, str], list[tuple[str, dict]]] = {}
    unread: list[str] = []
    for source, folder in RUN_FOLDERS.items():
        for path in sorted((queue / folder).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                unread.append(f"{folder}/{path.name}")
                continue
            if not isinstance(data, dict):
                continue
            parts = [data] if source == "record" else [g for g in data.get("groups") or [] if isinstance(g, dict)]
            for part in parts:
                test_id = part.get("test_id") or (path.stem if source == "record" else "")
                out.setdefault((source, test_id, data.get("date") or ""), []).append((f"{folder}/{path.name}", part))
    return out, unread


def _own_part(row: dict, part: dict) -> object:
    """What the record says of this mod. In a run of one mod that is the whole record; in a group run only its own entry."""
    members = part.get("members")
    if row["source"] == "regress":
        failures = part.get("failures")
        mine = failures.get(row["mod"]) if isinstance(failures, dict) else None
        alone = isinstance(members, dict) and len(members) == 1
        return [mine, {key: value for key, value in part.items() if key not in {"members", "failures", *_ABOUT_THE_SETUP}}] if alone else mine
    own = [m for m in members or [] if isinstance(m, dict) and m.get("mod_id") == row["mod"] and m.get("workspace") == row["workspace"]]
    if len(members or []) == 1:
        own.append({key: value for key, value in part.items() if key != "members"})
    return [{key: value for key, value in entry.items() if key not in _ABOUT_THE_SETUP} for entry in own]


def _belongs(row: dict, part: dict) -> bool:
    members = part.get("members")
    if isinstance(members, dict):
        return members.get(row["mod"]) == row["verdict"]
    return any(isinstance(m, dict) and m.get("mod_id") == row["mod"] and m.get("verdict") == row["verdict"] for m in members or [])


def live_records(workspace: Path, mod_ids: set[str], matcher: Matcher) -> dict:
    """Recorded live runs (`In operation/_live`, `_regress`) of this workspace or mod id, labelled OBSERVED, and whether the mod's own part of the record names the feature."""
    queue = workspace.parent
    record = {"name": "live-records", "path": str(queue / "_live"), "command": "python -m bridgeforge probe-group live <TESTID>   then   probe-group record <TESTID> --accept"}
    wanted = {workspace.name.lower(), *{m.lower() for m in mod_ids}}
    rows = [r for r in read_runs(queue) if str(r.get("workspace") or "").lower() in wanted or str(r.get("mod") or "").lower() in wanted]
    files, unread = _run_files(queue)
    lost = f"; {len(unread)} record file(s) cannot be read: {', '.join(unread[:5])}" if unread else ""
    out = []
    for row in rows:
        file, part = next(((f, p) for f, p in files.get((row["source"], row["test_id"], row["date"]), []) if _belongs(row, p)), ("", {}))
        own = bool(matcher.any_name(json.dumps(_own_part(row, part), ensure_ascii=False)))
        triage = part.get("triage")
        out.append({**row, "triage": triage if isinstance(triage, dict) else {}, "names_feature": own, "label": OBSERVED,
                    "named_elsewhere": not own and bool(matcher.any_name(json.dumps(part, ensure_ascii=False))), "evidence": file or f"{RUN_FOLDERS[row['source']]}/ ({row['test_id']})"})
    if not out:
        return {"input": {**record, "status": "MISSING", "note": f"no live run recorded for this workspace or mod id{lost}"}, "runs": []}
    return {"input": {**record, "status": "PRESENT", "note": f"{len(out)} run(s); {sum(r['names_feature'] for r in out)} name the feature{lost}"}, "runs": out}


def _gate_reasons(gate: dict, matcher: Matcher, mod_ids: set[str]) -> list[str]:
    needs = gate.get("needs") or {}
    reasons = [f"term {t}" for t in matcher.any_name(gate["id"], gate["title"], str(needs.get("scenario") or ""), *gate.get("commands", []),
                                                    str((gate.get("source_doc") or {}).get("anchor", "")))]
    lowered = {m.lower() for m in mod_ids}
    reasons += [f"needs mod {m}" for m in needs.get("mods", []) if m.lower() in lowered]
    return reasons


def _record_verdicts(file: Path) -> list[str] | None:
    """The verdicts of a live record in `_live/`; None for any other file."""
    if file.parent.name != RUN_FOLDERS["record"] or file.suffix.lower() != ".json":
        return None
    try:
        members = json.loads(file.read_text(encoding="utf-8")).get("members")
    except (OSError, ValueError, AttributeError) as exc:
        return [f"unreadable ({type(exc).__name__})"]
    return [str(m.get("verdict")) for m in members if isinstance(m, dict)] if isinstance(members, list) else []


_NOT_PASSED = "recorded verdict"


def _entry_state(path: str, roots: list[Path], named: list[dict]) -> str:
    """"found", "missing", or why this evidence shows nothing. A run counts by its PASS, and of several records of one test id the latest decides; a record
    that is not one of this mod's runs counts only when every member passed, since one member's PASS says nothing of another. A path counts by being
    a file or the archive folder of a mod in `Done/`. A folder such as `In operation` exists whatever was tested (106.3)."""
    places = [root / place for root in roots for place in (path, f"In operation/_live/{path}.json")]
    file = next((place for place in places if place.is_file()), None)
    latest = max((str(run.get("date") or "") for run in named), default="")
    verdicts = [str(run["verdict"]) for run in named if str(run.get("date") or "") == latest] or (_record_verdicts(file) if file else None)
    if verdicts is not None:
        return "found" if set(verdicts) == {"PASS"} else f"{_NOT_PASSED} {', '.join(sorted(set(verdicts))) or 'none'}"
    if file is not None:
        return "found"
    folder = next((place for place in places if place.is_dir()), None)
    if folder is None:
        return "missing"
    archived = folder.resolve().parent.name == "Done" and ((folder / "ARCHIVE_NOTE.md").is_file() or pick_zip(folder)[0] is not None)
    return "found" if archived else "a folder, not a file or an archive in Done/"


def _evidence_state(gate: dict, roots: list[Path], runs: list[dict]) -> dict:
    """Which of a gate's evidence entries (a path below the checkout, perhaps with a remark in brackets, or a run id) are there and show a pass, and the mod
    versions their runs covered."""
    states: dict[str, str] = {}
    versions: set[str] = set()
    for entry in gate.get("evidence", []):
        path = entry.split(" (")[0].strip()
        named = [run for run in runs if run["test_id"] and run["test_id"] in (path, Path(path).stem)]
        states[entry] = _entry_state(path, roots, named)
        versions |= {str(run["version"]) for run in named if run["version"] and run["verdict"] == "PASS"}
    return {"evidence_found": [e for e, state in states.items() if state == "found"], "evidence_missing": [e for e, state in states.items() if state == "missing"],
            "evidence_rejected": [f"{e} ({state})" for e, state in states.items() if state not in ("found", "missing")], "covered_versions": sorted(versions)}


def gates_for(repo: Path, matcher: Matcher, mod_ids: set[str], home: Path | None = None, runs: list[dict] | None = None) -> dict:
    """Gates of `repo/gates.json` that name a term or need the case's mod; PASS ones whose evidence is found (below `repo` or `home`, or as one of the
    mod's `runs`) are the only VALIDATED source. One whose evidence also names a run that did not pass is not: a person looks which of the two stands."""
    record = {"name": "gates", "path": str(repo / "gates.json"), "command": "python -m bridgeforge board --live-pending --repos <repo>"}
    try:
        data = load_gates(repo)
    except (OSError, ValueError) as exc:
        return {"input": {**record, "status": "MISSING", "note": f"no usable gates.json: {exc}"}, "gates": []}
    out = []
    for gate in data["gates"]:
        reasons = _gate_reasons(gate, matcher, mod_ids)
        if not reasons:
            continue
        evidence = _evidence_state(gate, [repo, *([home] if home else [])], runs or [])
        validated = gate["state"] == "PASS" and bool(evidence["evidence_found"]) and not any(f" ({_NOT_PASSED}" in entry for entry in evidence["evidence_rejected"])
        out.append({"id": gate["id"], "title": gate["title"], "state": gate["state"], "open": gate["state"] in OPEN_STATES, "evidence": gate.get("evidence", []), **evidence,
                    "needs": gate.get("needs", {}), "commands": gate.get("commands", []), "reasons": reasons, "updated": gate.get("updated"),
                    "label": VALIDATED if validated else STATIC, "source_doc": gate.get("source_doc")})
    out.sort(key=lambda g: (not any(r.startswith("term") for r in g["reasons"]), g["id"]))
    return {"input": {**record, "status": "PRESENT", "note": f"{len(data['gates'])} gates, {len(out)} relevant; states {', '.join(RECORDABLE)} are recordable"}, "gates": out}
