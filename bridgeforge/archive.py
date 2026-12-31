"""`bridgeforge archive`: package a finished revival into `Done/<Mod>/` (ROADMAP P15 item 20.1).

ClearCommands, RevenantLib and Zorg18 were archived by hand on 2026-09-27 with the same layout; this is
that layout as one command. `release` cannot do it for a local-only mod: its licence gate always blocks
one, and its behaviour gate wants D-series evidence even when nothing that runs changed.

Layout: `<Folder>/` (the shipped files, `copy_drift._collect`), `<Folder>-<version>.zip`, `original/`,
`workspace/` (the revival reports, plan, baselines and the workspace's own reports), and `ARCHIVE_NOTE.md`
written from the mod's own data: author, version, the release-policy decision, the report's final status,
and which shipped files differ from the original, saying outright when every jar is byte-identical (the
evidence behind waiving the behaviour gate). Refuses with no licence decision on record and never
overwrites an existing archive or deletes the source workspace.
"""
from __future__ import annotations

from .zipsafe import read_limited

from .safeio import atomic_write_text

import hashlib
import json
import re
import shutil
import zipfile
from datetime import date
from pathlib import Path

from .archive_checks import ALLOW_MIN_CHARS, check_reason, override_section, pre_archive_checks
from .copy_drift import _collect
from bridgeforge.scan.scanner import _load_lenient_json_file
from bridgeforge.file_hash import sha256_file as _digest  # 96.5 A10

PROVENANCE = "PROVENANCE.txt"
SCHEMA_VERSION = 1
SHIPPED_CHANGES = "SHIPPED_CHANGES.json"  # audit-explain's record (live_trust), kept in the archive's workspace/ (100.25)
REASON_CHARS = 300  # a reason longer than this is cut in the note; the whole text stays in workspace/SHIPPED_CHANGES.json
MAX_CHANGED_LINES, MAX_ADDED_LINES = 40, 20  # the note lists at most this many changed and added files


class ArchiveError(ValueError):
    """Raised for a missing workspace, no licence decision, or an archive that already exists."""


def _version_text(version: object) -> str:
    """mod_info `version` as text: a string, or the {"major","minor","patch"} object some mods use (Anex Weapons)."""
    if isinstance(version, dict):
        parts = [str(version.get(key)) for key in ("major", "minor", "patch") if version.get(key) not in (None, "")]
        return ".".join(parts) or "unversioned"
    return str(version or "unversioned")



def shipped_zip_name(folder: str, version: str) -> str:
    """The name of the zip `archive` writes of the shipped mod; the copies beside it add to its stem."""
    safe_version = re.sub(r"[^\w.+-]", "_", version)
    return f"{folder}-{safe_version}.zip"


MAX_LISTED = 40
KEPT_RECORDS = ("REMOVALS.json", "src-to-jar.json")  # working/reports records a restored workspace needs (106.3 B17)


def _previous_version(previous_root: Path) -> str:
    info = _load_lenient_json_file(previous_root / "mod_info.json") if previous_root.is_dir() else None
    return _version_text(info.get("version")) if isinstance(info, dict) else "unknown version"


