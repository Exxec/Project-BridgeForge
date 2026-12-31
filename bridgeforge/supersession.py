"""`bridgeforge supersession`: which queued mods already have a newer release by their author (2026-09-27).

The owner's live session found eleven queued mods (Kazeron Navarchy 1.8 in the real install, astroid,
Fleet-Action-History, Flux-Reticle, HexShields, Hugin, Neutrino, prv-Path, SCVE, UAF-Skills, Variants-Lib)
whose author had since released an RC8 version: reviving the old copy was wasted work. This indexes every mod in
the reference folders (the real install's mods/, a modpack) by mod id and compares versions with each
workspace's original download. Read-only: it reports and never changes a workspace's status.

Verdicts: SUPERSEDED (a reference copy targets 0.98 with a newer version and keeps at least half our content),
NEWER_NOT_COMPARED (newer for 0.98, but its ships, weapons and hull mods could not be read: a person decides),
NEWER_DIFFERENT (newer, but keeps under half our ships, weapons and hull mods: a person decides), SAME_RELEASE (the same version already
targets 0.98 there: nothing newer, but a working copy exists), UNCLEAR (the mod versions and the game versions put the two in
different orders, or name none: a person decides, and nothing is closed on it), NEWER_ELSEWHERE (a newer copy exists but targets an
older game), NOT_SUPERSEDED (a reference copy exists but is older), NO_MATCH, OURS_NOT_READ (our own files cannot be read, or give no id). Both mod names are recorded: a
shared id with a different name (Cryosleeper 2 in AoTD - Dreams of Past) needs a look.

The order is `version_order.compare_releases`: game version first (106.3; ten mods read NOT_SUPERSEDED by number alone although the
installed copy declared 0.98: Scy-Nation 1.66 against 1.6.6rc3). What could not be read is counted and named (`coverage`,
`not_read`), and a verdict that rests on finding nothing newer says when that coverage was partial.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import corpus_coverage as cov
from .archive import _version_text
from .corpus.corpus_releases import ARCHIVE_SUFFIXES, NESTED_SUFFIXES, NO_INFO, ArchiveNotRead, Copy, archive_key, read_from_archive, scan_archive
from .mod_files import read_mod_info
from .progress import Checkpoint, report
from .safeio import atomic_write_json, free_name
from .version_order import OLDER, SAME, UNCLEAR, compare_releases, game_version_key, is_our_build, mod_version_key
from bridgeforge.scan.scan_registry import scanner_identity

SCHEMA_VERSION = 2  # 2: UNCLEAR, coverage and not_read (106.3)
RESULT_FILE = "SUPERSESSION.json"
PREVIOUS_FILE = "SUPERSESSION.previous.json"
CHECKPOINT_FILE = "SUPERSESSION.partial.jsonl"
ARCHIVES_CHECKPOINT_FILE = "SUPERSESSION.archives.partial.jsonl"
_BF_SUFFIX = re.compile(r"\+bf[.\w]*$", re.IGNORECASE)
NOT_READ_ARCHIVE = cov.Reason("archive not read, or not all of it", cov.UNREAD)
NOT_READ_INFO = cov.Reason("mod_info.json not readable", cov.UNREAD)
GONE = cov.Reason("no longer where the corpus index saw it", cov.UNREAD)
NO_SKIP_LIST = cov.Reason("corpus index without a list of what it skipped", cov.UNREAD)
# Verdicts that rest on finding nothing: only as good as what was read.
_ABSENCE_VERDICTS = ("NO_MATCH", "NOT_SUPERSEDED", "NEWER_ELSEWHERE", "SAME_RELEASE")


class SupersessionError(ValueError):
    """A reference that is not there: comparing with nothing would call every mod NO_MATCH."""


@dataclass
class References:
    """What the queue is compared with: every readable copy by mod id, and what could not be read."""
    index: dict[str, list[dict]] = field(default_factory=dict)
    read: int = 0
    not_read: list[tuple[str, cov.Reason, str]] = field(default_factory=list)  # path, reason, detail

    def add(self, mod_id: str, path: str, name: str, version: str, game: str, archive: str | None = None) -> None:
        self.read += 1
        entry = {"path": path, "name": name, "version": version, "game_version": game}
        self.index.setdefault(mod_id.strip().lower(), []).append({**entry, "archive": archive} if archive else entry)

    def add_info(self, info_path: Path, shown: str) -> None:
        info = read_mod_info(info_path.parent) or {}
        mod_id = info.get("id")
        if isinstance(mod_id, str) and mod_id.strip():
            self.add(mod_id, shown, str(info.get("name") or ""), _version_text(info.get("version")), str(info.get("gameVersion") or ""))
        else:
            self.miss(shown, NOT_READ_INFO, "missing, unreadable or without an id")

    def add_archive(self, path: Path, copies: list[Copy]) -> int:
        """Every mod_info.json in one archive; what it holds and nobody read becomes a miss."""
        found = 0
        for copy in copies:
            if copy.id:
                inner = copy.source.removeprefix(f"{path} :: ")
                self.add(copy.id, f"{path}!{inner}", copy.name, copy.version or "unversioned", copy.gameVersion, str(path))
                found += 1
            elif copy.status != NO_INFO:
                self.miss(copy.source, NOT_READ_ARCHIVE, copy.status)
        return found

    def miss(self, path: str, reason: cov.Reason, detail: str) -> None:
        self.not_read.append((path, reason, detail))

    def coverage(self) -> dict:
        return cov.tally(self.read, [reason for _path, reason, _detail in self.not_read])

    def digest(self) -> str:
        return hashlib.sha256(json.dumps([self.index, [(path, detail) for path, _reason, detail in self.not_read]], sort_keys=True).encode()).hexdigest()


def version_key(version: str) -> tuple[int, ...]:
    """"1.8.2a" -> (1, 8, 2); "V18+bf.4" -> (18,): numbers only, BridgeForge's +bf suffix dropped. Kept for
    `probe.revalidate_steps.later_version`, which adds its own rules; releases are ordered by `version_order` (106.3)."""
    return tuple(int(n) for n in re.findall(r"\d+", _BF_SUFFIX.sub("", str(version))))


def _mod_infos(folder: Path) -> list[Path]:
    """mod_info.json files at depth 1 or 2 below a reference folder (a mod, or a mod nested in a download folder)."""
    found = []
    for child in sorted(p for p in Path(folder).iterdir() if p.is_dir()):
        if (child / "mod_info.json").is_file():
            found.append(child / "mod_info.json")
            continue
        found.extend(sorted(grand / "mod_info.json" for grand in child.iterdir() if grand.is_dir() and (grand / "mod_info.json").is_file()))
    return found


def _add_folder(found: References, folder: Path) -> None:
    if not folder.is_dir():
        raise SupersessionError(f"--against {folder} is not a folder")
    infos = _mod_infos(folder)
    for info_path in infos:
        found.add_info(info_path, str(info_path.parent))
    for child in sorted(folder.iterdir()):
        if child.is_file() and child.name.lower().endswith(ARCHIVE_SUFFIXES):
            found.miss(str(child), NOT_READ_ARCHIVE, "an archive in a reference folder is not opened: extract it, or use --corpus-index")
        elif child.is_dir() and not any(info.is_relative_to(child) for info in infos):
            found.miss(str(child), cov.NO_MOD_ROOT, "no mod_info.json in it or one folder down")


def _index_rows(db: Path) -> tuple[Path, list[tuple[str, str]], list[tuple[str, str, str]] | None]:
    """(the indexed root, [(source, location) of every mod_info.json], [(source, location, reason)] skipped or None)."""
    if not db.is_file():
        raise SupersessionError(f"--corpus-index {db} does not exist; run `corpus-index build` first")
    connection = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        root = Path(dict(connection.execute("SELECT key, value FROM meta").fetchall()).get("root") or ".")
        rows = connection.execute("SELECT source, location FROM files WHERE location LIKE '%mod_info.json'").fetchall()
        has_skipped = connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skipped'").fetchone()
        return root, rows, connection.execute("SELECT source, location, reason FROM skipped").fetchall() if has_skipped else None
    except sqlite3.DatabaseError as exc:
        raise SupersessionError(f"--corpus-index {db} is not a corpus index ({exc})") from None
    finally:
        connection.close()  # a `with` block commits but does not close; the file stays locked on Windows


def _is_info(location: str) -> bool:
    return re.split(r"[/!]", location.lower())[-1] == "mod_info.json"


def _archive_copies(path: Path, checkpoint: Checkpoint) -> tuple[list[Copy], bool]:
    """(what the archive holds, whether an interrupted run had read it). One that could not be read is tried again."""
    key = archive_key(path)
    saved = checkpoint.get(key)
    if saved is not None:
        return [Copy(**item) for item in saved["copies"]], True
    copies = scan_archive(path)
    if not any(copy.status.startswith("unreadable") for copy in copies):
        checkpoint.add(key, {"copies": [asdict(copy) for copy in copies]})
    return copies, False


def _add_corpus_index(found: References, db: Path, quiet: bool, checkpoint: Checkpoint) -> None:
    """Every mod_info.json under a corpus index's root, loose or in an archive (ROADMAP P15 31.11: compare the queue with the
    owner's Downloads archive, not only the installed mods). The index names the files; the archives are read here, so a .7z or
    .rar the index could not read is still opened when a reader for it is installed (106.3 B2: they were passed over unsaid)."""
    root, rows, skipped = _index_rows(db)
    if skipped is None:
        found.miss(str(db), NO_SKIP_LIST, "built by an older corpus-index; build it again to know what it left out")
    archives = {source for source, location in rows if source != location}
    loose = {source for source, location in rows if source == location and _is_info(location)}
    for source, location, reason in skipped or []:
        if source != location:
            if _is_info(location) or location.lower().endswith(NESTED_SUFFIXES):
                archives.add(source)
        elif source.lower().endswith(ARCHIVE_SUFFIXES):
            archives.add(source)
        elif _is_info(location) or " archives are not read" in reason:
            found.miss(str(root / source), NOT_READ_INFO if _is_info(location) else NOT_READ_ARCHIVE, reason)
    gone = {source for source in archives | loose if not (root / source).is_file()}
    for source in sorted(gone):
        found.miss(str(root / source), GONE, "gone since the index was built: run `corpus-index build` again")
    for source in sorted(loose - gone):
        found.add_info(root / source, str(root / source))
    archives -= gone
    for number, source in enumerate(sorted(archives), 1):
        started = time.perf_counter()
        copies, resumed = _archive_copies(root / source, checkpoint)
        count = found.add_archive(root / source, copies)
        if not quiet:
            report(number, len(archives), source, f"{count} mod_info.json", None if resumed else time.perf_counter() - started)


def _original_info(workspace: Path) -> dict:
    return read_mod_info(_mod_root(workspace)) or {}


def _name_key(name: str) -> str:
    """A mod name compared loosely: case, punctuation and a trailing dev/beta/test tag ignored."""
    key = re.sub(r"[^a-z0-9]+", "", re.sub(r"\b(dev|beta|test|wip)\b", "", name.lower()))
    return key if len(key) >= 6 else ""  # too short to identify a mod


CONTENT_FILES = {"hull": "data/hulls/ship_data.csv", "weapon": "data/weapons/weapon_data.csv", "hullmod": "data/hullmods/hull_mods.csv"}
# Under half of our ships, weapons and hull mods in the newer copy: a different mod under the same id or name
# (ROADMAP 34.10). SEEKER 0.2 (Tartiflette, 0.65.2a) shares 5 of 37 ships, 16 of 108 weapons and 1 of 7 hull mods
# with SEEKER 0.6.6 and was wrongly closed as SUPERSEDED (owner, 2026-10-04).
MIN_CONTENT_OVERLAP = 0.5


class ContentNotRead(ValueError):
    """A content table that holds rows, but none with an id."""


OURS_HAS_NONE = "ours lists no ships, weapons or hull mods"


def _content_ids(texts: dict[str, str]) -> set[str]:
    """`kind:id` for every row the game reads of the ship, weapon and hull mod CSVs in `texts` (by kind). ContentNotRead for a table
    with rows and no id: it would read as a mod that has nothing."""
    from .game_csv import loader_rows

    found: set[str] = set()
    for kind, text in texts.items():
        rows = [row for row in loader_rows(text) if any(value.strip() for value in row.values())]  # Seafood Shipworks keeps blank ones
        ids = {f"{kind}:{value}" for row in rows if (value := (row.get("id") or "").strip())}
        if rows and not ids:
            raise ContentNotRead(f"no id could be read from {CONTENT_FILES[kind]}")
        found |= ids
    return found


def _folder_texts(root: Path) -> dict[str, str]:
    return {kind: (root / name).read_text(encoding="utf-8-sig", errors="replace") for kind, name in CONTENT_FILES.items() if (root / name).is_file()}


def _reference_texts(reference: dict) -> dict[str, str]:
    """The reference copy's CSVs, from its folder or its archive. OSError or ArchiveNotRead when they cannot be read; a copy that
    is there and holds none gives {}: it keeps nothing of ours."""
    if reference.get("archive"):
        inner = reference["path"].removeprefix(reference["archive"] + "!").strip("/")
        names = {kind: f"{inner}/{name}" if inner else name for kind, name in CONTENT_FILES.items()}
        data = read_from_archive(Path(reference["archive"]), list(names.values()))
        return {kind: data[name].decode("utf-8-sig", errors="replace") for kind, name in names.items() if name in data}
    folder = Path(reference["path"])
    if folder.name.lower() == "mod_info.json":  # the corpus index records the mod_info file, not its folder
        folder = folder.parent
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} is not there")
    return _folder_texts(folder)


def _mod_root(workspace: Path) -> Path:
    """The author's copy of this mod (in a pack, the one with its id), else the working copy."""
    from .live.live_trust import comparison_root

    return comparison_root(workspace) or workspace / "working"


