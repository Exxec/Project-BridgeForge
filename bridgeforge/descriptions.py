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

from .safeio import atomic_write_text, free_name, safe_rmtree

import csv
import io
import os
import re
import shutil
from pathlib import Path

from .copy_drift import _collect
from .game_csv import loader_rows, loader_table
from bridgeforge.scan.scanner import _load_lenient_json_file

SHEET_FILE = "DESCRIPTIONS_NEEDED.csv"
CREDITS_FILE = "BRIDGEFORGE_CREDITS.txt"
ORIGINAL_BACKUP = "descriptions.csv.pre-bf-crafted"
# RC8 starsector-core/data/strings/descriptions.csv header (read 2026-09-29).
VANILLA_DESCRIPTIONS_HEADER = "id,type,text1,text2,text3,text4,text5,notes"
# An optional fourth column names the row's source (`descriptions draft`): version/sibling rows are the author's own text, and
# the file they stand in follows in backquotes. A sheet written before 2026-12-29 names no file.
_ROW = re.compile(r"\|\s*`([^`]+)`\s*\|\s*([A-Z_]+)\s*\|\s*(.+?)\s*(?:\|\s*((?:version|sibling|crafted)(?::[^|`]*)?)\s*(?:`([^|`]+)`)?\s*)?\|\s*$")


_RULE = re.compile(r"\s*\|[\s:|-]*-[\s:|-]*$")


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
        return {r.get("id", ""): r for r in loader_rows(path.read_bytes().decode("utf-8-sig", errors="replace"))}
    except OSError:
        return {}


