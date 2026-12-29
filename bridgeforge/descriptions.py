"""`bridgeforge descriptions sheet|apply` (ROADMAP P15 item 31.5).

The owner writes (or reviews drafted) codex descriptions for entries a mod never had. 2026-09-28 did it with
scratchpad scripts; this is that workflow:

- `sheet QUEUE` writes DESCRIPTIONS_NEEDED.csv: every hull, weapon and ship system still missing a description,
  checked live against the current files, with the name, role/size and tech/manufacturer from the mod's own data.
- `apply WORKSPACE DRAFT.md` adds the rows of a reviewed draft table (`| \\`id\\` | TYPE | text |`) to
  working/data/strings/descriptions.csv, keeping its line endings. Owner request 2026-09-28: crafted text is never
  passed off as the author's, so it also writes working/BRIDGEFORGE_CREDITS.txt (original author first, every crafted
  id listed) and alt-original-descriptions/<Mod>/, the mod with only the author's descriptions (the author's
  descriptions.csv is kept once in scratch/descriptions.csv.pre-bf-crafted).
"""
from __future__ import annotations

from .safeio import atomic_write_text, safe_rmtree

import csv
import io
import re
import shutil
from pathlib import Path

from .copy_drift import _collect
from bridgeforge.scan.scanner import _load_lenient_json_file

SHEET_FILE = "DESCRIPTIONS_NEEDED.csv"
CREDITS_FILE = "BRIDGEFORGE_CREDITS.txt"
ORIGINAL_BACKUP = "descriptions.csv.pre-bf-crafted"
# RC8 starsector-core/data/strings/descriptions.csv header (read 2026-09-29).
VANILLA_DESCRIPTIONS_HEADER = "id,type,text1,text2,text3,text4,text5,notes"
# An optional fourth column names the row's source (`descriptions draft`): version/sibling rows are the author's own text.
_ROW = re.compile(r"\|\s*`([^`]+)`\s*\|\s*([A-Z_]+)\s*\|\s*(.+?)\s*(?:\|\s*((?:version|sibling|crafted)(?::[^|]*)?)\s*)?\|\s*$")


class DescriptionsError(ValueError):
    pass


def rebuild_original_descriptions_copy(workspace: Path) -> Path | None:
    """alt-original-descriptions/<Mod>/: the current working copy with the author's own descriptions.csv (from
    scratch/descriptions.csv.pre-bf-crafted) and no credits file. Rebuilt from working/ every time, so a later fix
    reaches it: Broken Star r2's jar fix (2026-09-29) was missing from the author-only zip because the copy had
    been taken once, when the descriptions were applied. None when no crafted descriptions were ever applied."""
    workspace = Path(workspace)
    working = workspace / "working"
    backup = workspace / "scratch" / ORIGINAL_BACKUP
    if not backup.is_file() or not working.is_dir():
        return None
    alt = workspace / "alt-original-descriptions" / workspace.name
    if alt.exists():
        safe_rmtree(alt, [workspace])
    for relative, source in _collect(working).items():
        if relative == CREDITS_FILE:
            continue
        (alt / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, alt / relative)
    (alt / "data" / "strings").mkdir(parents=True, exist_ok=True)
    current = working / "data" / "strings" / "descriptions.csv"
    (alt / "data" / "strings" / "descriptions.csv").write_bytes(_author_rows(
        backup.read_bytes(), current.read_bytes() if current.is_file() else b"", {(cid, kind.upper()) for cid, kind in _crafted_from_credits(working)}))
    return alt


def _author_rows(saved: bytes, current: bytes, crafted: set[tuple[str, str]]) -> bytes:
    """The author's descriptions as they read now: `current` without the rows whose id and type the saved author file lacks. The saved
    file was copied as it stood when the descriptions were applied, so a later repair of the author's rows never reached the
    author-only copy (106.3 B17). A row the credits file calls `crafted`, or whose saved text was blank, holds our words now: it is
    taken as saved. The saved file is still what is copied when nothing but added rows differ, or when `current` cannot be read as a CSV."""
    if current.startswith(saved):
        return saved
    try:
        before = _records(saved.decode("utf-8-sig"))
        theirs = {key for key, _lines, _text in before}
        now = _records(current.decode("utf-8-sig"))
    except (UnicodeDecodeError, csv.Error, ValueError):
        return saved
    if not theirs <= {key for key, _lines, _text in now} | {None}:
        return saved  # an author's row is not in the current file under its own id: a repair does not take rows away
    as_saved = {key: "" for key, _lines, text in before if key is not None and (key in crafted or not text)}
    for key, lines, _text in before:
        if key in as_saved:
            as_saved[key] += lines if lines.endswith("\n") else lines + ("\r\n" if b"\r\n" in current else "\n")
    rows, placed = [], set()
    for key, lines, _text in now:
        if key in as_saved:
            rows.append("" if key in placed else as_saved[key])
            placed.add(key)
        elif key is None or key in theirs:
            rows.append(lines)
    return (b"\xef\xbb\xbf" if current.startswith(b"\xef\xbb\xbf") else b"") + "".join(rows).encode("utf-8")


