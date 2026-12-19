"""`bridgeforge corpus-index`: a one-time searchable index of a large mod archive (ROADMAP P14 item 18).

A `timeout 60 grep -rl "shieldbypass" Downloads` returned nothing because the timeout expired before
grep reached `Ship and Weapon Pack/data/hullmods/hull_mods.csv` (2026-09-20): a false "absent" that
looked like evidence. This walks a folder once, including inside `.zip` archives, and stores every
text-like file in an SQLite FTS5 table with the trigram tokenizer, so any substring of three or
more characters can be searched in milliseconds, case-insensitively, like grep.

Absence is only evidence when the index covered everything, so the index also records what it could
not read (other archive formats, zips inside zips, oversized or undecodable files) and every
search reports that alongside its hits. Re-running `build` re-reads only files whose size or
modification time changed, and forgets files that are gone.

Read-only on the archive; writes only the index database.
"""
from __future__ import annotations

import io
import sqlite3
import zipfile
from pathlib import Path

from .. import corpus_coverage as cov
from bridgeforge.zipsafe import read_limited

SCHEMA_VERSION = 2  # 2: content_rows maps each content rowid to its source (2026-09-27)
DEFAULT_MAX_BYTES = 4 * 1024 * 1024
TEXT_SUFFIXES = frozenset({
    ".csv", ".json", ".ship", ".wpn", ".variant", ".skin", ".faction", ".system", ".proj", ".java",
    ".txt", ".md", ".ini", ".xml", ".log", ".properties", ".kt", ".groovy", ".cfg", ".data", ".shader", ".frag", ".vert",
})
# Never read. .7z is read when the optional py7zr is installed (see _index_7z); it stays listed here so a
# .7z nested inside another archive is still reported rather than silently ignored.
UNINDEXED_ARCHIVES = frozenset({".7z", ".rar", ".tar", ".gz", ".bz2", ".xz"})
ZIP_SUFFIXES = frozenset({".zip", ".jar"})


class CorpusIndexError(ValueError):
    """Raised for a missing root/database, an unsupported SQLite build, or a too-short query."""