def content_overlap(workspace: Path, reference: dict) -> dict | str:
    """How much of our original's content the reference copy keeps, or why the two could not be compared."""
    try:
        ours = _content_ids(_folder_texts(_mod_root(workspace)))
        if not ours:
            return OURS_HAS_NONE
        theirs = _content_ids(_reference_texts(reference))
    except (OSError, ArchiveNotRead, ContentNotRead) as exc:
        return str(exc)
    shared = ours & theirs
    return {"ours": len(ours), "shared": len(shared), "share": round(len(shared) / len(ours), 3)}


def _apply_content_overlap(workspace: Path, record: dict) -> dict:
    """The content check on a newer copy. One that could not be made asks a person: SEEKER 0.6.6 in a zip read plain SUPERSEDED,
    the mistake this check is for (106.3)."""
    if record["verdict"] not in ("SUPERSEDED", "UNCLEAR") or not record["reference"]:
        return record
    overlap = content_overlap(workspace, record["reference"])
    record = {**record, "content_overlap": overlap if isinstance(overlap, dict) else None}
    before = f"{record['note']}; " if record.get("note") else ""
    if isinstance(overlap, str):
        record["note"] = f"{before}content not compared ({overlap})"
        if record["verdict"] == "SUPERSEDED" and overlap != OURS_HAS_NONE:
            return {**record, "verdict": "NEWER_NOT_COMPARED", "note": f"{record['note']}: a person decides"}
        return record
    kept = f"copy keeps {overlap['shared']} of our {overlap['ours']} ships/weapons/hull mods ({overlap['share']:.0%})"
    if record["verdict"] == "UNCLEAR":
        return {**record, "note": f"{before}their {kept}"}
    if overlap["share"] < MIN_CONTENT_OVERLAP:
        return {**record, "verdict": "NEWER_DIFFERENT",
                "note": f"the newer {kept}: likely a different mod under the same {record.get('matched_by', 'id')}; a person decides"}
    return record


