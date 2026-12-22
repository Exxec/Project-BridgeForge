"""Fixer: faction-commander-skill-unregistered (ROADMAP-3 104.20)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from bridgeforge.scan.scan_commander_skills import FINDING, unregistered_commander_skills
from bridgeforge.scan.scanner import _parse_json

from .common import FileChange, FixerError, _decode, _encode
from .encoding import _game_comment_start

_LIST = re.compile(r"""["']commanderSkills["']\s*:\s*\[""")


def _without_comments(text: str) -> str:
    """`text` with every `#` comment blanked by spaces, so offsets stay the same."""
    lines = []
    for line in text.splitlines(keepends=True):
        start = _game_comment_start(line)
        body = line.rstrip("\r\n")
        lines.append(line if start is None else body[:start] + " " * (len(body) - start) + line[len(body):])
    return "".join(lines)


def _drop_entries(text: str, skills: list[str]) -> str:
    """`text` without `skills` in its one commanderSkills list; an entry alone on its line takes the line with it."""
    plain = _without_comments(text)
    lists = list(_LIST.finditer(plain))
    if len(lists) != 1:
        raise FixerError(f"{len(lists)} commanderSkills lists; edit by hand.")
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


def _fix_faction_commander_skill_unregistered(root: Path, options: dict) -> list[FileChange]:
    """Remove the unregistered skills from each faction's commanderSkills and change nothing else. Needs the target core."""
    if not options.get("vanilla_core"):
        raise FixerError(f"--vanilla-core is required for {FINDING}.")
    hits = unregistered_commander_skills(root, Path(options["vanilla_core"]).expanduser().resolve())
    if not hits:
        raise FixerError("No faction's commanderSkills lists an unregistered skill.")
    changes = []
    for path, hit in hits.items():
        raw = path.read_bytes()
        text, had_bom = _decode(raw)
        after = _drop_entries(text, hit["skills"])
        try:
            before_data, after_data = _parse_json(text)[0], _parse_json(after)[0]
        except json.JSONDecodeError as exc:
            raise FixerError(f"Edited {path} failed to re-parse: {exc}") from exc
        doctrine = before_data["factionDoctrine"]
        doctrine["commanderSkills"] = [s for s in doctrine["commanderSkills"] if s not in hit["skills"]]
        if after_data != before_data:
            raise FixerError(f"{path}: the edit would change more than the unregistered skills; edit by hand.")
        changes.append(FileChange(path=path, before=raw, after=_encode(after, had_bom)))
    return changes
