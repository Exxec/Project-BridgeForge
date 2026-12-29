"""Term search over one mod tree for `research report`: text files by line, jars by entry name, class-file bytes and text entries (STATIC, read-only).

A report says "no occurrence" from this search, so it keeps what it did not read (`SearchResult.unread`): a jar that does not open, one
damaged entry, a file over the limit, an archive inside the mod. The bytes of pictures and sounds are not text and are not listed as
unread; their names are searched. Every match is counted, only the first few lines per file are kept to show (106.3 B8, B14)."""
from __future__ import annotations

import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .research_terms import Matcher, WholeNames
from ..zipsafe import ENTRY_ERRORS, MAX_CLASS_BYTES, read_limited

TEXT_SUFFIXES = {".java", ".kt", ".csv", ".json", ".faction", ".variant", ".ship", ".wpn", ".skin", ".system", ".ini", ".txt",
                 ".md", ".properties", ".version", ".jsonc"}
# Pictures, sounds, fonts, native libraries and what an editor or a desktop leaves behind: a feature term is in their name or nowhere.
ASSET_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tga", ".dds", ".webp", ".ico", ".svg", ".psd", ".xcf", ".kra", ".ase", ".aseprite", ".pdn", ".ai", ".blend",
                  ".ogg", ".wav", ".mp3", ".flac", ".mp4", ".ttf", ".otf", ".fnt", ".dll", ".so", ".dylib", ".jnilib", ".exe", ".pdf", ".db", ".lnk",
                  ".ds_store", ".kotlin_module"}
ARCHIVE_SUFFIXES = {".jar", ".zip", ".7z", ".rar"}
SKIPPED_DIRS = {".git", "__pycache__"}
_BACKUP = re.compile(r"\.(?:bak\w*|orig|old)\Z|\.pre-bf-", re.IGNORECASE)  # a copy from before an edit: not what the mod holds now
MAX_TEXT_BYTES = 3_000_000
MAX_LINES_PER_TERM_FILE = 3
MAX_JAR_ENTRIES = 100_000
LINE_TEXT_LIMIT = 160


@dataclass
class SearchResult:
    hits: list[dict] = field(default_factory=list)  # to show: at most MAX_LINES_PER_TERM_FILE text lines per term and file
    counts: Counter[tuple[str, str]] = field(default_factory=Counter)  # (term, file) -> every match
    unread: list[dict] = field(default_factory=list)  # {"file", "why", "content": whether it is of a kind that holds code or data}

    def add(self, term: str, file: str, how: str, line: int = 0, text: str = "") -> None:
        self.counts[term, file] += 1
        self.hits.append({"term": term, "file": file, "line": line, "how": how, "text": text})

    def skip(self, file: str, why: str) -> None:
        suffix = Path(file).suffix.lower()
        self.unread.append({"file": file, "why": why, "content": suffix in TEXT_SUFFIXES or suffix in (".jar", ".class")})


def _walk(root: Path):
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if any(part in SKIPPED_DIRS for part in parts[:-1]) or parts[0] == "reports" or not path.is_file():
            continue
        yield path


def _is_utf16(data: bytes) -> bool:
    """UTF-16 or UTF-32: a byte order mark, or every other byte a zero. Read as UTF-8 no word of it would be found."""
    head = data[:4096]
    return data.startswith((b"\xff\xfe", b"\xfe\xff")) or head.count(0) * 4 > len(head)


def _text_hits(data: bytes, file: str, matcher: Matcher, out: SearchResult, how: str = "text") -> None:
    if _is_utf16(data):
        out.skip(file, "UTF-16 text, which the search does not read")
        return
    shown: Counter[str] = Counter()
    for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
        for term in matcher.text_hits(line):
            shown[term] += 1
            if shown[term] <= MAX_LINES_PER_TERM_FILE:
                out.add(term, file, how, number, line.strip()[:LINE_TEXT_LIMIT])
            else:
                out.counts[term, file] += 1