def judge(workspace: Path, index: dict[str, list[dict]], not_read: int = 0) -> dict:
    record = _apply_content_overlap(workspace, _judge_by_version(workspace, index))
    if not_read and record["verdict"] in _ABSENCE_VERDICTS:
        return {**record, "coverage": f"partial: {not_read} reference item(s) not read, so a newer release may exist there"}
    return record


def _on_target(candidate: dict) -> bool:
    return candidate["game_version"].startswith("0.98")


def _newest(candidates: list[dict]) -> dict:
    return max(candidates, key=lambda c: (_on_target(c), mod_version_key(c["version"]), game_version_key(c["game_version"]) or (0, "")))


def _same_name_release(workspace: Path, name: str, index: dict[str, list[dict]]) -> dict | None:
    """The same mod under a new id: Dassault-Mikoyan Engineering is istl_dam (1.1.8a, 0.9.1a) and
    "istl_dassaultmikoyan dev" (1.8a, 0.95.1a) in the queue but istl_dassaultmikoyan (1.9f, 0.98a) installed, and
    its version numbers do not compare ("1.18a" is 1.1.8a). A 0.98 release with the same name supersedes a
    revival of an older build; matched_by "name" so a person confirms it (owner, 2026-10-01)."""
    wanted = _name_key(name)
    found = [c for entries in index.values() for c in entries
             if wanted and _name_key(c["name"]) == wanted and _on_target(c) and not is_our_build(c["version"])
             and Path(c["path"].split("!", 1)[0]).resolve() != (workspace / "working").resolve()]
    return _newest(found) if found else None


