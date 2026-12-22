"""Fixers for a player.faction 0.98.5a asks more of (ROADMAP-3 104.23): the New Game portrait lists and the respawn fleets. Each
adds a copy of the mod's own entry and changes nothing else."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from bridgeforge.scan.scan_json_load import blank_comments, comment_load_problems
from bridgeforge.scan.scan_player_faction import PLAYER_FACTION, _replaces_player_faction, missing_respawn_fleets, new_game_portrait_gaps
from bridgeforge.scan.scanner import _parse_json

from .common import FileChange, FixerError, _decode, _encode

_TOKEN = re.compile(r'"(?:\\.|[^"\\\n])*"|[\[\]{}]')


def _member_span(plain: str, key: str) -> tuple[int, int]:
    """Where the one `"key": [..]` or `"key": {..}` member starts and ends in comment-blanked text."""
    starts = list(re.finditer(rf'"{re.escape(key)}"\s*:\s*(?=[\[{{])', plain))
    if len(starts) != 1:
        raise FixerError(f'{len(starts)} "{key}" entries in {PLAYER_FACTION}; edit by hand.')
    depth = 0
    for token in _TOKEN.finditer(plain, starts[0].end()):
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(token.group(), 0)
        if depth == 0:
            return starts[0].start(), token.end()
    raise FixerError(f'The "{key}" entry in {PLAYER_FACTION} is not closed; edit by hand.')


def _with_copies(text: str, key: str, names: list[str]) -> str:
    """`text` with a copy of the `key` member under each of `names`, placed before it on its own line."""
    start, end = _member_span(blank_comments(text), key)
    line_start = text.rfind("\n", 0, start) + 1
    indent = text[line_start:start]
    newline = "\r\n" if "\r\n" in text else "\n"
    separator = newline + indent if not indent.strip() else " "
    body = text[start + len(key) + 2:end]
    return text[:start] + "".join(f'"{name}"{body},{separator}' for name in names) + text[start:]


def _without_duplicates(pairs: list[tuple[str, object]]) -> dict:
    """The game's loader refuses a file with the same key twice in one object; Python's keeps the last."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise FixerError(f"{PLAYER_FACTION} would hold, or holds, the same key twice in one object; edit by hand.")
    return dict(pairs)


def _fixed(root: Path, section: str, copies: dict[str, list[str]]) -> list[FileChange]:
    """`copies` is {existing key of `section`: new names}. Refuses an edit that would change anything else."""
    path = root / PLAYER_FACTION
    raw = path.read_bytes()
    try:
        text, had_bom = _decode(raw)
    except UnicodeDecodeError as exc:
        raise FixerError(f"{path} is not UTF-8; fix data-file-not-utf8 first.") from exc
    try:
        before = _parse_json(text)[0]
        after_text = text
        for key, names in copies.items():
            after_text = _with_copies(after_text, key, names)
        after = _parse_json(after_text, object_pairs_hook=_without_duplicates)[0]
    except json.JSONDecodeError as exc:
        raise FixerError(f"{path} does not parse, before or after the edit: {exc}") from exc
    expected = copy.deepcopy(before)
    for key, names in copies.items():
        for name in names:
            expected[section][name] = copy.deepcopy(before[section][key])
    if comment_load_problems(after_text) != comment_load_problems(text):
        raise FixerError(f"{path}: the edit would change where the game cuts a # comment; edit by hand.")
    if after != expected:
        raise FixerError(f"{path}: the edit would change more than the added entries; edit by hand.")
    return [FileChange(path=path, before=raw, after=_encode(after_text, had_bom))]


def _core(options: dict, finding: str) -> Path:
    if not options.get("vanilla_core"):
        raise FixerError(f"--vanilla-core is required for {finding}.")
    return Path(options["vanilla_core"]).expanduser().resolve()


def _portrait_copies(root: Path, genders: list[str]) -> list[FileChange]:
    if not genders:
        raise FixerError("The New Game portrait lists need no copy.")
    portraits = (_parse_json((root / PLAYER_FACTION).read_text(encoding="utf-8-sig"))[0].get("portraits")) or {}
    for gender in genders:
        if f"player_{gender}" in portraits or not portraits.get(f"standard_{gender}"):
            raise FixerError(f"No standard_{gender} portraits to copy, or an empty player_{gender} list is already there; edit by hand.")
    return _fixed(root, "portraits", {f"standard_{gender}": [f"player_{gender}"] for gender in genders})


def _fix_player_new_game_portraits_missing(root: Path, options: dict) -> list[FileChange]:
    return _portrait_copies(root, new_game_portrait_gaps(root, _core(options, "player-new-game-portraits-missing"))[0])


def _fix_player_portraits_not_at_new_game(root: Path, options: dict) -> list[FileChange]:
    return _portrait_copies(root, new_game_portrait_gaps(root, _core(options, "player-portraits-not-at-new-game"))[1])


def _fix_player_respawn_fleet_missing(root: Path, options: dict) -> list[FileChange]:
    """The missing respawn fleets as copies of the mod's own `shuttle`."""
    fleets = missing_respawn_fleets(root, _core(options, "player-respawn-fleet-missing"))
    if not fleets:
        raise FixerError("No respawn fleet is missing.")
    if not _replaces_player_faction(root):
        raise FixerError("settings.json's ext_respawnFleetId names no fleet of the player faction; correct it by hand.")
    if "shuttle" in fleets:
        raise FixerError("The mod has no shuttle fleet to copy; name its respawn ship by hand.")
    return _fixed(root, "fleetCompositions", {"shuttle": fleets})