def _records(text: str) -> list[tuple[tuple[str, str] | None, str, bool]]:
    """((id, TYPE), the record's own lines, whether a text column is filled) for each record of a descriptions.csv; None for the header, a blank or a commented row."""
    lines = io.StringIO(text, newline="\n").readlines()
    reader = csv.reader(iter(lines))
    header = [cell.strip() for cell in next(reader)] if lines else []
    if "id" not in header:
        raise ValueError("no id column")
    id_column, type_column = header.index("id"), header.index("type") if "type" in header else 1
    text_columns = [index for index, name in enumerate(header) if name.startswith("text")]
    records: list[tuple[tuple[str, str] | None, str, bool]] = [(None, "".join(lines[:reader.line_num]), True)]
    start = reader.line_num
    for row in reader:
        cid = row[id_column].strip() if len(row) > id_column else ""
        key = (cid, row[type_column].strip().upper() if len(row) > type_column else "") if cid and not cid.startswith("#") else None
        records.append((key, "".join(lines[start:reader.line_num]), any(row[index].strip() for index in text_columns if index < len(row))))
        start = reader.line_num
    return records


def _index(path: Path) -> dict[str, dict]:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return {r.get("id", ""): r for r in csv.DictReader(handle)}
    except OSError:
        return {}


def build_sheet(queue: Path, vanilla_core: Path | None) -> dict:
    from .models import ScanResult, TargetProfile
    from .report_status import report_status
    from bridgeforge.scan.scanner import _scan_description_missing

    queue = Path(queue).expanduser().resolve()
    rows = []
    for workspace in sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file()):
        working = workspace / "working"
        if report_status(working / "reports" / "REVIVAL_REPORT.md") == "SUPERSEDED":
            continue
        result = ScanResult(input_path=working, target=TargetProfile())
        _scan_description_missing(working, result, vanilla_core)
        sources = {**_index(working / "data" / "shipsystems" / "ship_systems.csv"), **_index(working / "data" / "weapons" / "weapon_data.csv"),
                   **_index(working / "data" / "hulls" / "ship_data.csv")}
        for finding in result.findings:
            if finding.id != "description-missing":
                continue
            for item in finding.evidence:
                if ":" not in item:
                    continue
                kind, cid = item.split(":", 1)
                source = sources.get(cid) or {}
                rows.append({"mod": workspace.name, "kind": kind, "id": cid, "name": source.get("name", ""),
                             "role/size": source.get("designation") or source.get("size") or "",
                             "tech/manufacturer": source.get("tech/manufacturer", ""), "description": ""})
    out = queue / SHEET_FILE
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["mod", "kind", "id", "name", "role/size", "tech/manufacturer", "description"])
        writer.writeheader()
        writer.writerows(rows)
    return {"entries": len(rows), "mods": len({r["mod"] for r in rows}), "path": str(out)}


def parse_draft(path: Path) -> list[tuple[str, str, str]]:
    return [(m.group(1), m.group(2), m.group(3)) for line in Path(path).read_text(encoding="utf-8").splitlines() if (m := _ROW.match(line))]


def parse_draft_sources(path: Path) -> dict[tuple[str, str], str | None]:
    """{(id, TYPE): source} for each draft row; None when the row has no source column (a hand-written draft)."""
    return {(m.group(1), m.group(2)): (m.group(4).strip() if m.group(4) else None) for line in Path(path).read_text(encoding="utf-8").splitlines() if (m := _ROW.match(line))}