def _verdict(ours: str, game: str, candidates: list[dict]) -> tuple[str, dict]:
    """The verdict over every copy with our id, and the copy it rests on. A 0.98 copy whose order is clear decides first."""
    orders = [(compare_releases(ours, game, c["version"], c["game_version"]), c) for c in candidates]
    for order, on_target, verdict in ((OLDER, True, "SUPERSEDED"), (SAME, True, "SAME_RELEASE"), (UNCLEAR, True, "UNCLEAR"),
                                      (OLDER, False, "NEWER_ELSEWHERE"), (UNCLEAR, False, "UNCLEAR")):
        group = [c for found, c in orders if found == order and _on_target(c) == on_target]
        if group:
            return verdict, _newest(group)
    return "NOT_SUPERSEDED", _newest(candidates)


def _judge_by_version(workspace: Path, index: dict[str, list[dict]]) -> dict:
    working = read_mod_info(workspace / "working") or {}
    original = _original_info(workspace)
    mod_id = str(working.get("id") or original.get("id") or "").strip()
    ours, ours_game = _version_text(original.get("version") or working.get("version")), str(original.get("gameVersion") or "")
    record: dict = {"workspace": workspace.name, "mod_id": mod_id, "name": str(original.get("name") or working.get("name") or ""),
              "version": ours, "game_version": ours_game, "verdict": "NO_MATCH", "reference": None}
    if not mod_id:
        return {**record, "verdict": "OURS_NOT_READ", "note": "our mod_info.json is unreadable or has no id: compared with nothing"}
    # Our own builds are never a newer release: +bf versions (a rig's mods/ folder holding the revival), and earlier BridgeForge
    # revival builds kept in the Downloads archive ("0.2.2-0.98a-revival-r13", Void-Tec, 2026-09-28).
    candidates = [c for c in index.get(mod_id.lower(), []) if not is_our_build(c["version"])]
    if not any(_on_target(c) for c in candidates) and not ours_game.startswith("0.98"):
        renamed = _same_name_release(workspace, str(record["name"]), index)
        if renamed is not None:
            return {**record, "verdict": "SUPERSEDED", "matched_by": "name", "reference": renamed,
                    "note": f"same name, released for {renamed['game_version']}; ours is from {ours_game or 'an older game'}"}
    if not candidates:
        return record
    # Without a copy of the author's own file, the game version is the one our retarget wrote: it says nothing about the release.
    record_game = "" if is_our_build(ours) else ours_game
    verdict, best = _verdict(ours, record_game, candidates)
    record = {**record, "verdict": verdict, "reference": best}
    if verdict == "UNCLEAR":
        record["note"] = (f"order unclear: ours is {ours} for game {ours_game or 'not declared'}, theirs {best['version']} for "
                          f"{best['game_version'] or 'not declared'}; a person decides")
    elif verdict == "SAME_RELEASE":
        unclear = [c for c in candidates if _on_target(c) and compare_releases(ours, record_game, c["version"], c["game_version"]) == UNCLEAR]
        if unclear:
            record["note"] = f"another copy's order is unclear: {_newest(unclear)['version']} at {_newest(unclear)['path']}; a person decides"
    return record


