"""`Done/MASTER_LOG.md` and `.csv`, regenerated after `record --archive` / `archive` (ROADMAP item 65).

This is `Done/make_master_log.py` (a gitignored local script, 2026-10-11) as a package function. Read-only on every archive.
Sources, per archived mod folder: ARCHIVE_NOTE.md (author, status, archived date, live-validated date and test id,
changed-file counts), the mod folder's own mod_info.json (name and release version), the release zips beside it, and
workspace/REVIVAL_REPORT.md (the version headlines). The dated timeline is the repo's MOD_CHANGELOG.md, and the sets-aside
(`Done/_*` folders, including `_replaced-<date>`). Nothing is guessed: a field the archive does not record is a dash.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from bridgeforge.jsonl_log import read_records
from bridgeforge.scan.scan_json import _load_lenient_json_file

DASH = "-"
FIELDS = ["mod", "release_version", "archived", "live_validated", "status", "author", "policy", "files_vs_original",
          "what_was_done", "release_zips", "folder"]
# The whole generated archive line, any build since 96.5 A1 (2026-11-17) or none; a hand-written line that merely mentions
# archiving ("re-revived and archived after the save-crash fix") is a note to keep.
GENERIC = re.compile(r"^revived (?:for \S+ )?and archived \([^)]*\)$", re.I)
_STATUS = re.compile(r"Revival report status: \*\*([A-Z_]+)\*\* \(archived (\d{4}-\d\d-\d\d)\)")
_LIVE = re.compile(r"(?i)live-validated (\d{4}-\d\d-\d\d)(?: \(test ([\w.-]+)\))?")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _version_shown(version) -> str:
    """A mod_info `version`: a string as written, or the {major, minor, patch} object joined with dots."""
    if isinstance(version, str):
        return version
    if isinstance(version, dict):
        parts = {key: str(value).strip("\"' ") for key, value in version.items() if key in ("major", "minor", "patch")}
        return ".".join(parts[key] for key in ("major", "minor", "patch") if key in parts) or DASH
    return DASH


def _mod_info(folder: Path) -> tuple[str, str]:
    """(name, version) from the first mod_info.json one or two levels down."""
    found = sorted(folder.glob("*/mod_info.json")) or sorted(folder.glob("*/*/mod_info.json"))
    for path in found:
        if "original" in path.parts or "workspace" in path.parts:
            continue
        # The file's own top-level fields: a regex over the text took the first "name" and "version" anywhere, which in a mod_info that lists
        # its dependencies first is LazyLib's (17 archives were shown as "LazyLib" with LazyLib's version, found 2026-10-12).
        info = _load_lenient_json_file(path)
        if not isinstance(info, dict):
            continue
        name = info.get("name") if isinstance(info.get("name"), str) else None
        shown = _version_shown(info.get("version"))
        return (name.strip() if name else DASH), shown
    return DASH, DASH


def _headlines(folder: Path) -> list[str]:
    text = _read(folder / "workspace" / "REVIVAL_REPORT.md")
    out = []
    for match in re.finditer(r"^## ([^\n]+?) \((\d{4}-\d\d-\d\d)\)[^\n]*\n+(.+?)(?:\n\n|\Z)", text, re.M | re.S):
        body = " ".join(match.group(3).split())
        if body and not body.startswith(("Version ", "READY_FOR", "LIVE_")):
            out.append(f"{match.group(1)} ({match.group(2)}): {body}")
    return out


def _live_record(operation: Path, folder_name: str) -> tuple[str, str]:
    """(date, test id) of the last PASS in In operation/<folder>/reports/live_runs.jsonl, or ('', ''). For `last_pass_mods`."""
    last = ("", "")
    for entry in read_records(operation / folder_name / "reports" / "live_runs.jsonl").records:
        if entry.get("verdict") == "PASS":
            last = (str(entry.get("date", "")), str(entry.get("test_id", "")))
    return last


def _last_pass(operation: Path, folder_name: str, version: str) -> str:
    """"2026-12-20 (RC10LV-G17, 0.98.5a-RC10)": the last PASS in In operation/<folder>/reports/live_runs.jsonl and the build it ran on, or ''.
    It also says when that PASS does not stand for the archive's `version` as it is (106.3): another version was tested, the same files
    failed later (as `live_status` judges it), a later line cannot be read, or the run was not bound to its files. Nothing is hashed: this
    runs over all of Done/ after every archive."""
    from bridgeforge.jsonl_log import unreadable_after
    from bridgeforge.live.live_trust import _tested_version, tested_build

    log = operation / folder_name / "reports" / "live_runs.jsonl"
    runs = read_records(log).records
    index = max((i for i, run in enumerate(runs) if run.get("verdict") == "PASS"), default=None)
    if index is None:
        return ""
    last = runs[index]
    tested = _tested_version(last)
    failed = [r for r in runs[index + 1:] if r.get("verdict") == "FAIL" and r.get("shipped_sha256") and r.get("shipped_sha256") == last.get("shipped_sha256")]
    says = [str(last.get("test_id", "")), tested_build(operation / folder_name, last) or "build not recorded",
            f"tested as version {tested}" if tested and version != DASH and tested != version else "",
            "not bound to its files" if last.get("provenance") == "UNKNOWN" else "",
            f"THE SAME FILES FAILED LATER in {failed[-1].get('test_id')}" if failed else "",
            "a later run's line is unreadable" if unreadable_after(log, index) else ""]
    return f"{last.get('date', '')} ({', '.join(part for part in says if part)})"


def _norm(text: str) -> str:
    text = re.sub(r"\[BF[^\]]*\]|\(.*?\)", " ", text)
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _changelog_notes(mod: str, folder: str, version: str, events: list[tuple[str, str]]) -> list[str]:
    keys = {_norm(mod), _norm(folder)} - {""}
    notes = []
    for day, text in events:
        match = re.match(r"\*\*(.+?)\*\*\s+(\S+?):\s*(.*)$", text)
        if match and not GENERIC.search(match.group(3).strip()) and _norm(match.group(1)) in keys and match.group(2) == version:
            notes.append(f"{day}: {match.group(3)}")
    return notes


def _files_vs_original(note: str) -> str:
    counts = re.search(r"(\d+) shipped file\(s\) changed and (\d+) added", note)
    removed = len(re.findall(r"^- removed: ", note, re.M))
    if counts:
        return f"{counts.group(1)} changed, {counts.group(2)} added" + (f", {removed} removed" if removed else "")
    return "none (author's files byte for byte)" if "byte-identical" in note or "byte for byte" in note else DASH


def _live_text(note: str, status: re.Match | None, recorded: str) -> str:
    if recorded:
        return recorded
    live = _LIVE.search(note)
    if live:
        return f"{live.group(1)} ({live.group(2)})" if live.group(2) else f"{live.group(1)} (archive note)"
    if status and status.group(1) == "LIVE_VALIDATED":
        return "yes (date not recorded)"
    return "not recorded" if status else DASH


def archive_row(folder: Path, events: list[tuple[str, str]], operation: Path) -> dict | None:
    note = _read(folder / "ARCHIVE_NOTE.md")
    if not note:
        return None
    heading = note.splitlines()[0].lstrip("# ").strip()
    title = re.sub(r":\s*archive (note|snapshot).*$", "", heading)
    name, version = _mod_info(folder)
    author = re.search(r"\*\*Original author: (.+?)\.\*\*", note)
    status = _STATUS.search(note)
    policy = re.search(r"`release_policy\.json` as `([A-Z_]+)`", note)
    snapshot = re.search(r"archive snapshot \((\d{4}-\d\d-\d\d)\)", heading)
    mod_name = name if name != DASH else title
    done = _changelog_notes(mod_name, folder.name, version, events) or _headlines(folder)
    return {
        "folder": folder.name, "mod": mod_name, "release_version": version,
        "release_zips": "; ".join(sorted(p.name for p in folder.glob("*.zip") if "-with-readme" not in p.name)) or DASH,
        "archived": status.group(2) if status else (snapshot.group(1) if snapshot else DASH),
        "live_validated": _live_text(note, status, _last_pass(operation, folder.name, version)),
        "status": status.group(1) if status else DASH, "author": author.group(1) if author else DASH,
        "policy": policy.group(1) if policy else DASH, "files_vs_original": _files_vs_original(note),
        "what_was_done": " | ".join(done) if done else _revived_for(note) + " (see workspace/REVIVAL_REPORT.md)",
    }


def _revived_for(note: str) -> str:
    """"Revived for 0.98.5a-RC7", as the note's credit line says, read as `seed_from_archives` reads it; the notes written while
    RC8 was the only target keep "RC8", and a credit line naming no build gives "Revived"."""
    from bridgeforge.mod_changelog import build_label, note_build

    build = note_build(note)
    return f"Revived for {build_label(build)}" if build else "Revived"


def _set_aside(done: Path) -> list[dict]:
    rows = []
    for parent in sorted(p for p in done.glob("_*") if p.is_dir()):
        for item in sorted(parent.iterdir()):
            note = _read(item / "ARCHIVE_NOTE.md") if item.is_dir() else ""
            title = re.sub(r":\s*archive (note|snapshot).*$", "", note.splitlines()[0].lstrip("# ").strip()) if note else DASH
            status = _STATUS.search(note)
            rows.append({"where": f"{parent.name}/{item.name}", "archive_note_title": title,
                         "archived": status.group(2) if status else DASH, "status": status.group(1) if status else DASH})
    return rows


def _timeline(changelog: Path) -> list[tuple[str, str]]:
    from bridgeforge.mod_changelog import merged_text

    # The file and its pending mod-changelog.d/ fragments (96.5 A7).
    text = merged_text(changelog) if changelog.is_file() or changelog.parent.joinpath("mod-changelog.d").is_dir() else ""
    day, out = "", []
    for line in text.splitlines():
        if line.startswith("## "):
            day = line[3:].strip()
        elif line.startswith("- ") and day:
            out.append((day, line[2:].strip()))
    return out


def _render(rows: list[dict], events: list[tuple[str, str]], old: list[dict], without_note: list[str]) -> str:
    live = sum(1 for r in rows if r["status"] == "LIVE_VALIDATED")
    lines = ["# Done/ master log", "",
             "Every mod archived here: its release version, when it was archived and live-validated, what was done to it, and how far its",
             "files differ from the author's. Regenerated by `bridgeforge` after `record --archive` and `archive` (`master_log.py`), from",
             "each archive's own `ARCHIVE_NOTE.md`, mod folder and revival report; a dash means the archive does not record it.", "",
             f"**{len(rows)} archived mods**, {live} live-validated, {len(rows) - live} archived before a live run (status shows which).",
             "A sortable copy with every column is in `MASTER_LOG.csv`.",
             *([f"Not listed, because they hold no ARCHIVE_NOTE.md ({len(without_note)}): {', '.join(without_note)}."] if without_note else []), "", "## 1. Archived mods (A to Z)", "",
             "| Mod | Release version | Archived | Live-validated (last PASS) | Status at archiving | Files vs original | What was done |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        done = r["what_was_done"].replace("|", "/")
        lines.append(f"| {r['mod']} | {r['release_version']} | {r['archived']} | {r['live_validated']} | {r['status']} | "
                     f"{r['files_vs_original']} | {done[:600]} |")
    lines += ["", "## 2. Timeline of bigger updates (from MOD_CHANGELOG.md, newest first)", ""]
    current = ""
    for day, text in events:
        if day != current:
            lines += ["", f"### {day}", ""]
            current = day
        lines.append(f"- {text}")
    lines += ["", "## 3. Earlier archives set aside (kept, not deleted)", "",
              "| Where | What it was | Archived | Status |", "| --- | --- | --- | --- |"]
    lines += [f"| `{r['where']}` | {r['archive_note_title']} | {r['archived']} | {r['status']} |" for r in old]
    lines.append("")
    return "\n".join(lines)


def write_master_log(done: Path, changelog: Path | None = None, operation: Path | None = None) -> dict:
    """Rewrite MASTER_LOG.md and MASTER_LOG.csv in `done`. `changelog` defaults to MOD_CHANGELOG.md beside Done/, `operation`
    to In operation/ beside it. Returns the counts."""
    done = Path(done)
    changelog = Path(changelog) if changelog else done.parent / "MOD_CHANGELOG.md"
    operation = Path(operation) if operation else done.parent / "In operation"
    events = _timeline(changelog)
    found = {p.name: archive_row(p, events, operation) for p in sorted(done.iterdir()) if p.is_dir() and not p.name.startswith("_")}
    rows = [row for row in found.values() if row]
    without_note = [name for name, row in found.items() if not row]
    rows.sort(key=lambda r: (r["mod"].lower(), r["archived"]))
    old = _set_aside(done)
    with (done / "MASTER_LOG.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    (done / "MASTER_LOG.md").write_text(_render(rows, events, old, without_note), encoding="utf-8")
    return {"mods": len(rows), "live_validated": sum(1 for r in rows if r["status"] == "LIVE_VALIDATED"),
            "timeline": len(events), "set_aside": len(old), "without_note": len(without_note)}