def _connect(db: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db))
    try:
        connection.execute("CREATE VIRTUAL TABLE IF NOT EXISTS content USING fts5(location UNINDEXED, text, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        connection.close()
        raise CorpusIndexError(f"this Python's SQLite ({sqlite3.sqlite_version}) lacks FTS5 with the trigram tokenizer (needs 3.34+): {exc}") from None
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS sources (path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER);
        CREATE TABLE IF NOT EXISTS files (location TEXT PRIMARY KEY, source TEXT, size INTEGER);
        CREATE TABLE IF NOT EXISTS skipped (location TEXT PRIMARY KEY, source TEXT, reason TEXT);
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS content_rows (row INTEGER PRIMARY KEY, source TEXT);
        CREATE INDEX IF NOT EXISTS content_rows_source ON content_rows(source);
        CREATE INDEX IF NOT EXISTS files_source ON files(source);
        CREATE INDEX IF NOT EXISTS skipped_source ON skipped(source);
    """)
    return connection


def _decode(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # vanilla's own CSVs carry CP-1252 bytes


def _forget(connection: sqlite3.Connection, source: str) -> None:
    # Delete by rowid through content_rows: `location` is UNINDEXED in the FTS table, so the old
    # `WHERE location IN (...)` scanned the whole index for every file, and R3's first Downloads build
    # (42 GB) slowed to a crawl as the index grew: 18 GB read in 15 s at 1.3 GB, 11 h in (2026-09-27).
    connection.execute("DELETE FROM content WHERE rowid IN (SELECT row FROM content_rows WHERE source = ?)", (source,))
    connection.execute("DELETE FROM content_rows WHERE source = ?", (source,))
    connection.execute("DELETE FROM files WHERE source = ?", (source,))
    connection.execute("DELETE FROM skipped WHERE source = ?", (source,))
    connection.execute("DELETE FROM sources WHERE path = ?", (source,))


def _add_text(connection, source: str, location: str, data: bytes, max_bytes: int) -> None:
    if len(data) > max_bytes:
        connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, f"larger than {max_bytes} bytes"))
        return
    text = _decode(data)
    if text is None:
        connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, "binary content"))
        return
    row = connection.execute("INSERT INTO content VALUES (?, ?)", (location, text)).lastrowid
    connection.execute("INSERT INTO content_rows VALUES (?, ?)", (row, source))
    connection.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (location, source, len(data)))


def _index_zip(connection, source: str, data: bytes, max_bytes: int) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            member = info.filename.replace("\\", "/")
            location = f"{source}!{member}"
            suffix = Path(member).suffix.lower()
            if suffix in ZIP_SUFFIXES or suffix in UNINDEXED_ARCHIVES:
                connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, "archive inside an archive"))
            elif suffix in TEXT_SUFFIXES:
                if info.file_size > max_bytes:
                    connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, f"larger than {max_bytes} bytes"))
                else:
                    _add_text(connection, source, location, read_limited(archive, info, max_bytes), max_bytes)
            else:
                connection.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (location, source, info.file_size))


def _safe_member(name: str) -> bool:
    parts = Path(name.replace("\\", "/")).parts
    return bool(parts) and not name.startswith(("/", "\\")) and ".." not in parts and ":" not in parts[0]


def _index_7z(connection, source: str, path: Path, max_bytes: int) -> None:
    """Index a .7z with the optional py7zr reader (`pip install bridgeforge[archives]`, owner decision 2026-09-25).

    py7zr 1.x has no in-memory read, so the text members worth indexing (after the same size, nesting
    and path-safety checks as zips) are extracted to a temporary folder, read, and discarded.
    """
    try:
        import py7zr
    except ImportError:
        connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (source, source, ".7z archives are not read (pip install bridgeforge[archives] to read them)"))
        return
    import tempfile

    with py7zr.SevenZipFile(path, "r") as archive:
        if archive.needs_password():
            connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (source, source, "encrypted .7z"))
            return
        wanted = []
        for info in archive.list():
            if info.is_directory:
                continue
            member = info.filename.replace("\\", "/")
            location = f"{source}!{member}"
            suffix = Path(member).suffix.lower()
            if not _safe_member(member):
                connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, "unsafe member path"))
            elif suffix in ZIP_SUFFIXES or suffix in UNINDEXED_ARCHIVES:
                connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, "archive inside an archive"))
            elif suffix in TEXT_SUFFIXES and (info.uncompressed or 0) > max_bytes:
                connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (location, source, f"larger than {max_bytes} bytes"))
            elif suffix in TEXT_SUFFIXES:
                wanted.append(info.filename)
            else:
                connection.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (location, source, info.uncompressed or 0))
        if not wanted:
            return
        archive.reset()
        with tempfile.TemporaryDirectory(prefix="bf-7z-") as scratch:
            archive.extract(path=scratch, targets=wanted)
            for name in wanted:
                extracted = Path(scratch) / name
                if extracted.is_file():
                    _add_text(connection, source, f"{source}!{name.replace(chr(92), '/')}", extracted.read_bytes(), max_bytes)


def build_index(root: Path, db: Path, max_bytes: int = DEFAULT_MAX_BYTES, progress=None) -> dict:
    """Index `root` into `db`. Each source is committed as soon as it is indexed, so an interrupted
    build keeps its work and the next run skips everything already indexed (unchanged size and mtime).
    `progress(done, total, source, status, seconds)` is called after each file ("indexed" or "unchanged")."""
    import time

    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise CorpusIndexError(f"{root} is not a folder.")
    db = Path(db).expanduser().resolve()
    if db == root or root in db.parents:
        raise CorpusIndexError(f"the index {db} must live outside the archive being indexed ({root}).")
    db.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(db)
    stats = {"reindexed": 0, "unchanged": 0, "forgotten": 0}
    try:
        previous_root = connection.execute("SELECT value FROM meta WHERE key = 'root'").fetchone()
        if previous_root and previous_root[0] != str(root):
            raise CorpusIndexError(f"{db} indexes {previous_root[0]}, not {root}; use another --db.")
        previous_schema = connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if previous_schema and int(previous_schema[0]) < SCHEMA_VERSION and connection.execute("SELECT 1 FROM content LIMIT 1").fetchone():
            raise CorpusIndexError(f"{db} was built by an older corpus-index (schema {previous_schema[0]}) that cannot be updated quickly; delete it or use another --db and build again.")
        connection.execute("INSERT OR REPLACE INTO meta VALUES ('root', ?)", (str(root),))
        connection.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        connection.commit()
        known = {row[0]: (row[1], row[2]) for row in connection.execute("SELECT path, size, mtime_ns FROM sources")}
        seen: set[str] = set()
        paths = [p for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()]
        for done, path in enumerate(paths, 1):
            started = time.monotonic()
            source = path.relative_to(root).as_posix()
            seen.add(source)
            stat = path.stat()
            if known.get(source) == (stat.st_size, stat.st_mtime_ns):
                stats["unchanged"] += 1
                if progress:
                    progress(done, len(paths), source, "unchanged", 0.0)
                continue
            if source in known:  # a new file has nothing to forget
                _forget(connection, source)
            suffix = path.suffix.lower()
            try:
                if suffix in ZIP_SUFFIXES:
                    _index_zip(connection, source, path.read_bytes(), max_bytes)
                elif suffix == ".7z":
                    _index_7z(connection, source, path, max_bytes)
                elif suffix in UNINDEXED_ARCHIVES:
                    connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (source, source, f"{suffix} archives are not read"))
                elif suffix in TEXT_SUFFIXES:
                    _add_text(connection, source, source, path.read_bytes(), max_bytes)
                else:
                    connection.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (source, source, stat.st_size))
            except Exception as exc:  # any unreadable archive (bad zip, corrupt or unsupported 7z) is reported, never fatal
                connection.execute("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?)", (source, source, f"unreadable: {exc}"))
            connection.execute("INSERT INTO sources VALUES (?, ?, ?)", (source, stat.st_size, stat.st_mtime_ns))
            connection.commit()  # one source at a time: an interrupted build resumes from here
            stats["reindexed"] += 1
            if progress:
                progress(done, len(paths), source, "indexed", time.monotonic() - started)
        for source in set(known) - seen:
            _forget(connection, source)
            stats["forgotten"] += 1
        connection.commit()
        return {**_coverage(connection), **stats, "db": str(db), "root": str(root)}
    finally:
        connection.close()


# The skip texts the index stores, by kind (ROADMAP-3 104.1): matched by prefix, since the stored text carries the limit, the
# suffix or the exception. A size limit, binary content and a refused member path are the index's own rules; everything else
# is a file it meant to read and could not.
_BY_RULE_PREFIXES = {"larger than ": "larger than --max-bytes", "binary content": "binary content",
                     "unsafe member path": "unsafe member path (refused)"}
_UNREAD_PREFIXES = {"archive inside an archive": "archive inside an archive", "encrypted .7z": "encrypted .7z",
                    "unreadable: ": "unreadable file"}


def skip_reason(text: str) -> cov.Reason:
    """The coverage Reason of a stored skip text; a text no rule names raises, so a new skip site must declare its kind."""
    for prefix, label in _BY_RULE_PREFIXES.items():
        if text.startswith(prefix):
            return cov.Reason(label, cov.BY_RULE)
    for prefix, label in _UNREAD_PREFIXES.items():
        if text.startswith(prefix):
            return cov.Reason(label, cov.UNREAD)
    if text.endswith(" archives are not read") or " archives are not read (" in text:
        return cov.Reason(text.split(" (")[0], cov.UNREAD)
    raise CorpusIndexError(f"corpus-index skip text with no declared kind: {text!r} (declare it in corpus_index.skip_reason)")


def _coverage(connection: sqlite3.Connection) -> dict:
    searched = connection.execute("SELECT COUNT(*) FROM content").fetchone()[0]
    listed = connection.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    reasons = dict(connection.execute("SELECT reason, COUNT(*) FROM skipped GROUP BY reason ORDER BY reason").fetchall())
    skips = [skip_reason(text) for text, count in reasons.items() for _ in range(count)]
    return {"text_files_searched": searched, "files_listed": listed, "not_searched": reasons, "coverage": cov.tally(listed, skips)}


def search_index(db: Path, text: str, limit: int = 50, names_only: bool = False) -> dict:
    db = Path(db).expanduser().resolve()
    if not db.is_file():
        raise CorpusIndexError(f"{db} does not exist; run `corpus-index build` first.")
    if len(text) < 3 and not names_only:
        raise CorpusIndexError("content search needs at least 3 characters (trigram index); use --names for shorter names.")
    connection = _connect(db)
    try:
        like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        name_hits = [row[0] for row in connection.execute(
            "SELECT location FROM files WHERE location LIKE ? ESCAPE '\\' UNION SELECT location FROM skipped WHERE location LIKE ? ESCAPE '\\' ORDER BY 1 LIMIT ?",
            (like, like, limit))]
        hits = []
        if not names_only:
            phrase = '"' + text.replace('"', '""') + '"'
            needle = text.lower()
            for location, body in connection.execute("SELECT location, text FROM content WHERE content MATCH ? ORDER BY location LIMIT ?", (phrase, limit)):
                lines = [f"{number}: {line.strip()[:200]}" for number, line in enumerate(body.splitlines(), 1) if needle in line.lower()]
                hits.append({"location": location, "lines": lines[:5], "line_count": len(lines)})
        root = connection.execute("SELECT value FROM meta WHERE key = 'root'").fetchone()
        return {"schema_version": SCHEMA_VERSION, "mode": "CORPUS_SEARCH", "query": text, "root": root[0] if root else None,
                "content_hits": hits, "name_hits": name_hits, "limit": limit, **_coverage(connection)}
    finally:
        connection.close()