def _inputs_digest(workspace: Path) -> str:
    """What a verdict reads of a workspace; a change after an interruption makes the saved record stale (106.3 B7)."""
    digest = hashlib.sha256()
    for path in (workspace / "working" / "mod_info.json", *(_mod_root(workspace) / name for name in ("mod_info.json", *CONTENT_FILES.values()))):
        digest.update(hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b"-")
    return digest.hexdigest()


def _judge_one(workspace: Path, found: References, checkpoint: Checkpoint) -> tuple[dict, bool]:
    """The record of one workspace, and whether it was resumed. A folder Windows will not open gets a record of its own and is tried
    again next time: a locked one (Wide-Horizons-1.5.1b, 2026-12-30) ended the run at 350 of 382 with no result at all."""
    try:
        inputs = _inputs_digest(workspace)
        saved = checkpoint.get(workspace.name)
        if saved is not None and saved["inputs"] == inputs:
            return saved["record"], True
        record = judge(workspace, found.index, len(found.not_read))
    except OSError as exc:
        return {"workspace": workspace.name, "mod_id": "", "name": "", "version": "", "game_version": "", "verdict": "OURS_NOT_READ",
                "reference": None, "note": f"our files could not be read ({exc}): compared with nothing"}, False
    checkpoint.add(workspace.name, {"inputs": inputs, "record": record})
    return record, False