def _digest_tree(root: Path) -> dict[str, str]:
    """{relative path: sha256} of every file under a previous archive's mod folder (empty when there is none)."""
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): _digest(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _jar_entries(source: Path) -> dict[str, str] | None:
    """{entry name: sha256} of a jar's files, or None when it cannot be read as a zip."""
    try:
        with zipfile.ZipFile(source) as archive:
            return {i.filename: hashlib.sha256(read_limited(archive, i)).hexdigest() for i in archive.infolist() if not i.is_dir()}
    except (OSError, zipfile.BadZipFile):
        return None


def since_previous(previous_jars: dict[str, dict[str, str] | None], previous: dict[str, str], files: dict[str, Path]) -> dict:
    """What differs between the previous archive of this mod and the one being written: files changed, added and removed, and for each
    changed jar the classes inside it. Zorg18 V18+bf.7 was archived without two class-level fixes that an earlier line had carried;
    nothing showed it because the archive note only compared with the author's original (ROADMAP 70 H1.6)."""
    current = {relative: _digest(source) for relative, source in files.items()}
    changed = sorted(r for r in current if r in previous and current[r] != previous[r])
    added = sorted(set(current) - set(previous))
    removed = sorted(set(previous) - set(current))
    jars: dict[str, dict[str, list[str]]] = {}
    for relative in changed:
        if not relative.lower().endswith(".jar"):
            continue
        before, after = previous_jars.get(relative), _jar_entries(files[relative])
        if before is None or after is None:
            jars[relative] = {"changed": ["(a jar could not be read)"], "added": [], "removed": []}
            continue
        jars[relative] = {"changed": sorted(n for n in after if n in before and after[n] != before[n]),
                          "added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after))}
    return {"changed": changed, "added": added, "removed": removed, "jars": jars}


def _since_previous_section(previous_version: str, diff: dict) -> str:
    def listing(items: list[str]) -> str:
        shown = [f"  - `{i}`" for i in items[:MAX_LISTED]]
        return "\n".join(shown + ([f"  - ... {len(items) - MAX_LISTED} more"] if len(items) > MAX_LISTED else []))

    lines = [f"\n## Changes since the previous archive ({previous_version})\n"]
    if not (diff["changed"] or diff["added"] or diff["removed"]):
        return "".join(lines) + "\nNo shipped file differs from the previous archive.\n"
    for label, key in (("Changed", "changed"), ("Added", "added"), ("Removed", "removed")):
        if diff[key]:
            lines.append(f"\n{label} ({len(diff[key])}):\n{listing(diff[key])}\n")
    for jar, parts in diff["jars"].items():
        if any(parts.values()):
            lines.append(f"\nInside `{jar}`: " + "; ".join(f"{label} {len(items)}" for label, items in parts.items() if items) + "\n")
            for label, items in parts.items():
                if items:
                    lines.append(f"  {label}:\n{listing(items)}\n")
    lines.append("\nCheck this list against the changelog: a file that changed back to an earlier state, or a class that vanished, is a regression until explained.\n")
    return "".join(lines)


def _final_status(report: Path) -> str | None:
    from .report_status import report_status

    return report_status(report)


def _live_line(workspace: Path) -> str:
    """The archive note's live sentence: always the date and test id of the last PASS, or why there are none (ROADMAP 65)."""
    from bridgeforge.live.live_trust import live_status

    live = live_status(workspace)
    if live.get("test_id"):
        state = ("the shipped files are the ones tested" if live["status"] == "CURRENT"
                 else "the run was not bound to staged inputs by a pre-launch manifest" if live["status"] == "UNBOUND"
                 else live["reason"] if live["status"] in ("CONTRADICTED", "UNREADABLE")
                 else "the shipped files changed after that run")
        return f"Live-validated {live.get('date') or 'date not recorded'} (test {live['test_id']}); {state}."
    if live["status"] == "UNKNOWN_BUILD":
        return "Live-validated, but the date and test id were not recorded (a run before the 2026-10-04 run records)."
    return "Not live-tested: no passing run is recorded for this mod."


def _renew_loose_copy(zip_path: Path, done: Path, day: str) -> None:
    """`record --archive` and `revise` put a copy of a mod's zip directly in Done/. An archive written again under the same version
    left that copy with the old files (Erexeus 1.3.0, 2026-12-31: the old zip still held its jar twice). The old copy moves to
    Done/_replaced-<day>/; where there is no loose copy, none is made."""
    loose = done / zip_path.name
    if not loose.is_file() or _digest(loose) == _digest(zip_path):
        return
    _move_aside(loose, done, day)
    shutil.copy2(zip_path, loose)


def _move_aside(target: Path, done_dir: Path, today: str, prefix: str = "_replaced") -> Path:
    """Move an existing Done/<Mod> to Done/_replaced-<date>/<Mod>[-N]; nothing is deleted. Refuses a holder that is a link."""
    from .boot_test import _is_link

    holder = done_dir / f"{prefix}-{today}"
    if holder.exists() and (_is_link(holder) or not holder.is_dir()):
        raise ArchiveError(f"refusing to move {target} into {holder}: it is a link or not a folder.")
    holder.mkdir(parents=True, exist_ok=True)
    destination = holder / target.name
    n = 2
    while destination.exists():
        destination = holder / f"{target.name}-{n}"
        n += 1
    shutil.move(str(target), str(destination))
    return destination


def prepare_archive(workspace: Path) -> dict:
    """What `probe-group record --archive` does before it archives, done for `archive` too (ROADMAP-3 96.6). On 2026-11-17 all four
    plain archives were refused, for differences `audit-explain --auto` then proved and for want of the licence decision the
    owner's standing rule gives.

    Steps:
    - prove what the files prove (this also extracts a zip original and copies translation records);
    - check the archive gate;
    - give the date of the CURRENT live result, if there is one. `archive_mod(standing_licence=...)` applies the owner's
      standing local-only decision (2026-09-27) with that date to a mod with none, and writes it only once the archive is
      written. Its reason says "live-validated <date>", so a waived live result, which has no run date, gives none.

    Returns {"auto_explained": {reason: [files]}, "gate": archive_gate(...), "standing_licence": date or None}."""
    from bridgeforge.live.live_trust import archive_gate, auto_explain_shipped

    workspace = Path(workspace).expanduser().resolve()
    proven = auto_explain_shipped(workspace)
    gate = archive_gate(workspace)
    live = gate["live"]
    standing = live.get("date") if live.get("status") == "CURRENT" and live.get("date") else None
    return {"auto_explained": proven, "gate": gate, "standing_licence": standing}


def archive_mod(workspace: Path, done_dir: Path, *, policy_path: Path | None = None, today: str | None = None,
                refresh: bool = False, move_aside: bool = False, allow_unexplained: str | None = None,
                standing_licence: str | None = None) -> dict:
    """Archive the workspace into done_dir/<workspace>. An earlier archive of the mod is never deleted: `refresh` (or `move_aside`)
    moves it to Done/_replaced-<date>/<Mod>[-N] first. If writing the new archive fails part-way, the partial one is moved to
    Done/_failed-<date>/ and the earlier archive is moved back; the ArchiveError says exactly where everything is (DOC-001)."""
    from bridgeforge.genome.boot import STAGED_MARKER

    if (Path(workspace) / STAGED_MARKER).is_file():
        # A gene boot copy (94.G2): a subtraction copy carries the donor's reports, so it could otherwise read as validated.
        raise ArchiveError(f"{workspace} is a gene boot copy (gene boot stage): it is evidence about a gene, never archived.")
    state: dict = {}
    try:
        return _archive_mod(workspace, done_dir, policy_path=policy_path, today=today, refresh=refresh, move_aside=move_aside,
                            allow_unexplained=allow_unexplained, standing_licence=standing_licence, _state=state)
    except Exception as exc:
        moved = state.get("moved")
        if moved is None:
            raise
        replaced, target, done, day = moved
        notes = []
        try:
            if target.exists():
                notes.append(f"the partial new archive was moved to {_move_aside(target, done, day, '_failed')}")
            shutil.move(str(replaced), str(target))
            notes.append(f"the earlier archive was moved back to {target}")
        except (OSError, ArchiveError) as restore_error:
            notes.append(f"RESTORE FAILED ({restore_error}); the earlier archive is intact at {replaced}")
        raise ArchiveError(f"archiving failed ({type(exc).__name__}: {exc}); " + "; ".join(notes)) from exc


def _allow_reason(allow_unexplained: str | None) -> str | None:
    try:
        return check_reason(allow_unexplained)
    except ValueError as exc:
        raise ArchiveError(str(exc)) from exc


def _gate_refusal(workspace: Path, problems: list[str]) -> str:
    return (f"refusing to archive {workspace.name}: " + "; ".join(problems) + ". Fix the mod, or record why they stay out with "
            f"--allow-unexplained REASON (at least {ALLOW_MIN_CHARS} characters).")


def _archive_mod(workspace: Path, done_dir: Path, *, policy_path: Path | None, today: str | None, refresh: bool, move_aside: bool,
                 allow_unexplained: str | None, _state: dict, standing_licence: str | None = None) -> dict:
    from .explain_proofs import prepare_for_audit
    from .master_log import write_master_log
    from .substitutes import revival_licence
    from .workspace_tools import previous_shipped_folder

    workspace = Path(workspace).expanduser().resolve()
    reason = _allow_reason(allow_unexplained)
    working = workspace / "working"
    if not (working / "mod_info.json").is_file():
        raise ArchiveError(f"{workspace} has no working/mod_info.json.")
    from .fixer_backups import orphaned_backups

    orphans = orphaned_backups(working)
    if orphans:
        shown = ", ".join(orphans[:5]) + (f" (+{len(orphans) - 5} more)" if len(orphans) > 5 else "")
        raise ArchiveError(f"refusing to archive {workspace.name}: fixer-backup-orphaned, a fixer backup has no file beside it ({shown}). "
                           "The fixed file was lost after the fix; restore it and rerun the fix (BUGS.md FIX-001).")
    from .content_parity import junk_members

    # 104.16: a junk-named file with a written reason in reports/SHIPPED_CHANGES.json stays (an author's "- Copy" file that is
    # real content, as Arkgneisis' loa_arsstation_core - Copy.ship defines a hull its ship_data.csv uses).
    explained = set(_recorded_reasons(workspace))
    junk = [name for name in junk_members(list(_collect(working))) if name not in explained]
    if junk:
        shown = ", ".join(junk[:8]) + (f" (+{len(junk) - 8} more)" if len(junk) > 8 else "")
        raise ArchiveError(f"refusing to archive {workspace.name}: junk files in working/ ({shown}). Copies, .old/~ files and desktop.ini "
                           "do not belong in a mod archive; delete them, or record why one stays with "
                           "`audit-explain WORKSPACE FILE --reason`, and rerun.")
    info = _load_lenient_json_file(working / "mod_info.json") or {}
    mod_id, name, version = info.get("id"), str(info.get("name") or workspace.name), _version_text(info.get("version"))
    licence = revival_licence(mod_id, name, policy_path)
    standing = None
    if licence.get("decision") not in ("LOCAL_ONLY", "RELEASABLE"):
        if not (standing_licence and mod_id):
            raise ArchiveError(f"no licence decision for {mod_id}: record one first (bridgeforge release-policy set {mod_id} --local-only|--releasable --reason ...).")
        # 96.6: the owner's standing decision for a live-validated revival with none. It is written to the policy only once this
        # archive is written, so a refusal below leaves release_policy.json as it was (review 2026-11-17).
        from .release import OWNER_STANDING_REASON

        standing = OWNER_STANDING_REASON.format(date=standing_licence)
        licence = {"decision": "LOCAL_ONLY", "reason": standing}
    target = Path(done_dir).expanduser().resolve() / workspace.name
    prepared = prepare_for_audit(workspace)  # a zip original is extracted beside original/, translation records copied
    gates = pre_archive_checks(workspace)  # nothing under Done/ is written before this: a refusal leaves the archive folder untouched
    if gates["problems"] and reason is None:
        raise ArchiveError(_gate_refusal(workspace, gates["problems"]))
    previous_root = previous_shipped_folder(target, working) or target / workspace.name
    previous_digests = _digest_tree(previous_root)  # taken before the previous archive is moved aside or removed
    previous_version = _previous_version(previous_root)
    previous_jars = {r: _jar_entries(previous_root / r) for r in previous_digests if r.lower().endswith(".jar")}
    replaced = None
    done_resolved, day = Path(done_dir).expanduser().resolve(), today or date.today().isoformat()
    if target.exists() and refresh:
        if target.parent != done_resolved:
            raise ArchiveError(f"refusing to replace {target}: it is not directly inside {done_resolved}.")
        if not (target / "ARCHIVE_NOTE.md").is_file():
            raise ArchiveError(f"refusing to replace {target}: it has no ARCHIVE_NOTE.md, so it is not an archive made here.")
    if target.exists() and (move_aside or refresh):
        moved_to = _move_aside(target, done_resolved, day)
        replaced = str(moved_to)
        _state["moved"] = (moved_to, target, done_resolved, day)
    if target.exists():
        raise ArchiveError(f"{target} already exists; archive into a fresh folder or pass --refresh (the old one is moved aside, never deleted).")
    folder = target / workspace.name
    files = _collect(working)
    for relative, source in files.items():
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, folder / relative)
    zip_path = target / shipped_zip_name(workspace.name, version)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative in sorted(files):
            archive.write(folder / relative, f"{workspace.name}/{relative}")
    if (workspace / "original").is_dir():
        shutil.copytree(workspace / "original", target / "original")
    # A copy of the mod with only the author's original descriptions, kept when BridgeForge wrote missing ones
    # (owner request 2026-09-28); archived beside the revival with its own zip.
    # Rebuilt from working/ now, not taken from the copy made when the descriptions were applied (Broken Star r2).
    from .descriptions import rebuild_original_descriptions_copy
    alt = rebuild_original_descriptions_copy(workspace) or workspace / "alt-original-descriptions" / workspace.name
    if alt.is_dir():
        shutil.copytree(alt, target / "alt-original-descriptions" / workspace.name)
        with zipfile.ZipFile(zip_path.with_name(f"{zip_path.stem}-original-descriptions.zip"), "w", zipfile.ZIP_DEFLATED) as archive:
            for item in sorted(p for p in alt.rglob("*") if p.is_file()):
                archive.write(item, f"{workspace.name}/{item.relative_to(alt).as_posix()}")
    kept = target / "workspace"
    kept.mkdir()
    for source_dir in (working / "reports", workspace / "reports"):
        if not source_dir.is_dir():
            continue
        for item in sorted(source_dir.iterdir()):
            wanted = item.suffix.lower() == ".md" or item.name.startswith("baseline") or (item.name in KEPT_RECORDS and source_dir.parent == working)
            if item.is_file() and wanted and not (kept / item.name).exists():
                shutil.copy2(item, kept / item.name)
    # Why each shipped file differs (audit-explain), which the note below cites; `restore-from-done` puts it back (100.25).
    if (workspace / "reports" / SHIPPED_CHANGES).is_file():
        shutil.copy2(workspace / "reports" / SHIPPED_CHANGES, kept / SHIPPED_CHANGES)

    from bridgeforge.live.live_trust import comparison_root

    original = comparison_root(workspace)  # in a pack, the mod with this id: never just the first one (106.3 B3)
    changed, added, jars_identical, jar_names = [], [], None, []
    reasons = _change_reasons(workspace)
    warnings = _missing_data_warnings(original, folder, working) + gates["warnings"] + _unproven_jars(reasons)
    if original is not None:
        for relative, source in sorted(files.items()):
            before = original / relative
            if relative.lower().endswith(".jar"):
                jar_names.append(relative)
                same = before.is_file() and _digest(before) == _digest(source)
                jars_identical = same if jars_identical is None else (jars_identical and same)
            if not before.is_file():
                added.append(relative)
            elif _digest(before) != _digest(source):
                changed.append(relative)
    status = _final_status(working / "reports" / "REVIVAL_REPORT.md")
    from .game_version import revival_build
    build = revival_build(working)
    note = _render_note(info, name, version, licence, status, changed, added, jars_identical, jar_names, original is not None,
                        zip_path.name, workspace.name, today or date.today().isoformat(), _live_line(workspace), build=build,
                        reasons=reasons, provenance=_provenance(workspace))
    diff = None
    if previous_digests:
        diff = since_previous(previous_jars, previous_digests, files)  # read before the previous archive was moved aside or removed
        note += _since_previous_section(previous_version, diff)
    if gates["problems"]:
        note += override_section(reason or "", gates["problems"])
    atomic_write_text(target / "ARCHIVE_NOTE.md", note)
    _renew_loose_copy(zip_path, done_resolved, day)
    # The mods' own changelog, beside Done/ (the repo root in use; a temp folder in tests).
    from .mod_changelog import add_entry, archived_text
    add_entry(name, archived_text(build, status), version=version,
              day=today or date.today().isoformat(), path=target.parent.parent / "MOD_CHANGELOG.md")
    if standing and mod_id:
        from .release import ReleaseError, record_policy_decision

        try:
            record_policy_decision(mod_id, local_only=True, reason=standing, policy_path=policy_path)
        except (ReleaseError, OSError) as exc:
            warnings.append(f"the standing LOCAL_ONLY decision was not written to release_policy.json ({exc}); record it with release-policy set")
            standing = None
    try:
        master = write_master_log(target.parent)
    except OSError as exc:
        master = {"error": str(exc)}
    return {"schema_version": SCHEMA_VERSION, "mode": "ARCHIVE", "archive": str(target), "files": len(files), "zip": str(zip_path),
            "replaced": replaced, "prepared": prepared, "master_log": master,
            "licence": licence.get("decision"), "licence_recorded": bool(standing), "status": status, "changed": changed, "added": added, "since_previous": diff,
            "warnings": warnings, "jars_not_proven": _unproven_jars(reasons), "jars_identical": jars_identical, "note": str(target / "ARCHIVE_NOTE.md"),
            "allowed_unexplained": {"reason": reason, "problems": gates["problems"]} if gates["problems"] else None}


def _missing_data_warnings(original: Path | None, shipped: Path, working: Path) -> list[str]:
    """`data/` files the author's original has that the archive lacks and no recorded removal explains (77.18): a warning, not a refusal."""
    if original is None:
        return []
    from .content_parity import classify_missing, open_tree
    from .removals import RemovalsError, load_removals

    try:
        removals = load_removals(working)
    except RemovalsError:
        removals = []
    with open_tree(shipped) as tree:
        missing = classify_missing(original, tree, None, removals)["MISSING"]
    if not missing:
        return []
    shown = ", ".join(missing[:5]) + (f" (+{len(missing) - 5} more)" if len(missing) > 5 else "")
    return [f"{len(missing)} data file(s) in original/ are absent from the archive and not recorded in REMOVALS.json: {shown}"]


_CONTENTS_SECTION = re.compile(r"(?ms)^## Contents[ \t]*\r?\n.*?(?=^#{1,2} |\Z)")


def write_readme_copies(target: Path) -> list[str]:
    """For each zip in an archive folder, write `<name>-with-readme.zip` holding the same files plus a `readme.txt` taken from
    ARCHIVE_NOTE.md without its Contents section, and the folder's own `readme.txt`. Replaces what
    the retired tools/copy-done-archives-with-readme.ps1 did for the whole Done/ tree, for one archive (removed in 96.5 A9)."""
    target = Path(target)
    note = (target / "ARCHIVE_NOTE.md").read_text(encoding="utf-8")
    readme = (_CONTENTS_SECTION.sub("", note).rstrip() + "\r\n").encode("utf-8")
    (target / "readme.txt").write_bytes(readme)
    written = []
    for source in sorted(target.glob("*.zip")):
        if source.stem.lower().endswith("-with-readme"):
            continue
        copy = source.with_name(source.stem + "-with-readme.zip")
        with zipfile.ZipFile(source) as original, zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as out:
            for item in original.infolist():
                if item.filename.lower() != "readme.txt":
                    out.writestr(item, read_limited(original, item.filename))
            out.writestr("readme.txt", readme)
        written.append(copy.name)
    return written


def _change_reasons(workspace: Path) -> dict[str, str]:
    """{shipped path: why it differs from original/} from every record the shipped-copy audit reads (fixer backups, jar
    patches, REVIVE.json, the escalation ledger, carried records, SHIPPED_CHANGES.json); {} when it cannot be read."""
    from bridgeforge.live.live_trust import audit_shipped

    try:
        rows = audit_shipped(workspace).get("differences") or []
    except (OSError, ValueError, AttributeError, TypeError):  # a malformed record: the note then says "no recorded reason"
        return {}
    return {row["file"]: str(row["explained_by"]) for row in rows if row.get("explained_by")}


def _unproven_jars(reasons: dict[str, str]) -> list[str]:
    """A line for each jar that only an older patch record explains, and not its content: told, never a refusal (106.3 C4)."""
    from .explain_proofs import NOT_PROVEN

    return [f"{name}: {why}" for name, why in sorted(reasons.items()) if NOT_PROVEN in why]


def _recorded_reasons(workspace: Path) -> dict[str, str]:
    """{shipped path: reason} written by `audit-explain` in reports/SHIPPED_CHANGES.json, only entries with a non-empty reason;
    {} when the file is absent or unreadable (then nothing is excused)."""
    try:
        data = json.loads((workspace / "reports" / SHIPPED_CHANGES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return {}
    return {str(name).replace("\\", "/"): entry["reason"] for name, entry in files.items()
            if isinstance(entry, dict) and isinstance(entry.get("reason"), str) and entry["reason"].strip()}


def _reason_text(reason: str | None) -> str:
    """The note's text for one file's recorded reason: one line, cut at REASON_CHARS, or a plain 'no recorded reason'."""
    text = " ".join(str(reason or "").removeprefix("explained: ").split())
    if not text or text == "None":  # an audit-explain entry without a reason reads back as "explained: None"
        return "no recorded reason"
    # The note's readers find the live date and test id by the first "live-validated <date> (test X)" in the note
    # (master_log._LIVE, revalidate_plan._NOTE_TEST): a reason must not be read as one.
    text = re.sub(r"(?i)live-validated", "live validated", text)
    return text if len(text) <= REASON_CHARS else text[:REASON_CHARS - 3].rstrip() + "..."


def _jar_sentence(jars_identical: bool | None, jar_names: list[str], changed: list[str], added: list[str],
                  reasons: dict[str, str]) -> str:
    if jars_identical:
        return ("Every jar is byte-identical to the author's: no compiled code changed, so behaviour evidence beyond the "
                "revival report's scans was not required.")
    differing = [jar for jar in jar_names if jar in changed or jar in added]
    shown = set(changed[:MAX_CHANGED_LINES]) | set(added[:MAX_ADDED_LINES])
    # A jar past the listed lines has no reason beside it: name it as one without (review 2026-12-21).
    bare = [jar for jar in differing if not reasons.get(jar) or jar not in shown]
    if differing and not bare:
        return f"{len(differing)} jar(s) differ from the original; the reason recorded for each is beside it above."
    return ("At least one jar differs from the original" + (f"; no reason is recorded for {', '.join(f'`{j}`' for j in bare)}" if bare else "")
            + ": see the revival report for how it was rebuilt and tested.")


def _provenance(workspace: Path) -> str:
    """original/PROVENANCE.txt: what original/ holds when it is not the author's download (Vacuum, 2026-12-27), or ""."""
    path = workspace / "original" / PROVENANCE
    return " ".join(path.read_text(encoding="utf-8", errors="replace").split()) if path.is_file() else ""


def _render_note(info: dict, name: str, version: str, licence: dict, status: str | None, changed: list[str], added: list[str],
                 jars_identical: bool | None, jar_names: list[str], has_original: bool, zip_name: str, folder: str, today: str, live_line: str = "",
                 build: str | None = None, reasons: dict[str, str] | None = None, provenance: str = "") -> str:
    reasons = reasons or {}
    author = str(info.get("author") or "").strip() or "not named in the mod"
    local = licence.get("decision") == "LOCAL_ONLY"
    # The build the mod was revived for (96.5 A1: every note said 0.98a-RC8); mod_changelog.NOTE_BUILD reads it back.
    revival = f"Revival for Starsector {build}" if build else "Revival"
    lines = [f"# {name} {version}: archive note", "", f"**Original author: {author}.** {revival}: BridgeForge by Exxec.", ""]
    if local:
        lines += ["## Status: local archive only, not for publication", "",
                  f"Recorded in BridgeForge's `release_policy.json` as `LOCAL_ONLY`: {licence.get('reason') or 'no reason recorded'}.",
                  "Do not upload or redistribute this copy.", ""]
    else:
        lines += ["## Status: releasable", "", f"Recorded in `release_policy.json` as `RELEASABLE`: {licence.get('reason') or 'no reason recorded'}.", ""]
    lines += [f"Revival report status: **{status or 'none recorded'}** (archived {today}).", ""]
    if live_line:
        lines += [live_line, ""]
    lines += ["## What changed from the comparison copy" if provenance else "## What changed from the original", ""]
    if provenance:
        lines += [provenance, ""]
    if not has_original:
        lines.append("`original/` holds no unpacked mod (only the download as archives, or nothing), or several and none with this mod's id, so the changes cannot be "
                     "listed file by file here; see `workspace/REVIVAL_REPORT.md`.")
    else:
        lines.append(f"{len(changed)} shipped file(s) changed and {len(added)} added, compared byte for byte with `original/`:")
        # Each line names its recorded reason (100.25: Outer Rim Alliance's note sent the reader to a revival report that never
        # named its jar; the reason was in SHIPPED_CHANGES.json and the escalation sheet).
        lines += [f"- changed: `{item}`: {_reason_text(reasons.get(item))}" for item in changed[:MAX_CHANGED_LINES]]
        lines += [f"- added: `{item}`: {_reason_text(reasons.get(item))}" for item in added[:MAX_ADDED_LINES]]
        if jar_names:
            lines += ["", _jar_sentence(jars_identical, jar_names, changed, added, reasons)]
    lines += ["", "See `workspace/REVIVAL_REPORT.md` for every change with its evidence"
              + (", and `workspace/SHIPPED_CHANGES.json` for each recorded reason in full." if reasons else "."), "", "## Contents", "",
              f"- `{folder}/` - the mod folder, ready to drop into `mods/`.", f"- `{zip_name}` - the same folder, zipped.",
              "- `original/` - " + ("the comparison copy, not the author's download; see `original/PROVENANCE.txt`." if provenance
                                    else "the download as received, unmodified."),
              "- `workspace/` - revival report, plan, baselines and the workspace's own reports.", ""]
    return "\n".join(lines)