def _jar_entry_hits(archive: zipfile.ZipFile, info: zipfile.ZipInfo, file: str, matcher: Matcher, out: SearchResult) -> None:
    named = matcher.name_hits(info.filename)
    for term in named:
        out.add(term, file, "jar-entry-name")
    suffix = Path(info.filename).suffix.lower()
    if suffix in ARCHIVE_SUFFIXES:
        out.skip(file, "an archive inside a jar")
    if suffix not in TEXT_SUFFIXES and suffix != ".class":
        return
    try:
        data = read_limited(archive, info, MAX_CLASS_BYTES if suffix == ".class" else MAX_TEXT_BYTES)
    except ENTRY_ERRORS as exc:
        out.skip(file, f"{type(exc).__name__}: {exc}"[:200])
        return
    if suffix != ".class":
        _text_hits(data, file, matcher, out, "jar-text")
        return
    for term in matcher.text_hits(data.decode("latin-1")):
        if term not in named:
            out.add(term, file, "jar-class-bytes")


def _jar_hits(path: Path, rel: str, matcher: Matcher, out: SearchResult) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_JAR_ENTRIES:
                out.skip(rel, f"only the first {MAX_JAR_ENTRIES} of {len(infos)} entries were read")
            for info in infos[:MAX_JAR_ENTRIES]:
                _jar_entry_hits(archive, info, f"{rel}!{info.filename}", matcher, out)
    except ENTRY_ERRORS as exc:
        out.skip(rel, f"{type(exc).__name__}: {exc}"[:200])


def _file_hits(path: Path, rel: str, matcher: Matcher, out: SearchResult) -> None:
    suffix = path.suffix.lower() or path.name.lower()  # `.DS_Store` has no suffix
    if suffix == ".jar":
        _jar_hits(path, rel, matcher, out)
        return
    if suffix in ASSET_SUFFIXES or _BACKUP.search(path.name):
        return
    if suffix in ARCHIVE_SUFFIXES:
        out.skip(rel, "an archive inside the mod")
        return
    limit = MAX_CLASS_BYTES if suffix == ".class" else MAX_TEXT_BYTES
    try:
        if path.stat().st_size > limit:
            out.skip(rel, f"over {limit} bytes")
            return
        data = path.read_bytes()
    except OSError as exc:
        out.skip(rel, f"{type(exc).__name__}: {exc}"[:200])
        return
    if suffix == ".class":
        for term in matcher.text_hits(data.decode("latin-1")):
            out.add(term, rel, "class-bytes")
    elif suffix not in TEXT_SUFFIXES and b"\0" in data:
        out.skip(rel, "not a text file")
    else:
        _text_hits(data, rel, matcher, out)


def search_tree(root: Path, matcher: Matcher) -> SearchResult:
    """Every match of the matcher's terms under `root`, sorted, and what was not read. File names are matched too (`how: file-name`)."""
    out = SearchResult()
    for path in _walk(root):
        rel = path.relative_to(root).as_posix()
        for term in dict.fromkeys([*matcher.file_hits(rel), *matcher.name_hits(path.name), *matcher.path_hits(rel)]):
            out.add(term, rel, "file-name")
        _file_hits(path, rel, matcher, out)
    out.hits.sort(key=lambda h: (h["term"], h["file"], h["line"], h["how"]))
    return out


def name_places(root: Path, keys: Iterable[str]) -> dict[str, list[str]]:
    """{concept key: the files whose text or name still holds it as a whole name}, for keys no index defines or references any more."""
    places: dict[str, list[str]] = {}
    for key, file in sorted(search_tree(root, WholeNames(keys)).counts):
        places.setdefault(key, []).append(file)
    return places


def summarize(result: SearchResult) -> dict[str, dict]:
    """Per term: every match counted, distinct files and the first few evidence locations."""
    out: dict[str, dict] = {}
    for (term, _file), count in result.counts.items():
        entry = out.setdefault(term, {"hits": 0, "files": 0, "examples": []})
        entry["hits"] += count
        entry["files"] += 1
    for hit in result.hits:
        examples = out[hit["term"]]["examples"]
        if len(examples) < 5:
            examples.append(f"{hit['file']}:{hit['line']}" if hit["line"] else hit["file"])
    return dict(sorted(out.items()))
