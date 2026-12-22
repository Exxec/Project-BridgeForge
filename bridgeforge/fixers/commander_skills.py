"""Fixer: faction-commander-skill-unregistered (ROADMAP-3 104.20)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from bridgeforge.scan.scan_commander_skills import FINDING, unregistered_faction_skills
from bridgeforge.scan.scan_json_load import game_comment_start
from bridgeforge.scan.scanner import _parse_json

from .common import FileChange, FixerError, _decode, _encode


def _without_comments(text: str) -> str:
    """`text` with every `#` comment blanked by spaces, so offsets stay the same."""
    lines = []
    for line in text.splitlines(keepends=True):
        start = game_comment_start(line)
        body = line.rstrip("\r\n")
        lines.append(line if start is None else body[:start] + " " * (len(body) - start) + line[len(body):])
    return "".join(lines)


def _drop_entries(text: str, key: str, skills: list[str]) -> str:
    """`text` without `skills` in its one `key` list; an entry alone on its line takes the line with it."""
    plain = _without_comments(text)
    lists = list(re.finditer(rf"""["']{key}["']\s*:\s*\[""", plain))
    if len(lists) != 1:
        raise FixerError(f"{len(lists)} {key} lists; edit by hand.")
    start, end = lists[0].end(), plain.index("]", lists[0].end())
    names = "|".join(re.escape(s) for s in skills)
    entry = re.compile(rf"""(?P<q>["'])(?:{names})(?P=q)[ \t]*,?""")
    for match in reversed(list(entry.finditer(plain, start, end))):
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        alone = line_start >= start and 0 <= line_end <= end and not (plain[line_start:match.start()] + plain[match.end():line_end]).strip()
        cut = (line_start, line_end + 1) if alone else match.span()
        text = text[:cut[0]] + text[cut[1]:]
    return text


def _named_by_scan(root: Path, options: dict) -> dict[Path, dict[str, list[str]]] | None:
    """The entries the caller's own scan reported ({file: {list: [ids]}}), or None without one. `revive` scans with the
    dependencies' folders, so its findings already leave out a skill a dependency registers."""
    rows = [f for f in options.get("scan_findings") or [] if f.get("id") == FINDING and f.get("file")]
    named: dict[Path, dict[str, list[str]]] = {}
    for row in rows:
        for key, _, skill in (str(e).partition(":") for e in row.get("evidence") or []):
            named.setdefault(root / row["file"], {}).setdefault(key, []).append(skill)
    return named or None


def _fix_faction_commander_skill_unregistered(root: Path, options: dict) -> list[FileChange]:
    """Remove the unregistered skills from each faction's commanderSkills and officerSkills and change nothing else. Needs the
    target core; `provider_roots` (mods folders) for a mod whose dependencies register skills."""
    if not options.get("vanilla_core"):
        raise FixerError(f"--vanilla-core is required for {FINDING}.")
    hits = _named_by_scan(root, options) or unregistered_faction_skills(
        root, Path(options["vanilla_core"]).expanduser().resolve(), options.get("provider_roots"))
    if not hits:
        raise FixerError("No faction lists an unregistered commander or officer skill.")
    changes = []
    for path, lists in hits.items():
        raw = path.read_bytes()
        try:
            text, had_bom = _decode(raw)
        except UnicodeDecodeError as exc:
            raise FixerError(f"{path} is not UTF-8; fix data-file-not-utf8 first.") from exc
        after = text
        for key, skills in lists.items():
            after = _drop_entries(after, key, list(skills))
        try:
            expected, edited = json.loads(json.dumps(_parse_json(text)[0])), _parse_json(after)[0]
        except json.JSONDecodeError as exc:
            raise FixerError(f"Edited {path} failed to re-parse: {exc}") from exc
        for key, skills in lists.items():
            expected["factionDoctrine"][key] = [s for s in expected["factionDoctrine"][key] if s not in list(skills)]
        if edited != expected:
            raise FixerError(f"{path}: the edit would change more than the unregistered skills; edit by hand.")
        changes.append(FileChange(path=path, before=raw, after=_encode(after, had_bom)))
    return changes
