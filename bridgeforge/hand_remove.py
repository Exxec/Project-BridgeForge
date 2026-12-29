"""`bridgeforge remove WORKSPACE PATH... --reason TEXT` (ROADMAP 77.27): a hand removal that leaves a record.

Files moved by hand into `scratch/removed/` carried no reason, so a mistaken move shipped (FIX-001). This moves each file from
`working/` to `<workspace>/scratch/removed/<YYYY-MM-DD>/<same relative path>`, writes a `files` entry per path to
`working/reports/REMOVALS.json`, and refuses while another file in `working/` still mentions the removed file's id (its name
without extension, or the id written inside it) or its path, or needs an image whose name the game derives, unless
`--force-dangling` (then the referencing files are written into the recorded reason).
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path, PurePosixPath

from .removals import FILES_CATEGORY, REMOVALS_FILE, SOURCES, add_removals, covers, load_removals, make_entry
from .safeio import UnsafePathError, _is_link, safe_unlink

REMOVED_DIR = "scratch/removed"
TEXT_SUFFIXES = {".csv", ".json", ".ship", ".variant", ".wpn", ".skin", ".faction", ".proj", ".system", ".fighter", ".java",
                 ".txt", ".jason", ".mode", ".shot", ".market", ".map", ".kt", ".xml", ".properties", ".sm"}
MAX_REFERENCES_SHOWN = 8
# The key by which a spec file names itself. The game knows it by that id, not by the file's name (RC8-104).
OWN_ID_KEYS = {".variant": "variantId", ".ship": "hullId", ".skin": "skinHullId", ".wpn": "id", ".proj": "id", ".system": "id", ".faction": "id"}

UNKNOWN_ID_NOTE = " [the file does not parse and its own id cannot be told, so files that use it by that id were not looked for]"


class RemoveError(ValueError):
    """The removal was refused; nothing was moved."""


def _relative(working: Path, raw: str) -> str:
    text = raw.replace("\\", "/").strip()
    pure = PurePosixPath(text)
    if not text or pure.is_absolute() or re.match(r"^[A-Za-z]:", text) or ".." in pure.parts:
        raise RemoveError(f"{raw!r}: give a path below working/ (no absolute path, no `..`)")
    relative = pure.as_posix().removeprefix("./")
    if relative.casefold() == REMOVALS_FILE.casefold():
        raise RemoveError(f"{raw!r}: the removal record itself cannot be removed")
    current = working
    for part in PurePosixPath(relative).parts:
        current = current / part
        if _is_link(current):
            raise RemoveError(f"{raw!r}: {part} is a link or junction; refusing")
    if not current.is_file():
        raise RemoveError(f"{raw!r}: not a file in working/ ({'a folder' if current.is_dir() else 'missing'}); remove files one by one")
    return relative


def _text_files(working: Path, skip: set[str]) -> list[tuple[str, Path]]:
    found = []
    for current, dirs, files in os.walk(working):
        here = Path(current)
        dirs[:] = [d for d in dirs if not _is_link(here / d)]
        for name in files:
            path = here / name
            relative = path.relative_to(working).as_posix()
            if path.suffix.lower() in TEXT_SUFFIXES and relative.casefold() not in skip and relative != REMOVALS_FILE:
                found.append((relative, path))
    return found


def find_references(working: Path, relatives: list[str]) -> dict[str, list[str]]:
    """Per removed path, the other files in working/ whose text holds its id (the file's name without extension, or the id written in it) or
    its path in any letter case (`Icon.png` finds `icon.png` on Windows), the specs that need it as an image the game derives, and the jar
    classes that name it. Files removed together ignore each other."""
    skip = {r.casefold() for r in relatives}
    ids = {r: _own_ids(working, r, skip) for r in relatives}
    patterns = {r: re.compile((rf"(?<!\w)(?:{'|'.join(map(re.escape, ids[r]))})(?!\w)|" if ids[r] else "") + rf"(?i:{re.escape(r)}|(?<!\w){re.escape(PurePosixPath(r).name)}(?!\w))")
                for r in relatives}
    hits: dict[str, list[str]] = {r: [] for r in relatives}
    for relative, path in _text_files(working, skip):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for removed, pattern in patterns.items():
            if pattern.search(text):
                hits[removed].append(relative)
    for removed, users in _derived_images(working, relatives, skip).items():
        hits[removed].extend(user for user in users if user.partition(" (")[0] not in hits[removed])
    for removed, classes in _jar_references(working, {r: _jar_text(r, ids[r]) for r in relatives}, ids, skip).items():
        hits[removed].extend(classes)
    return {r: files for r, files in hits.items() if files}


def _inner_id(path: Path, *, whole: bool = False) -> str | None:
    """The id a spec file gives itself: "" when it has none, None when it cannot be told. From one that does not parse, the first text behind
    its id's key: a damaged `khopesh.variant` that wing_data.csv uses was said to be used by nothing (106.3).
    With `whole`, None for such a file: the game does not read it, so it keeps no id alive."""
    from .scan.scan_json import _load_lenient_json_file

    key = OWN_ID_KEYS.get(path.suffix.lower())
    if key is None:
        return ""
    data = _load_lenient_json_file(path)
    if isinstance(data, dict):
        inner = data.get(key)
        return inner.strip() if isinstance(inner, str) else ""
    if whole:
        return None
    try:
        found = re.search(rf"""(?m)^[^#\n]*?(?<!\w){key}["']?\s*:\s*["']?([\w.-]+)""", path.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return None  # `unknown_ids` says so in the record
    return found.group(1) if found else None


def _specs(working: Path, suffix: str) -> list[Path]:
    """The files of this kind the game reads: of two with one id, a spare in another folder keeps nothing alive."""
    from .scan.scan_spec_files import SPEC_FOLDERS, spec_files

    if suffix in SPEC_FOLDERS:
        return spec_files(working, suffix)
    return sorted((working / "data" / "world" / "factions").glob(f"*{suffix}"))


def _own_ids(working: Path, removed: str, skip: set[str]) -> list[str]:
    """The ids by which only this file is known: its name without extension, and the id the file gives itself when that is another one
    (`khopesh.variant` holds `hop_Escort`, and wing_data.csv says `hop_Escort`; RC8-104, RC8-95). An id that another file of the kind, which
    stays, gives itself too is not lost with this one: removing the copy of a loadout was refused for the loadout's users (106.3)."""
    path = PurePosixPath(removed)
    inner = _inner_id(working / removed)
    own = list(dict.fromkeys([path.stem, *([inner] if inner else [])]))
    if not inner:
        return own
    stays = (other for other in _specs(working, path.suffix.lower()) if other.relative_to(working).as_posix().casefold() not in skip)
    return [ident for ident in own if ident != inner] if any(_inner_id(other, whole=True) == inner for other in stays) else own


def unknown_ids(working: Path, relatives: list[str]) -> list[str]:
    """The files whose own id cannot be told, so that nothing could be looked up by it."""
    return [removed for removed in relatives if _inner_id(working / removed) is None]


def _derived_images(working: Path, relatives: list[str], skip: set[str]) -> dict[str, list[str]]:
    """Per removed image, the specs that need it although nothing writes its name: the glows of a phase hull (RC8-51, Fatal when missing) and
    the later frames of an animated weapon."""
    from .phase_sprites import VANILLA_PHASE_SYSTEMS, hull_facts, light_index, phase_sprite_paths, phase_systems
    from .scan.scan_json import _load_lenient_json_file
    from .scan.scan_spec_files import spec_files
    from .vendor_closure import animation_frames

    found: dict[str, list[str]] = {removed: [] for removed in relatives if removed.lower().endswith(".png")}
    if not found:
        return {}
    by_name = {removed.casefold(): removed for removed in found}
    index = light_index(working)
    systems = {**VANILLA_PHASE_SYSTEMS, **phase_systems([index])}
    needs: list[tuple[Path, str, str]] = []  # (the spec, the image, why)
    for ident, spec_path in {**index.skin, **index.ship}.items():
        paths = phase_sprite_paths(ident, [index], systems)
        if ident not in index.rows["hull"] and (ident in index.ship or hull_facts(ident, [index]) is None):
            paths = _possible_glows(_load_lenient_json_file(spec_path), systems)  # its row is the game's: whether it phases is not known here
        needs += [(spec_path, image, why) for image, why in paths]
    for spec_path in spec_files(working, ".wpn"):
        spec = _load_lenient_json_file(spec_path)
        needs += [(spec_path, image, why) for image, why in (animation_frames(spec) if isinstance(spec, dict) else [])]
    for spec_path, image, why in needs:
        removed, user = by_name.get(image.casefold()), spec_path.relative_to(working).as_posix()
        if removed is not None and user.casefold() not in skip:
            found[removed].append(f"{user} ({why})")
    return found


def _possible_glows(spec: object, systems: dict[str, tuple[str, str]]) -> list[tuple[str, str]]:
    sprite = spec.get("spriteName") if isinstance(spec, dict) else None
    if not isinstance(sprite, str) or not sprite:
        return []
    stem = sprite.replace("\\", "/").lstrip("/")[:-4]
    return [(f"{stem}{suffix}.png", "a phase hull's glow, should this one phase; its row is not in the mod")
            for suffix in sorted({suffix for pair in systems.values() for suffix in pair if suffix})]


def _jar_text(removed: str, ids: list[str]) -> re.Pattern[str]:
    """What in a jar's string names this file: its path or file name anywhere in the string, or the whole string being one of its ids or
    its path without the extension. An id inside a sentence is a word (`readme`, `icon`), not a reference."""
    path = PurePosixPath(removed)
    whole = [*ids, path.with_suffix("").as_posix()]
    inside = [removed, path.name]
    if path.suffix.lower() == ".java":
        inside.append(".".join(path.with_suffix("").parts))
    return re.compile(rf"\A(?:{'|'.join(map(re.escape, whole))})\Z|(?<!\w)(?i:{'|'.join(map(re.escape, inside))})(?!\w)")


def _is_source_of(removed: str, class_name: str) -> bool:
    """Whether this script is the source of that class: a loose script by its whole path, any other below some source folder."""
    script = removed[:-len(".java")]
    return script == class_name or (not script.startswith("data/") and script.endswith("/" + class_name))


def _jar_references(working: Path, patterns: dict[str, re.Pattern[str]], ids: dict[str, list[str]], skip: set[str]) -> dict[str, list[str]]:
    """Per removed path, the classes in the mod's loaded jars that name it in a string or, for a script, use its class: text files alone missed what
    only compiled code uses (106.3 A14). A script whose class a jar itself holds is a copy the game never compiles: not counted.
    Every such name holds one of the file's ids, in some letter case, so a class without those bytes is not parsed."""
    from .translation_formats import _mutf8_encode
    from .scan.scan_classfile import _loaded_mod_jars, _parse_class_file, iter_class_files_in_jars

    hits: dict[str, list[str]] = {removed: [] for removed in patterns}
    marks = {removed: [_mutf8_encode(ident).lower() for ident in {PurePosixPath(removed).stem, *ids[removed]}] for removed in patterns}
    jars = [jar for jar in _loaded_mod_jars(working) if jar.relative_to(working).as_posix().casefold() not in skip]
    scripts = {removed: removed[:-len(".java")] for removed in patterns if removed.lower().endswith(".java")}
    held: set[str] = set()  # the scripts whose class a jar holds
    for jar, member, data in iter_class_files_in_jars(jars):
        lowered = data.lower()
        named = [removed for removed, found in marks.items() if any(mark in lowered for mark in found)]
        info = _parse_class_file(data) if named else None
        if info is None:
            continue
        held |= {removed for removed in named if removed in scripts and _is_source_of(removed, info.this_class)}
        for removed in named:
            script = scripts.get(removed)
            uses = script is not None and any(name == script or name.startswith(script + "$") for name in info.referenced_classes)
            if uses or any(patterns[removed].search(text) for text in info.string_constants):
                hits[removed].append(f"{jar.relative_to(working).as_posix()}!{member}")
    return {removed: files for removed, files in hits.items() if files and removed not in held}


def _move(source: Path, destination: Path, working: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, destination)
    except OSError:
        try:
            shutil.copy2(source, destination)
            safe_unlink(source, [working])
        except (OSError, UnsafePathError):
            if source.is_file():  # still in place: the copy is not the only one
                destination.unlink(missing_ok=True)
            raise


def remove_files(workspace: Path, paths: list[str], *, reason: str, source: str = "owner", force_dangling: bool = False,
                 when: str | None = None) -> list[dict]:
    """Move `paths` out of working/ and record them; returns the recorded entries. One whose own id cannot be told has that in its reason. Raises RemoveError (nothing moved) on refusal."""
    working = Path(workspace) / "working"
    if not working.is_dir():
        raise RemoveError(f"{workspace} has no working/ folder")
    if not isinstance(reason, str) or not reason.strip():
        raise RemoveError("--reason is required")
    if source not in SOURCES:
        raise RemoveError(f"--source must be one of {', '.join(SOURCES)}")
    relatives = list(dict.fromkeys(_relative(working, raw) for raw in paths))
    if not relatives:
        raise RemoveError("give at least one PATH")
    day = when or date.today().isoformat()
    references = find_references(working, relatives)
    note = ""
    if references:
        lines = [f"{removed} is still referenced by {', '.join(files[:MAX_REFERENCES_SHOWN])}"
                 + (f" (+{len(files) - MAX_REFERENCES_SHOWN} more)" if len(files) > MAX_REFERENCES_SHOWN else "")
                 for removed, files in references.items()]
        if not force_dangling:
            raise RemoveError("refusing, other files still reference what you remove (remove them together, repoint them, or "
                              "pass --force-dangling): " + "; ".join(lines))
        note = " [dangling references accepted: " + "; ".join(lines) + "]"
    unknown = set(unknown_ids(working, relatives))
    entries = [make_entry(FILES_CATEGORY, item=r, reason=reason.strip() + note + (UNKNOWN_ID_NOTE if r in unknown else ""), source=source, when=day)
               for r in relatives]
    target_root = Path(workspace) / REMOVED_DIR / day
    taken = [str(target_root / relative) for relative in relatives if (target_root / relative).exists()]
    if taken:
        raise RemoveError(f"{', '.join(taken)} already exists; refusing to overwrite an earlier removal")
    load_removals(working)  # an unreadable record refuses before anything moves
    moved: list[str] = []
    try:
        for relative in relatives:
            _move(working / relative, target_root / relative, working)
            moved.append(relative)
        add_removals(working, entries)
    except (OSError, ValueError) as exc:  # half a removal has no record (106.3 A14): put every file back
        left = []
        for relative in reversed(moved):
            try:
                shutil.move(str(target_root / relative), str(working / relative))
            except OSError as failure:
                left.append(f"{target_root / relative} ({failure})")
        if left:
            raise RemoveError(f"{exc}; not recorded, and these could not be put back, move them to working/ by hand: {'; '.join(left)}") from exc
        raise RemoveError(f"{exc}; nothing was removed") from exc
    return entries


def unrecorded_removed_files(workspace_root: Path, working: Path) -> list[str]:
    """Files under `<workspace_root>/scratch/removed/` that no `files` REMOVALS entry of `working` covers (posix, relative to it)."""
    base = Path(workspace_root) / REMOVED_DIR
    if not base.is_dir():
        return []
    try:
        entries = [e for e in load_removals(working) if e["category"] == FILES_CATEGORY]
    except ValueError:
        entries = []
    missing = []
    for current, _dirs, files in os.walk(base):
        for name in files:
            relative = (Path(current) / name).relative_to(base).as_posix()
            parts = relative.split("/")
            candidates = {relative}
            if len(parts) > 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[0]):
                candidates.add("/".join(parts[1:]))
            if not any(covers(e, FILES_CATEGORY, c) for e in entries for c in candidates):
                missing.append(relative)
    return sorted(missing)


def add_parser(subcommands) -> None:
    cmd = subcommands.add_parser("remove", help="move files out of working/ into scratch/removed/<date>/ and record them in reports/REMOVALS.json; refuses while other files still reference them (ROADMAP 77.27)")
    cmd.add_argument("workspace", type=Path, help="the folder holding working/")
    cmd.add_argument("paths", nargs="+", metavar="PATH", help="file paths below working/")
    cmd.add_argument("--reason", required=True, help="why the file goes (recorded)")
    cmd.add_argument("--source", choices=SOURCES, default="owner", help="who decided (default owner)")
    cmd.add_argument("--force-dangling", action="store_true", help="remove although other files still reference it; the references are written into the recorded reason")


def run_cli(args) -> int:
    try:
        entries = remove_files(args.workspace, args.paths, reason=args.reason, source=args.source, force_dangling=args.force_dangling)
    except (RemoveError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    for entry in entries:
        print(f"removed {entry['item']} -> {REMOVED_DIR}/{entry['date']}/{entry['item']}" + (UNKNOWN_ID_NOTE if entry["reason"].endswith(UNKNOWN_ID_NOTE) else ""))
    print(f"Recorded {len(entries)} file removal(s) in working/{REMOVALS_FILE}")
    return 0