def _judge_queue(workspaces: list[Path], found: References, checkpoint: Checkpoint, quiet: bool) -> list[dict]:
    records = []
    for number, workspace in enumerate(workspaces, 1):
        started = time.perf_counter()
        record, resumed = _judge_one(workspace, found, checkpoint)
        records.append(record)
        if not quiet:
            report(number, len(workspaces), workspace.name, record["verdict"], None if resumed else time.perf_counter() - started)
    return records


def find_superseded(queue: Path, references: list[Path], quiet: bool = False, corpus_index: Path | None = None) -> dict:
    queue = Path(queue).expanduser().resolve()
    references = [Path(r).expanduser().resolve() for r in references]
    workspaces = sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file())
    found = References()
    for folder in references:
        _add_folder(found, folder)
    common = {"schema_version": SCHEMA_VERSION, "checks": scanner_identity(), "corpus_index": str(corpus_index) if corpus_index else None}
    with Checkpoint(queue / ARCHIVES_CHECKPOINT_FILE if corpus_index else None, common) as archives:
        if corpus_index is not None:
            _add_corpus_index(found, Path(corpus_index), quiet, archives)
        header = {**common, "queue": str(queue), "references": [str(r) for r in references], "reference_digest": found.digest()}
        result = _judged(queue, workspaces, found, header, quiet)
        archives.finish()
    return result


def _compared_with(path: Path) -> tuple[object, object] | None:
    """What a result was compared with; None when it cannot be read."""
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        return kept["references"], kept["corpus_index"]
    except (OSError, ValueError, KeyError, TypeError):  # unreadable: the caller keeps a copy of it
        return None


def _judged(queue: Path, workspaces: list[Path], found: References, header: dict, quiet: bool) -> dict:
    """Judge the queue and write the result file."""
    with Checkpoint(queue / CHECKPOINT_FILE, header) as checkpoint:
        records = _judge_queue(workspaces, found, checkpoint, quiet)
        counts: dict[str, int] = {}
        for record in records:
            counts[record["verdict"]] = counts.get(record["verdict"], 0) + 1
        result = {"schema_version": SCHEMA_VERSION, "mode": "SUPERSESSION", "queue": str(queue), "references": header["references"],
                  "corpus_index": header["corpus_index"], "counts": counts, "coverage": found.coverage(),
                  "not_read": [{"path": path, "reason": reason.text, "detail": detail} for path, reason, detail in found.not_read],
                  "mods": records, "result_path": str(queue / RESULT_FILE)}
        # The same command on the other PC compares with other mods: 335 of 350 matched nothing here, where the kept result had 4.
        if (queue / RESULT_FILE).is_file() and _compared_with(queue / RESULT_FILE) != (result["references"], result["corpus_index"]):
            (queue / RESULT_FILE).replace(free_name(queue / PREVIOUS_FILE))
        atomic_write_json(queue / RESULT_FILE, result)
        checkpoint.finish()
    return result