def _written_texts(sheet: Path) -> dict[tuple[str, str, str], str]:
    """{(mod, kind, id): the description a person filled in} of an earlier sheet: writing a new one erased them (106.3)."""
    if not sheet.is_file():
        return {}
    try:
        rows = loader_rows(sheet.read_bytes().decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise DescriptionsError(f"{sheet} is not UTF-8 ({exc}), so the descriptions in it cannot be carried over; save it as UTF-8 or move it away.") from exc
    return {(row.get("mod") or "", row.get("kind") or "", row.get("id") or ""): text for row in rows if (text := row.get("description") or "").strip()}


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
    written = _written_texts(out)
    rows = [{**row, "description": written.get((row["mod"], row["kind"], row["id"]), "")} for row in rows]
    if written.keys() - {(row["mod"], row["kind"], row["id"]) for row in rows}:
        shutil.copy2(out, free_name(out.with_suffix(".previous.csv")))  # a text whose entry is not listed any more: its words are kept there
    sheet = io.StringIO()
    writer = csv.DictWriter(sheet, fieldnames=["mod", "kind", "id", "name", "role/size", "tech/manufacturer", "description"])
    writer.writeheader()
    writer.writerows(rows)
    atomic_write_text(out, sheet.getvalue(), newline="")
    return {"entries": len(rows), "mods": len({r["mod"] for r in rows}), "path": str(out)}


def parse_draft(path: Path) -> list[tuple[str, str, str]]:
    return [(m.group(1), m.group(2), m.group(3)) for line in Path(path).read_text(encoding="utf-8").splitlines() if (m := _ROW.match(line))]


def parse_draft_sources(path: Path) -> dict[tuple[str, str], str | None]:
    """{(id, TYPE): source} for each draft row; None when the row has no source column (a hand-written draft)."""
    return {(m.group(1), m.group(2)): (m.group(4).strip() if m.group(4) else None) for line in Path(path).read_text(encoding="utf-8").splitlines() if (m := _ROW.match(line))}


def _source_files(path: Path) -> dict[tuple[str, str], Path]:
    """{(id, TYPE): the descriptions.csv a version or sibling row was found in}, for the rows that name one, also one now called `crafted`."""
    return {(m.group(1), m.group(2)): Path(m.group(5).strip()) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if (m := _ROW.match(line)) and m.group(5)}


def unread_rows(path: Path) -> list[str]:
    """The table lines of a draft that are no row `_ROW` can read (`ship` for `SHIP`, an id without backquotes, a blank before the
    first `|`). They were passed over in silence, and the draft's other rows applied (106.3)."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    ruled = {number for number, line in enumerate(lines) if _RULE.match(line)}  # the |---| line, and the header over it
    return [f"line {number + 1}: {line.strip()[:80]}" for number, line in enumerate(lines)
            if line.lstrip().startswith("|") and not _ROW.match(line) and number not in ruled and number + 1 not in ruled]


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
    return [(m.group(2), m.group(1)) for line in path.read_text(encoding="utf-8").splitlines() if (m := re.match(r"- (\S+)\s+(.+?)\s*$", line))]


def _unrepeated(rows: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """The draft's rows, a row written twice alike once. Two rows of one id and type stop the game at start-up (RC8-97), and which of
    two texts is meant is for a person to say."""
    unique = list(dict.fromkeys(rows))
    keys = [(cid, kind) for cid, kind, _text in unique]
    twice = sorted({f"{cid} {kind}" for cid, kind in keys if keys.count((cid, kind)) > 1})
    if twice:
        raise DescriptionsError(f"the draft has more than one text for {', '.join(twice[:10])}; keep one row of each.")
    return unique


def _copied_cells(file: Path, cid: str, kind: str, preview: str, header: list[str]) -> dict[str, str]:
    """The author's whole row from `file`. The sheet shows its first text on one line; writing that lost the paragraphs, and a ship
    system's short line, which stands in text3 (106.3 A6)."""
    from .descriptions_draft import _clean_text
    from .sibling_assets import _read_rows, lost_character

    found = [row for row in _read_rows(file) if row.get("id") == cid and row.get("type", "").upper() == kind]
    if not found:
        raise DescriptionsError(f"{cid} {kind}: {file} no longer has this row; write a new draft.")
    row = found[0]
    if _clean_text(row.get("text1", "")) != preview:
        raise DescriptionsError(f"{cid} {kind}: the text in the draft is not the one in {file}. A copied row is taken whole from that file: "
                                "write a new draft, or put `crafted` in the source column to use the text as you changed it.")
    if lost_character(row):
        raise DescriptionsError(f"{cid} {kind}: the row in {file} holds a lost character (U+FFFD); convert that file first.")
    lacking = [column for column, value in row.items() if value and column != "notes" and column not in header]
    if lacking:
        raise DescriptionsError(f"{cid} {kind}: the row fills {', '.join(lacking)}, which this mod's descriptions.csv has no column for.")
    return row


def _unchanged_from_author(file: Path, cid: str, kind: str, text: str) -> bool:
    """A row called `crafted` that still holds the author's text, by the file named behind it: it is the author's, and credited so."""
    from .descriptions_draft import _clean_text
    from .sibling_assets import _read_rows

    return any(row.get("id") == cid and row.get("type", "").upper() == kind and _clean_text(row.get("text1", "")) == text for row in _read_rows(file))


def _read_target(target: Path) -> tuple[bytes, str]:
    """descriptions.csv as it is. A mod with none (8 of 62 on 2026-09-29, e.g. OMEGAslaught) gets vanilla's own header: RC8 merges
    mods' descriptions.csv by id. The author's version is then that header-only file, exactly what the author shipped: no descriptions."""
    raw = target.read_bytes() if target.is_file() else (VANILLA_DESCRIPTIONS_HEADER + os.linesep).encode()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DescriptionsError(f"{target} is not UTF-8 ({exc}); convert it first (`fix --finding data-file-not-utf8`).") from exc
    open_quote = loader_table(text).open_quote
    if open_quote is not None:
        raise DescriptionsError(f"{target}: a quote is still open at the end (the last one is on line {open_quote}), and the game would not read a row "
                                "after it; close it first.")
    return raw, text


def apply_draft(workspace: Path, draft: Path) -> dict:
    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    target = working / "data" / "strings" / "descriptions.csv"
    rows = _unrepeated(parse_draft(draft))
    unread = unread_rows(draft)
    if unread:
        raise DescriptionsError(f"{draft}: not a `| \\`id\\` | TYPE | text |` row (the id in backquotes, the type in capitals): " + "; ".join(unread[:10]))
    if not rows:
        raise DescriptionsError(f"{draft} has no `| \\`id\\` | TYPE | text |` rows.")
    stray = stray_columns(draft)
    if stray:
        raise DescriptionsError(f"{draft}: a fourth column must be `crafted`, `version: <Mod>` or `sibling: <Mod>`, and a text has no `|`: " + "; ".join(stray[:10]))
    raw, text = _read_target(target)
    newline = "\r\n" if "\r\n" in text else "\n"
    header = next(csv.reader(io.StringIO(text)))
    columns = [column.strip() for column in header]
    # Keyed by id AND type: Junk Pirates' drone ids are both a hull (SHIP row) and a ship system (2026-09-29).
    existing = {(row.get("id", "").strip(), row.get("type", "").strip().upper()) for row in loader_rows(text)}
    sources, files = parse_draft_sources(draft), _source_files(draft)
    texts = {(cid, kind): body for cid, kind, body in rows}
    called_crafted = {key for key in files if (sources.get(key) or "").startswith("crafted")}
    unchanged = {key for key in called_crafted if _unchanged_from_author(files[key], *key, texts[key])}
    files = {key: file for key, file in files.items() if key not in called_crafted or key in unchanged}
    new = {(cid, kind): _copied_cells(files[cid, kind], cid, kind, body, columns) if (cid, kind) in files else {"id": cid, "type": kind, "text1": body}
           for cid, kind, body in rows if (cid, kind) not in existing}
    out = io.StringIO()
    csv.writer(out, lineterminator=newline).writerows([cells.get(column, "") for column in columns] for cells in new.values())
    # Nothing was written up to here: a refused row leaves the mod as it was.
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    backup = workspace / "scratch" / ORIGINAL_BACKUP
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)
    joined = text + ("" if text.endswith(("\n", "\r\n")) else newline) + out.getvalue()
    target.write_bytes((b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b"") + joined.encode("utf-8"))
    crafted = _crafted_from_credits(working)
    # A row copied from another version or a sibling mod (draft source column) is the author's text, not crafted.
    crafted += [item for item in new if item not in crafted and item not in unchanged and (sources.get(item) or "crafted").startswith("crafted")]
    _credits(working, crafted)
    alt = rebuild_original_descriptions_copy(workspace)
    return {"added": [cid for cid, _ in new], "skipped_existing": [cid for cid, kind, _ in rows if (cid, kind) in existing],
            "first_text_only": [cid for cid, kind in new if (cid, kind) not in files and (sources.get((cid, kind)) or "crafted")[:7] != "crafted"],
            "unchanged_from_author": [cid for cid, kind in new if (cid, kind) in unchanged],
            "credits": str(working / CREDITS_FILE), "alternative": str(alt)}
