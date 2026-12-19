"""`roadmap-archive-done`: move finished top-level items out of the active roadmap page (ROADMAP-3 item 101).

An item moves when every sub-item it owns is DONE or CLOSED: the sub-items inside its block and any sub-item elsewhere that
carries its number (96.8-96.17 sit under item 95's heading). A top-level item without sub-items moves on its own DONE or
CLOSED status. The block moves byte for byte to `docs/archive/<page>-done.md` and leaves a one-line pointer
`**NN. Title** Moved to docs/archive/ROADMAP-3-done.md (all done).`; `roadmap_lint.roadmap_text` reads that file too, so the
Done-evidence ratchet keeps the moved items.
"""
from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path

from .roadmap_status import DEFAULT_ACTIVE, FINISHED, StatusError, analyse, done_archive, line_ending, lines_of, read_raw
from .safeio import atomic_write_text

ARCHIVE_HEADER = ("# {name}: finished items moved out of {page}\n\nMoved here verbatim by `bridgeforge roadmap-archive-done "
                  "--apply` (ROADMAP-3 item 101); {page} keeps a one-line pointer for each.\n")


@dataclass(frozen=True)
class Move:
    id: str
    title: str
    start: int  # 0-based first line
    end: int  # exclusive
    pointer: str


def finished_items(text: str, destination: str) -> list[Move]:
    """The top-level items of `text` whose own work is all DONE or CLOSED, with the pointer each leaves behind."""
    result = analyse(text)
    if result["errors"]:
        raise StatusError("fix the roadmap first: " + "; ".join(f"line {e['line']}: {e['error']}" for e in result["errors"]))
    items, statuses = result["items"], result["statuses"]

    def finished(item_id: str) -> bool:
        return item_id in statuses and statuses[item_id]["state"] in FINISHED

    moves = []
    for top in (i for i in items if i.kind == "top"):
        owned = [i.id for i in items if i.kind == "sub" and (top.index < i.index < top.end or i.id.split(".")[0] == top.id)]
        done = all(finished(i) for i in owned) if top.has_subs else finished(top.id)
        if done and (owned or not top.has_subs):
            pointer = f"**{top.id}. {top.title}** Moved to {destination} (all done)."
            moves.append(Move(top.id, top.title, top.index, top.end, pointer))
    return moves


def move_text(source: str, archive: str | None, moves: list[Move], archive_name: str, page: str) -> tuple[str, str]:
    """(new source, new archive): each move's block replaced by its pointer and appended to the archive verbatim."""
    eol = line_ending(source)
    lines = lines_of(source)
    blocks = {m.id: eol.join(lines[m.start:m.end]) + eol for m in moves}
    new_lines = list(lines)
    for move in sorted(moves, key=lambda m: m.start, reverse=True):
        new_lines[move.start:move.end] = [move.pointer]
    new_source = eol.join(new_lines) + (eol if source.endswith("\n") else "")
    new_archive = archive if archive is not None else ARCHIVE_HEADER.format(name=archive_name, page=page).replace("\n", eol)
    for move in sorted(moves, key=lambda m: m.start):
        new_archive = new_archive.rstrip("\r\n") + eol + eol + blocks[move.id]
    _verify(source, new_source, new_archive, moves, blocks)
    return new_source, new_archive


def _verify(source: str, new_source: str, new_archive: str, moves: list[Move], blocks: dict[str, str]) -> None:
    """Every block appears verbatim in the archive, and the new source with each pointer swapped back is the old source."""
    for move in moves:
        if blocks[move.id] not in new_archive:
            raise StatusError(f"internal error: item {move.id}'s block is not verbatim in the archive")
    pointers = {m.pointer: blocks[m.id] for m in moves}
    eol = line_ending(source)
    rebuilt = "".join(pointers.get(line, line + eol) for line in lines_of(new_source))
    if rebuilt.rstrip("\r\n") != source.rstrip("\r\n"):
        raise StatusError("internal error: the source minus the moved blocks is not the old source")


def add_parser(subcommands) -> None:
    archive = subcommands.add_parser("roadmap-archive-done", help="list (or with --apply move) the roadmap's top-level items whose every sub-item is DONE or CLOSED to docs/archive/<page>-done.md, leaving a one-line pointer")
    archive.add_argument("--roadmap", type=Path, default=DEFAULT_ACTIVE)
    archive.add_argument("--to", type=Path, help="destination (default docs/archive/<page>-done.md beside the roadmap; roadmap-lint reads only the default)")
    archive.add_argument("--apply", action="store_true", help="move them; without it, only list them")


def run_cli(args: argparse.Namespace) -> int:
    roadmap = Path(args.roadmap)
    target = Path(args.to) if args.to else done_archive(roadmap)
    try:
        destination = os.path.relpath(target, roadmap.parent).replace("\\", "/")
    except ValueError:  # another drive on Windows
        destination = target.resolve().as_posix()
    source = read_raw(roadmap)
    try:
        moves = finished_items(source, destination)
    except StatusError as error:
        print(f"roadmap-archive-done: {error}")
        return 1
    print(f"{len(moves)} finished item(s) in {roadmap.name}" + ("" if args.apply or not moves else " (dry run; --apply moves them)"))
    for move in moves:
        print(f"  {move.id}. {move.title} (lines {move.start + 1}-{move.end})")
    if not args.apply or not moves:
        return 0
    old_archive = read_raw(target) if target.is_file() else None
    try:
        new_source, new_archive = move_text(source, old_archive, moves, target.stem, roadmap.name)
    except StatusError as error:
        print(f"roadmap-archive-done: {error}")
        return 1
    atomic_write_text(target, new_archive, newline="")
    try:
        atomic_write_text(roadmap, new_source, newline="")
    except OSError:
        if old_archive is None:
            target.unlink()
        else:
            atomic_write_text(target, old_archive, newline="")
        raise
    print(f"moved {len(moves)} item(s) to {destination}; regenerate the board (`roadmap-board --write docs/ROADMAP_BOARD.md`)")
    return 0