def stray_columns(path: Path) -> list[str]:
    """The rows whose text holds a `|`: a column `_ROW` does not know (a note, a misspelt source), which would go into the codex text."""
    return [f"{cid} {kind}: {text}" for cid, kind, text in parse_draft(path) if "|" in text]


def _credits(working: Path, crafted: list[tuple[str, str]]) -> None:
    from .game_version import revival_build

    info = _load_lenient_json_file(working / "mod_info.json") or {}
    # The build the mod was revived for, not a fixed RC8: Scrapyard Armories revived for 0.98.5a-RC7 was credited
    # "for 0.98a-RC8" (ROADMAP-3 item 92.16, 2026-11-16); no build named means no build claimed (96.5 A1).
    build = revival_build(working)
    lines = [f"{info.get('name', working.parent.name)}: BridgeForge revival credits", "",
             f"Original mod: {info.get('author') or 'see the mod itself'}. All original art, code and text belong to the original author(s).",
             f"{'Revival for Starsector ' + build if build else 'Revival'}: BridgeForge by Exxec.", "",
             "Crafted descriptions (not original)", "-----------------------------------",
             "The codex descriptions for the entries below were missing from the original mod. They were written for",
             "this revival from the mod's own lore, names and roles, and are not the author's text.",
             "A copy of the mod with only the author's original descriptions is kept beside this revival",
             "(alt-original-descriptions/).", ""]
    lines += [f"- {kind:12} {cid}" for cid, kind in crafted] + [""]
    atomic_write_text(working / CREDITS_FILE, "\r\n".join(lines), newline="")  # as written: write_text made each line end CR CR LF


def _crafted_from_credits(working: Path) -> list[tuple[str, str]]:
    path = working / CREDITS_FILE
    if not path.is_file():
        return []
    return [(m.group(2), m.group(1)) for line in path.read_text(encoding="utf-8").splitlines() if (m := re.match(r"- (\S+)\s+(\S+)$", line))]


def apply_draft(workspace: Path, draft: Path) -> dict:
    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    target = working / "data" / "strings" / "descriptions.csv"
    rows = parse_draft(draft)
    if not rows:
        raise DescriptionsError(f"{draft} has no `| \\`id\\` | TYPE | text |` rows.")
    stray = stray_columns(draft)
    if stray:
        raise DescriptionsError(f"{draft}: a fourth column must be `crafted`, `version: <Mod>` or `sibling: <Mod>`, and a text has no `|`: " + "; ".join(stray[:10]))
    if not target.is_file():
        # A mod with no descriptions.csv (8 of 62 on 2026-09-29, e.g. OMEGAslaught): RC8 merges mods'
        # descriptions.csv by id, so start one with vanilla's own header. The author's version is then that
        # header-only file, exactly what the author shipped: no descriptions.
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(VANILLA_DESCRIPTIONS_HEADER + "\n", encoding="utf-8")
    backup = workspace / "scratch" / ORIGINAL_BACKUP
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)
    raw = target.read_bytes()
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    header = next(csv.reader(io.StringIO(text)))
    # Keyed by id AND type: Junk Pirates' drone ids are both a hull (SHIP row) and a ship system (2026-09-29).
    type_col = header.index("type") if "type" in header else 1
    existing = {(r[0], r[type_col].strip().upper() if len(r) > type_col else "") for r in csv.reader(io.StringIO(text)) if r}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator=newline)
    added = []
    for cid, kind, body in rows:
        if (cid, kind) in existing:
            continue
        row = [""] * len(header)
        row[header.index("id")], row[header.index("type")], row[header.index("text1")] = cid, kind, body
        writer.writerow(row)
        added.append((cid, kind))
    joined = text + ("" if text.endswith(("\n", "\r\n")) else newline) + out.getvalue()
    target.write_bytes((b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b"") + joined.encode("utf-8"))
    crafted = _crafted_from_credits(working)
    sources = parse_draft_sources(draft)
    # A row copied from another version or a sibling mod (draft source column) is the author's text, not crafted.
    crafted += [item for item in added if item not in crafted and (sources.get(item) or "crafted").startswith("crafted")]
    _credits(working, crafted)
    alt = rebuild_original_descriptions_copy(workspace)
    return {"added": [cid for cid, _ in added], "skipped_existing": [cid for cid, kind, _ in rows if (cid, kind) in existing],
            "credits": str(working / CREDITS_FILE), "alternative": str(alt)}
