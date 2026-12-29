"""Same signature, other meaning: parameter renames between two game API source bundles (ROADMAP-3 item 89, 2026-11-15).

`api-diff` compares class files, so a method whose descriptor survived is "unchanged" to it. 0.98.5a-RC3 kept
`Misc.getOfficerSalary(PersonAPI, boolean)` but its boolean went from `mercenary` to `checkIfInPopulatedSystem`: an RC8
call compiles, links and silently computes something else. It was found by comparing parameter names in the two
`starfarer.api.zip` source bundles the game ships beside `starfarer.api.jar`; this does that for every public or protected
method, an interface's methods included, which rarely say `public`. A renamed parameter is a lead, not proof (a rename can be cosmetic), so findings built on it are REVIEW.
"""
from __future__ import annotations

import re
import zipfile
from functools import lru_cache
from pathlib import Path

from .zipsafe import read_limited

SOURCE_ZIP = "starfarer.api.zip"
_DECL = re.compile(r"(?:public|protected)\s+(?:static\s+|final\s+|abstract\s+|synchronized\s+|default\s+)*"
                   r"(?:<[^>]+>\s+)?[\w.<>\[\], ?]+?\s+(\w+)\s*\(([^)]*)\)\s*(?:throws [\w., ]+)?\s*[{;]")
# An interface's method is public without the word: 3,512 of the 13,234 methods with parameters in RC10's zip (106.3 area 7).
# Only at an interface's own level and from the start of a statement, so a call or a `catch (Exception e) {` is never one.
_INTERFACE = re.compile(r"\binterface\s+\w+[^{;]*\{")
_IMPLICIT = re.compile(r"(?:^|(?<=[;{}]))(?![^;{}(]*\bprivate\b)\s*(?:@\w+(?:\s*\([^)]*\))?\s*)*(?:static\s+|abstract\s+|default\s+)*"
                       r"(?:<[^>]+>\s+)?[\w.<>\[\], ?]+?\s+(\w+)\s*\(([^)]*)\)\s*(?:throws [\w., ]+)?\s*[{;]")


def _params(text: str) -> list[tuple[str, str]]:
    parts, depth, current = [], 0, ""
    for char in text:
        depth += char == "<"
        depth -= char == ">"
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current)
    result = []
    for part in parts:
        part = re.sub(r"@\w+\s*", "", part).replace("final ", "").strip()
        bits = part.rsplit(None, 1)
        if len(bits) == 2:
            result.append((re.sub(r"<.*>", "", re.sub(r"\s+", "", bits[0])), bits[1]))
    return result


def _interface_bodies(text: str) -> list[str]:
    """The text at each interface's own level, a nested block emptied to `{}`, for source without comments."""
    text = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', text)
    bodies = []
    for match in _INTERFACE.finditer(text):
        depth, kept = 1, []
        for char in text[match.end():]:
            depth += (char == "{") - (char == "}")
            if depth == 0:
                break
            if depth == 1 or (depth == 2 and char == "{"):
                kept.append(char)
        bodies.append("".join(kept))
    return bodies


def _declarations(zip_path: Path) -> dict[tuple[str, str, tuple[str, ...]], tuple[str, ...]]:
    """{(dotted class, method, parameter types): parameter names} for every public/protected method in a source zip."""
    found: dict[tuple[str, str, tuple[str, ...]], tuple[str, ...]] = {}
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            if not info.filename.endswith(".java"):
                continue
            text = read_limited(archive, info).decode("utf-8", "replace")
            text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            text = re.sub(r"//[^\n]*", "", text)
            owner = info.filename[:-5].replace("/", ".")
            implicit = [match for body in _interface_bodies(text) for match in _IMPLICIT.finditer(body)]
            for match in [*_DECL.finditer(text), *implicit]:
                params = _params(match.group(2))
                if params:
                    found.setdefault((owner, match.group(1), tuple(t for t, _ in params)), tuple(n for _, n in params))
    return found


@lru_cache(maxsize=4)
def parameter_renames(old_zip: str, new_zip: str) -> tuple[dict, ...]:
    """One record per method present in both bundles with the same parameter types and at least one renamed parameter."""
    old, new = _declarations(Path(old_zip)), _declarations(Path(new_zip))
    records = []
    for key in sorted(old.keys() & new.keys()):
        if old[key] == new[key]:
            continue
        owner, method, types = key
        records.append({"class": owner, "method": method, "types": list(types),
                        "renamed": [{"type": t, "old": a, "new": b} for t, a, b in zip(types, old[key], new[key]) if a != b]})
    return tuple(records)


@lru_cache(maxsize=4)
def _declarations_cached(zip_path: str) -> dict[tuple[str, str, tuple[str, ...]], tuple[str, ...]]:
    return _declarations(Path(zip_path))


def parameter_names(core: Path, owner: str, method: str, types: tuple[str, ...]) -> tuple[str, ...] | None:
    """The parameter names the core's `starfarer.api.zip` gives one method (dotted owner, types as written in source), or
    None without the zip or the declaration. A gate built on it fails closed (jar_call_rewrites' meaning gate, 100.22)."""
    source = source_zip_beside(core)
    if source is None:
        return None
    try:
        return _declarations_cached(str(source.resolve())).get((owner, method, types))
    except (OSError, zipfile.BadZipFile):
        return None


def source_zip_beside(api_jar_or_core: Path) -> Path | None:
    path = Path(api_jar_or_core)
    folder = path if path.is_dir() else path.parent
    candidate = folder / SOURCE_ZIP
    return candidate if candidate.is_file() else None


def render_rename(record: dict) -> str:
    changes = "; ".join(f"{r['type']} {r['old']} -> {r['new']}" for r in record["renamed"])
    return f"{record['class']}.{record['method']}({', '.join(record['types'])}): {changes}"
