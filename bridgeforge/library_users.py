"""`bridgeforge library-users LIBRARY [ROOT...] [--against NEW]`: which mods use which classes and methods of a library mod.

A change to a library names the mods to test again (ROADMAP-3 128.4). Written for RevenantLib, whose own repository cannot see its
users, and works for any library with a jar. What counts as a use:
- a compiled call or field access that reaches the library, also through the mod's own subclass, an array or a lambda;
- a class that extends or implements a library class;
- a class the mod's data names for the game to load, or that a text in its code names exactly (`Class.forName`);
- a loose script that names a library class. What it calls is matched by name only and in all of the mod's scripts, so it may name
  too much, never too little: an overload it does not call, or the same method name on another class.

With --against every use is looked up in both versions, as Java does when the mod runs. A mod that carries its own copy of a library
class is judged as if the game took the library's. Content ids and rules.csv commands a library provides are not looked at. Read-only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import corpus_coverage as cov
from .file_hash import sha256_file
from .library_changes import CLASS, DUTY, FINAL, MEMBER, OBJECT, Change, Key, Library, changes_between, dotted, member_text
from .mod_files import jar_entries, jar_files, read_mod_info
from .parallel import add_jobs_argument, jobs_of, side_by_side
from .progress import Checkpoint, report

SCHEMA_VERSION = 1
CHECKPOINT_NAME = "LIBRARY_USERS.partial.jsonl"
_COMMENT_OR_TEXT = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])+\'|/\*.*?\*/|//[^\n]*', re.DOTALL)
_TYPE = re.compile(r"L([^;]+);")
_INDY = 18
_STRING = 8
_NOT_ALL_READ = cov.Reason("a file could not be read", cov.UNREAD)


class LibraryUsersError(ValueError):
    """The library is not a jar, nor a mod folder that declares one; or there is no mod to look at."""


def library_jar(path: Path) -> Path:
    """The library's jar: itself, or the one its mod folder (or a repository's `working/`) declares."""
    path = Path(path).expanduser().resolve()
    if path.is_file():
        return path
    folder = path / "working" if (path / "working" / "mod_info.json").is_file() else path
    jars = [jar for jar in jar_files(folder, read_mod_info(folder) or {}) if jar.is_file()]
    if len(jars) != 1:
        raise LibraryUsersError(f"{path}: {len(jars)} declared jar(s) found; name the jar itself.")
    return jars[0]


@lru_cache(maxsize=4)
def _cached(jar: str, _mtime: int, _size: int) -> Library:
    return Library.read(Path(jar))


def _library(jar: Path) -> Library:
    """Read once per process and version of the file."""
    stat = jar.stat()
    return _cached(str(jar), stat.st_mtime_ns, stat.st_size)


class _Uses:
    """What one mod uses, each with the places that do, and what of it a new version breaks."""

    def __init__(self, library: Library, changes: list[Change]) -> None:
        self.library = library
        self.classes: dict[str, set[str]] = {}
        self.members: dict[str, set[str]] = {}
        self.extends: dict[str, set[str]] = {}
        self.missing: dict[str, set[str]] = {}
        self.broken: dict[str, set[str]] = {}
        self.carried: set[str] = set()  # what a script can reach through the mod's own jar classes without naming the library
        self.own: set[str] = set()
        self._changes: dict[tuple[str, str], list[Change]] = {}
        for change in changes:
            self._changes.setdefault((change.owner, change.kind), []).append(change)

    def _break(self, name: str, kind: str, place: str, *, keys: set[Key] | None = None, but: set[Key] | None = None) -> None:
        for change in self._changes.get((name, kind), []):
            if (keys is None or change.key in keys) and not (but and change.key in but):
                self.broken.setdefault(change.what, set()).add(place)

    def named(self, name: str, place: str) -> None:
        self.classes.setdefault(dotted(name), set()).add(place)
        self._break(name, CLASS, place)

    def used(self, name: str, key: Key, place: str) -> None:
        """A member asked for on a library class. One that is not there is told apart from one the library cannot know about."""
        found = self.library.members(name).get(key)
        if found is None:
            if self.library.complete(name):
                self.missing.setdefault(member_text(name, key), set()).add(place)
            return
        self.members.setdefault(member_text(found[0], key), set()).add(place)
        self._break(name, MEMBER, place, keys={key})

    def heir(self, name: str, place: str, defined: set[Key] | None) -> None:
        """A class below the library class; `defined` is what it defines itself, None when that is not known."""
        for ancestor in self.library.ancestors(name):
            if ancestor in self.library:
                self.extends.setdefault(dotted(ancestor), set()).add(place)
        self.named(name, place)
        self._break(name, DUTY, place, but=defined)
        self._break(name, FINAL, place, keys=defined)
        for key in (defined or set()) & self.library.members(name).keys():
            if key[0] != "<init>":
                self.members.setdefault(member_text(self.library.members(name)[key][0], key), set()).add(f"{place} (overrides)")

    def as_dict(self) -> dict[str, dict[str, list[str]]]:
        return {name: {key: sorted(places) for key, places in sorted(getattr(self, name).items())}
                for name in ("classes", "members", "extends", "missing", "broken")}


def _reached(world: dict[str, Any], library: Library, name: str) -> tuple[list[str], set[Key]]:
    """(the library classes met first on the way up from `name`, what the mod's own classes on the way define)."""
    found: list[str] = []
    defined: set[Key] = set()
    waiting, seen = [name], set()
    while waiting:
        current = waiting.pop(0)
        if current in seen or current == OBJECT:
            continue
        seen.add(current)
        if current in library:
            found.append(current)
        elif current in world:
            defined |= world[current].methods.keys() | world[current].fields.keys()
            waiting += [parent for parent in (world[current].super_class, *world[current].interfaces) if parent]
    return found, defined


def _strip_array(name: str) -> str:
    match = _TYPE.fullmatch(name.lstrip("[")) if name.startswith("[") else None
    return match.group(1) if match else name


def _lambdas(pool: list[tuple | None]) -> list[tuple[str, str]]:
    """[(the interface a lambda stands for, the method it is)]: in the class file only an invokedynamic's name and type say so."""
    found = []
    for entry in pool:
        if entry is None or entry[0] != _INDY:
            continue
        name_type = pool[entry[2]] if 0 < entry[2] < len(pool) else None
        texts = [pool[index] if 0 < index < len(pool) else None for index in (name_type[1:3] if name_type else ())]
        if len(texts) == 2 and all(text is not None and isinstance(text[1], str) for text in texts):
            made = _TYPE.fullmatch(texts[1][1].rpartition(")")[2])  # type: ignore[index]
            if made:
                found.append((made.group(1), texts[0][1]))  # type: ignore[index]
    return found


def _texts(pool: list[tuple | None]) -> set[str]:
    entries = [pool[entry[1]] for entry in pool if entry is not None and entry[0] == _STRING and 0 < entry[1] < len(pool)]
    return {entry[1].replace(".", "/") for entry in entries if entry is not None and isinstance(entry[1], str)}


def _compiled(jars: list[Path], uses: _Uses, unread: list[str]) -> list[str]:
    """Adds what the mod's jars use; returns the library classes they hold a copy of."""
    from .bytecode.jar_audit import ClassFileError, parse_constant_pool, referenced_class_names, referenced_members
    from .rebuild_jar import _parse_class
    from .scan.scan_classfile import iter_class_files_in_jars

    library = uses.library
    world: dict[str, Any] = {}
    found = []
    for jar, member, data in iter_class_files_in_jars(jars, unread, skipped_entries=unread):
        parsed = _parse_class(data)
        try:
            pool = parse_constant_pool(data)
        except ClassFileError:
            parsed = None  # named as unread just below
        if parsed is None:
            unread.append(f"{jar.name}!{member}")
            continue
        # A class in two of the mod's jars: the game takes one, so what either uses counts
        world.setdefault(parsed.class_name, parsed)
        same = parsed.class_name in library and parsed.methods.keys() == library.classes[parsed.class_name].methods.keys() \
            and parsed.referenced_classes == library.classes[parsed.class_name].referenced_classes
        if not same:  # its copy of a library class uses the library as the library itself does
            found.append((f"{jar.name}!{parsed.class_name}", parsed, pool, referenced_class_names(pool), referenced_members(pool)))
    uses.own = set(world) - set(library.classes)
    for place, parsed, pool, classes, members in found:
        handed = {name for _member, descriptor in (*parsed.methods, *parsed.fields) for name in _TYPE.findall(descriptor)}
        for name in sorted(handed & library.classes.keys() - {parsed.class_name}):  # only its descriptor says so: `Tools get()`
            uses.named(name, place)
            uses.carried.add(name)
        for name in {_strip_array(name) for name in classes} | {text for text in _texts(pool) if text in library}:
            if name in library and name != parsed.class_name:
                uses.named(name, place)
        for owner, name, descriptor in members:
            reached, defined = _reached(world, library, _strip_array(owner))
            key = (name, descriptor)
            if key in defined or (name == "<init>" and owner not in library) or owner.startswith("["):
                continue
            at = [one for one in reached if key in library.members(one)] or ([owner] if owner in library else [])
            for one in at:
                uses.used(one, key, place)
        if parsed.class_name not in library:
            above, defined = _reached(world, library, parsed.class_name)
            for name in above:
                uses.heir(name, place, defined)
            uses.carried.update(above)
        for interface, method in _lambdas(pool):
            for name in _reached(world, library, interface)[0]:
                own = {key for key in library.duties(name) if key[0] == method}
                uses.heir(name, f"{place} (lambda)", own)
                for key in own:
                    uses.used(name, key, f"{place} (lambda)")
    return sorted(dotted(name) for name in world.keys() & library.classes.keys())


def _names_class(code: str, name: str) -> bool:
    """Whether the source names the class: in full, by an import or from its own package; a nested one through any of its outer classes."""
    full = dotted(name).replace("$", ".")
    if re.search(rf"(?<![\w.]){re.escape(full)}(?!\w)", code):
        return True
    package = dotted(name.rpartition("/")[0])
    simple = name.rpartition("/")[2].split("$")
    if len(simple) > 1 and re.search(rf"\bimport\s+(?:static\s+)?{re.escape(package)}\.{re.escape('.'.join(simple[:-1]))}\.\*\s*;", code):
        return re.search(rf"(?<![\w.]){re.escape(simple[-1])}(?!\w)", code) is not None
    here = re.search(r"\bpackage\s+([\w.]+)\s*;", code)
    visible = (here is not None and here.group(1) == package) or any(
        re.search(rf"\bimport\s+(?:static\s+)?{re.escape(package)}\.{tail}", code) for tail in (r"\*\s*;", rf"{re.escape(simple[0])}\b"))
    return visible and re.search(rf"(?<![\w.]){re.escape('.'.join(simple))}(?!\w)", code) is not None


def _scripts(folder: Path, library: Library, unread: list[str]) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """({script: (its code without comments and texts, its whole text)}, the library classes among them) of the loose scripts the game
    compiles by itself. A source under src/ is for the build alone; its jar is read."""
    from .system_reachability import loadable_source

    scripts: dict[str, tuple[str, str]] = {}
    copies: list[str] = []
    for source in sorted(folder.rglob("*.java")):
        place = source.relative_to(folder).as_posix()
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            unread.append(f"{place}: {exc}")
            continue
        if not loadable_source(folder, source):
            continue
        if place.removesuffix(".java") in library:
            copies.append(dotted(place.removesuffix(".java")))
        scripts[place] = (_COMMENT_OR_TEXT.sub(" ", text), text)
    return scripts, copies


def _extended(code: str, name: str) -> bool:
    simple = re.escape(name.rpartition("/")[2].rpartition("$")[2])
    return re.search(rf"\b(?:extends|implements)\b[^{{;]*(?<!\w){simple}(?!\w)", code) is not None \
        or re.search(rf"\bnew\s+(?:[\w.]+\.)?{simple}\s*\([^;{{]*\)\s*\{{", code) is not None


def _loose(folder: Path, uses: _Uses, unread: list[str]) -> list[str]:
    """Adds what the loose scripts use, by name; returns the library classes they are a copy of."""
    library = uses.library
    scripts, copies = _scripts(folder, library, unread)
    own = {dotted(name).replace(".", "/") for name in copies}
    # A script that names a class of the mod's own jars reaches what those extend and hand out: `new my.Base().go()`.
    through = any(name.rpartition("/")[2].rpartition("$")[2] in code and _names_class(code, name) for name in uses.own for code, _text in scripts.values())
    todo: list[str] = sorted(uses.carried) if through else []
    for place, (code, text) in scripts.items():
        for name in library.visible:
            if place.removesuffix(".java") in own and name.split("$", 1)[0] in own:
                continue  # copies of library classes use each other
            if f'"{dotted(name)}"' in text or (name.rpartition("/")[2].rpartition("$")[2] in code and _names_class(code, name)):
                uses.named(name, place)
                todo.append(name)
                if _extended(code, name):
                    uses.heir(name, place, None)
    seen: set[str] = set()
    while todo:  # a class named by one script, then what its used members hand out: lib.G.get().go()
        name = todo.pop(0)
        if name in seen or name not in library:
            continue
        seen.add(name)
        simple = re.escape(name.rpartition("/")[2].rpartition("$")[2])
        for key in library.members(name):
            pattern = rf"\bnew\s+(?:[\w.]+\.)?{simple}\s*\(" if key[0] == "<init>" else rf"\b{re.escape(key[0])}\s*\(" if key[1].startswith("(") else rf"\b{re.escape(key[0])}\b"
            places = [place for place, (code, _text) in scripts.items() if re.search(pattern, code)
                      and not (place.removesuffix(".java") in own and name.split("$", 1)[0] in own)]
            for place in places:
                uses.used(name, key, f"{place} (by name)")
            if places:
                todo += _TYPE.findall(key[1])
    return copies


def _data(folder: Path, uses: _Uses, unread: list[str]) -> None:
    from .scan.scan_class_references import game_class_references
    from .scan.scan_json import _load_lenient_json_file

    settings = folder / "data" / "config" / "settings.json"
    if settings.is_file() and _load_lenient_json_file(settings) is None:
        unread.append("data/config/settings.json")
    for file, field, class_name in game_class_references(folder):
        if class_name.replace(".", "/") in uses.library:
            uses.named(class_name.replace(".", "/"), f"{file} ({field})")


def uses_of(folder: Path, library_path: Path, new_path: Path | None = None) -> dict[str, Any]:
    """What one mod uses of the library, and with a new version what of that it breaks."""
    from .scan.scan_classfile import game_loaded_jars

    folder, library = Path(folder), _library(Path(library_path))
    uses = _Uses(library, changes_between(library, _library(Path(new_path))) if new_path else [])
    unread = [f"{entry}: not there" for entry in jar_entries(read_mod_info(folder) or {}) if entry.strip() and (":" in entry or not (folder / entry).is_file())]
    copies = _compiled(game_loaded_jars(folder), uses, unread)
    copies = sorted({*copies, *_loose(folder, uses, unread)})
    _data(folder, uses, unread)
    return {**uses.as_dict(), "own_copies": copies, "unread": sorted(set(unread))}


def mod_stamp(folder: Path) -> str:
    """Changes when a file the check reads does, so a resumed run does not keep what a mod used before."""
    import hashlib

    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() in (".jar", ".java", ".csv", ".json", ".ship", ".wpn", ".system", ".variant", ".skin", ".proj") and path.is_file():
            stat = path.stat()
            digest.update(f"{path.relative_to(folder).as_posix()}|{stat.st_size}|{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def _is_library(folder: Path, jar: Path) -> bool:
    """The library itself, in this or another version: the same mod id, or the same jar and nothing else when the jar stands alone."""
    home = next((parent for parent in jar.parents if (parent / "mod_info.json").is_file()), None)
    info = read_mod_info(folder) or {}
    if home is not None and (library_id := (read_mod_info(home) or {}).get("id")):
        return info.get("id") == library_id
    own = [each for each in jar_files(folder, info) if each.is_file()]
    return len(own) == 1 and sha256_file(own[0]) == sha256_file(jar)


def _unique_labels(found: list[tuple[str, Path]]) -> list[tuple[str, Path]]:
    """Two roots may hold a folder of one name: those are told apart by their path."""
    count = Counter(label for label, _ in found)
    return [(label if count[label] == 1 else folder.as_posix(), folder) for label, folder in found]


def _through_users(mods: list[tuple[str, Path]], users: list[dict[str, Any]]) -> dict[str, list[str]]:
    """{mod: the users it depends on}: a mod built on a class of theirs may reach the library through it, which nothing in its own files says."""
    infos = {label: read_mod_info(folder) or {} for label, folder in mods}
    by_id = {str(infos[user["mod"]].get("id")): user["mod"] for user in users if user["extends"]}
    found = {}
    for label, info in infos.items():
        needs = [str(entry.get("id")) for entry in info.get("dependencies") or [] if isinstance(entry, dict)]
        if any(need in by_id for need in needs):
            found[label] = [by_id[need] for need in needs if need in by_id]
    return found


def library_users(library: Path, roots: list[Path], against: Path | None = None, *, checkpoint: Path | None = None, progress=None,
                  jobs: int = 1) -> dict[str, Any]:
    from .scan.scan_registry import scanner_identity
    from .target_impact import discover_with_skips

    jar, new = library_jar(library), library_jar(against) if against else None
    provided = _library(jar)
    changes = list(dict.fromkeys(change.what for change in changes_between(provided, _library(new)))) if new else None
    found, passed_over = discover_with_skips(roots)
    found = _unique_labels(found)
    own = {label for label, folder in found if _is_library(folder, jar)}
    mods = [(label, folder) for label, folder in found if label not in own]
    if not mods:
        raise LibraryUsersError(f"no mod found in {', '.join(str(root) for root in roots)}")
    header = {"schema": SCHEMA_VERSION, "checks": scanner_identity(), "library": sha256_file(jar), "against": sha256_file(new) if new else None}
    stamps = {label: mod_stamp(folder) for label, folder in mods}
    records: dict[str, dict[str, Any]] = {}
    with Checkpoint(checkpoint, header) as saved:
        pending = []
        for label, folder in mods:
            kept = saved.get(str(folder))
            if kept is None or kept["stamp"] != stamps[label]:
                pending.append((label, (folder, jar, new)))
                continue
            records[label] = kept["record"]
            if progress:
                progress(len(records), len(mods), label, records[label], None)
        folders = dict(mods)
        for label, record, seconds in side_by_side(uses_of, pending, jobs):
            saved.add(str(folders[label]), {"stamp": stamps[label], "record": record})
            records[label] = record
            if progress:
                progress(len(records), len(mods), label, record, seconds)
    return _result(jar, new, changes, mods, records, stamps, sorted(own), [reason for _, reason in passed_over], len(provided.classes))


def _result(jar: Path, new: Path | None, changes: list[str] | None, mods: list[tuple[str, Path]], records: dict[str, dict[str, Any]],
            stamps: dict[str, str], own: list[str], passed_over: list[cov.Reason], classes: int) -> dict[str, Any]:
    users = [{"mod": label, "folder": str(folder.resolve()), "stamp": stamps[label], **records[label]} for label, folder in mods if any(records[label][table] for table in ("classes", "members", "extends", "missing"))]
    by_member: dict[str, list[str]] = {}
    broken: dict[str, list[str]] = {}
    for mod in users:
        for table, into in (("members", by_member), ("broken", broken)):
            for key in mod[table]:
                into.setdefault(key, []).append(mod["mod"])
    unread = {label: records[label]["unread"] for label, _ in mods if records[label]["unread"]}
    return {
        "schema_version": SCHEMA_VERSION, "mode": "LIBRARY_USERS", "library": str(jar), "library_sha256": sha256_file(jar),
        "library_classes": classes, "mods": len(mods), "users": users, "by_member": dict(sorted(by_member.items())),
        "own_copies": {label: records[label]["own_copies"] for label, _ in mods if records[label]["own_copies"]},
        "depend_on_a_user": _through_users(mods, users), "the_library_itself": own, "unread": unread,
        "against": str(new) if new else None, "changes": changes,
        "affected": [{"what": what, "mods": broken[what]} for what in sorted(broken)] if new else None,
        "coverage": cov.tally(len(mods) - len(unread), passed_over + [_NOT_ALL_READ] * len(unread)),
        "note": "Classes and members only: a mod that needs just a hull mod, a weapon or a rules.csv command of the library is not listed.",
    }


def _places(places: list[str]) -> str:
    return f"{places[0]}{f' and {len(places) - 1} more' if len(places) > 1 else ''}"


def render(result: dict[str, Any]) -> str:
    lines = [f"{len(result['users'])} of {result['mods']} mods use {Path(result['library']).name} ({result['library_classes']} classes)."]
    for mod in result["users"]:
        lines.append(f"\n{mod['mod']}: {len(mod['classes'])} class(es), {len(mod['members'])} member(s)" + (f", extends {', '.join(mod['extends'])}" if mod["extends"] else ""))
        lines += [f"  {member}  <- {_places(places)}" for member, places in mod["members"].items()]
        lines += [f"  {name}  <- {_places(places)}" for name, places in mod["classes"].items() if not any(member.startswith(f"{name}.") for member in mod["members"])]
        lines += [f"  NOT IN THIS VERSION: {member}  <- {_places(places)}" for member, places in mod["missing"].items()]
    for label, copies in result["own_copies"].items():
        lines.append(f"\n{label} has its own copy of {len(copies)} library class(es): which one the game loads depends on the mod order.")
    for label, needs in result["depend_on_a_user"].items():
        lines.append(f"\n{label} depends on {', '.join(needs)}: it may reach the library through its classes.")
    for label, what in result["unread"].items():
        lines.append(f"\nNOT READ in {label}: {'; '.join(what[:3])}{f' and {len(what) - 3} more' if len(what) > 3 else ''}")
    if result["changes"] is not None:
        lines.append(f"\nAgainst {result['against']}: {len(result['changes'])} change(s) that can break a user, {len(result['affected'])} with one.")
        lines += [f"  {row['what']}: test {', '.join(row['mods'])} again" for row in result["affected"]]
    lines.append(f"\n{result['note']}")
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("library-users", help="which archived mods use which classes and methods of a library mod, and with --against which of them a new version of it breaks (read-only)")
    command.add_argument("library", type=Path, help="the library's jar, its mod folder, or a repository holding working/")
    command.add_argument("roots", type=Path, nargs="*", help="Done/ archives, queue folders or single mods; default <repo>/Done")
    command.add_argument("--against", type=Path, metavar="NEW", help="another version of the library: name what it removed or closed, and who uses that (exit 1 when somebody does, 3 when a mod could not be read)")
    command.add_argument("--write", type=Path, metavar="DIR", help="write LIBRARY_USERS.json and .md into DIR; a checkpoint there lets an interrupted run resume")
    command.add_argument("--restart", action="store_true", help="with --write: ignore an earlier run's checkpoint")
    add_jobs_argument(command)
    command.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
    command.add_argument("--json", action="store_true")
    cov.add_argument(command)


def run_cli(args: argparse.Namespace) -> int:
    from .paths import data_root
    from .safeio import atomic_write_json, atomic_write_text

    checkpoint = args.write / CHECKPOINT_NAME if args.write else None
    if checkpoint and args.restart and checkpoint.is_file():
        checkpoint.unlink()

    def progress(done: int, total: int, label: str, record: dict[str, Any], seconds: float | None) -> None:
        report(done, total, label, f"{len(record['classes'])} class(es), {len(record['members'])} member(s)", seconds)

    try:
        result = library_users(args.library, args.roots or [data_root() / "Done"], args.against, checkpoint=checkpoint,
                               progress=None if args.quiet else progress, jobs=jobs_of(args))
    except (ValueError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.write:
        atomic_write_json(args.write / "LIBRARY_USERS.json", result, indent=2, ensure_ascii=False)
        atomic_write_text(args.write / "LIBRARY_USERS.md", render(result))
        if checkpoint and checkpoint.is_file():
            checkpoint.unlink()  # the full result is written
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    too_little = cov.finish(result["coverage"], cov.limit(args))
    if result["affected"]:
        return 1
    return too_little or (cov.EXIT_LOW_COVERAGE if result["affected"] is not None and result["unread"] else 0)
