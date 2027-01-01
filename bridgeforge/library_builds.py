"""`bridgeforge library-builds LIBRARY [CORE...]`: on which game builds a library mod still works, and who is hit where it does not.

A library such as RevenantLib is compiled once and calls the game for its users, so a game build that drops a method breaks mods that never name it (ROADMAP-3 110.8).
For each build it looks up what the library's jar asks of the game: members and classes, the abstract methods the build wants from the library's classes and lambdas, and
library classes the build has itself (the game then takes its own). A library class that is hit takes with it each library class that uses it, by code, lambda or exact name in a
text, and each consumer that uses one of those:

- the calls BridgeForge's fixers write into mods (`revenantlib_contract.CONTRACT`), when the library has any of those classes; a call the jar does not offer is BROKEN;
- another project the suite's record names as its consumer (`suite-graph`, 111.1; today there is none beside BridgeForge): what it uses is not recorded, so any break is its own;
- the mods in `--users LIBRARY_USERS.json`, from `library-users LIBRARY --write DIR` for this very jar. Their jars are looked at once more together with the library: a mod that
  extends a library class gets game methods, and duties, through it. A mod that depends on one of these is as well off as the worst of them.

Outcomes, each apart: OK, BROKEN, and NOT CHECKED for a build that is not on this machine, cannot be read whole or is no longer the one recorded, and for a mod that could not be
read. NOT CHECKED is never counted as fine: exit 1 with anything BROKEN, else 3 with anything NOT CHECKED, else 0; 2 when the library cannot be judged. Without CORE it takes every
build of `bridgeforge-state/targets`.

A class is the smallest part looked at, so a consumer that calls one method of a class that is broken in another one is named too. OK speaks of the game's own classes: not of what the
library takes from another mod or from LWJGL, not of a loose script's own calls to the game, and not of what a call that is there does. Read-only.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import ChainMap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .file_hash import sha256_file
from .library_changes import dotted
from .library_users import LibraryUsersError, _lambdas, _strip_array, _texts, library_jar
from .linkage import CORE_JARS, OBJECT_METHODS, ClassInfo, _class_names, core_index, jar_classes, jar_read_error, missing_interface_methods, reference_text, unresolved_references

SCHEMA_VERSION = 1
OK, BROKEN, NOT_CHECKED = "OK", "BROKEN", "NOT CHECKED"
BROKEN_CODE, NOT_CHECKED_CODE = 1, 3
GAME = "com/fs/"


@dataclass
class LibraryJar:
    """One library as it asks the game and itself for things."""

    jar: Path
    classes: dict[str, ClassInfo]
    uses: dict[str, set[str]]  # class -> the other library classes it needs
    asks: dict[str, set[str]]  # class -> the game's classes it names
    lambdas: dict[str, set[str]]  # class -> the interfaces it makes lambdas of
    plugin: str | None  # the class the game runs at start for everybody


@dataclass
class Consumer:
    uses: set[str] | None  # library classes by internal name; None: not recorded, so any of them
    broken: str | None = None  # whatever the build
    unread: str | None = None
    jars: list[Path] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)  # other consumers it works through


def _is_code(entry: str) -> bool:
    return not entry.startswith("META-INF/") and entry.rpartition("/")[2] != "module-info"


def read_library(path: Path) -> LibraryJar:
    """The library, or an error: with a class left out nothing could be called fine."""
    from .bytecode.jar_audit import parse_constant_pool
    from .mod_files import read_mod_info
    from .scan.scan_classfile import iter_class_files_in_jars

    jar = library_jar(path)
    classes = jar_classes(jar, uses=True)
    if problem := jar_read_error(jar):
        raise LibraryUsersError(f"{jar} cannot be read whole: {problem}")
    lost = sorted(name for name in _class_names(jar) if _is_code(name) and name not in classes)
    if lost or not classes:
        raise LibraryUsersError(f"{jar} cannot be read whole: {', '.join(lost[:5]) or 'no class in it'}")
    uses: dict[str, set[str]] = {}
    asks: dict[str, set[str]] = {}
    lambdas: dict[str, set[str]] = {}
    for _jar, member, data in iter_class_files_in_jars([jar], []):
        name = member.removesuffix(".class")
        if name not in classes:
            continue
        pool = parse_constant_pool(data)
        named = {_strip_array(one) for one in classes[name].pool_classes}  # supertypes and the owners of members are in the pool too
        lambdas[name] = {interface for interface, _method in _lambdas(pool)}
        uses[name] = ((named | lambdas[name] | _texts(pool)) & classes.keys()) - {name}
        asks[name] = {one for one in named | lambdas[name] if one.startswith(GAME)}
    folder = next((parent for parent in jar.parents if (parent / "mod_info.json").is_file()), None)
    plugin = str((read_mod_info(folder) or {}).get("modPlugin") or "").replace(".", "/") if folder else ""
    return LibraryJar(jar, classes, uses, asks, lambdas, plugin if plugin in classes else None)


def closure(uses: dict[str, set[str]], hit: set[str]) -> dict[str, str | None]:
    """{each class that is hit: None itself, or the hit class it comes to through the classes it uses}."""
    through: dict[str, str | None] = dict.fromkeys(sorted(hit))
    waiting = sorted(hit)
    while waiting:
        broken = waiting.pop(0)
        for user in sorted(uses):
            if broken in uses[user] and user not in through:
                through[user] = through[broken] or broken
                waiting.append(user)
    return through


def _duties(world: Mapping[str, ClassInfo], interface: str) -> set[tuple[str, str]]:
    """The abstract methods of an interface, its parents' too."""
    found: set[tuple[str, str]] = set()
    waiting, seen = [interface], set()
    while waiting:
        name = waiting.pop()
        if name in seen or name not in world:
            continue
        seen.add(name)
        found |= world[name].abstract_methods
        waiting += world[name].interfaces
    return found - set(OBJECT_METHODS)


def hits(library: LibraryJar, core_folder: Path) -> dict[str, list[str]]:
    """{library class: what of it this build cannot serve}."""
    core = core_index(str(core_folder.resolve()))
    world = ChainMap(core, library.classes)
    found: dict[str, list[str]] = {}

    def add(name: str, what: str) -> None:
        if what not in found.setdefault(name, []):
            found[name].append(what)

    for entry, problems in unresolved_references([library.jar], core_folder).items():
        for problem in problems:
            add(_class_of(entry), reference_text(problem, descriptor=False))
    for entry, missing in missing_interface_methods([library.jar], core_folder).items():
        for method in missing:
            add(_class_of(entry), f"must implement {dotted(method)}")
    for name in library.classes:
        if name in core:
            add(name, "the game has a class of this name and takes its own")
        for gone in sorted(library.asks[name] - core.keys()):  # also one that is only cast to or asked for, which the linkage finding leaves out
            if not any(what.startswith(dotted(gone)) for what in found.get(name, [])):
                add(name, dotted(gone))
        for interface in sorted(library.lambdas[name] & world.keys()):
            if len(duties := _duties(world, interface)) > 1:
                add(name, f"makes a lambda of {dotted(interface)}, which now has {len(duties)} methods to implement")
    return found


def _class_of(entry: str) -> str:
    return entry.rpartition("!")[2].removesuffix(".class")


def through_library(jars: list[Path], library: Path, core: Path) -> list[str]:
    """What the mod's own classes miss in this build only because a library class stands between them and the game."""
    def problems(own: list[Path], extra: list[Path]) -> set[tuple[str, str]]:
        found = {(entry, reference_text(problem, descriptor=False)) for entry, rows in unresolved_references(own, core, extra).items() for problem in rows}
        return found | {(entry, f"must implement {dotted(method)}") for entry, rows in missing_interface_methods(own, core, extra).items() for method in rows}

    if not jars:
        return []
    ours = {jar.name for jar in jars}
    return sorted(f"{_class_of(entry).replace('/', '.')}: {what}" for entry, what in problems([*jars, library], []) - problems(jars, [library]) if entry.rpartition("!")[0] in ours)


def _of_mods(library: LibraryJar, users: Any) -> dict[str, Consumer]:
    from .library_users import mod_stamp
    from .scan.scan_classfile import game_loaded_jars

    if not isinstance(users, dict) or users.get("mode") != "LIBRARY_USERS" or users.get("library_sha256") != sha256_file(library.jar):
        raise LibraryUsersError("--users is not a LIBRARY_USERS.json of this very jar; run `library-users` for it again.")
    by_name = {dotted(name): name for name in library.classes}
    found: dict[str, Consumer] = {}
    for mod in users["users"]:
        if "folder" not in mod:
            raise LibraryUsersError("--users was written by an older version, without the mods' folders; run `library-users` again.")
        owners = {key.partition("(")[0].partition(".new ")[0] if ".new " in key else key.partition("(")[0].rpartition(".")[0] for key in mod["members"]}
        folder = Path(mod["folder"])
        unread = "; ".join(mod["unread"]) or (f"{folder} is not there" if not folder.is_dir() else None if mod.get("stamp") == mod_stamp(folder)
                                                 else "its files are not the ones library-users read; run it again")
        found[mod["mod"]] = Consumer({by_name[name] for name in {*mod["classes"], *owners} if name in by_name},
                                     f"asks the library for what it does not have: {', '.join(mod['missing'])}" if mod["missing"] else None, unread, game_loaded_jars(folder) if folder.is_dir() else [])
    for label, what in users["unread"].items():
        found.setdefault(label, Consumer(set(), unread="; ".join(what)))
    for label, needs in users["depend_on_a_user"].items():
        found.setdefault(label, Consumer(set())).needs = list(needs)
    return found


def consumers_of(library: LibraryJar, users: Any = None) -> dict[str, Consumer]:
    from .revenantlib_contract import CONTRACT, check_revenantlib
    from .suite_graph import BRIDGEFORGE, EDGES, REVENANTLIB

    found: dict[str, Consumer] = {}
    if any(owner in library.classes for owner, *_rest in CONTRACT):
        for (owner, name, _descriptor, _replaces), row in zip(CONTRACT, check_revenantlib(library.jar)["contract"]):
            found[f"BridgeForge's fixers: {dotted(owner)}.{name}"] = Consumer({owner}, None if row["status"] == "PASS" else f"not in this library: {row['detail']}")
        found.update({edge.consumer: Consumer(None) for edge in EDGES if edge.producer == REVENANTLIB and edge.consumer != BRIDGEFORGE})
    return {**found, **(_of_mods(library, users) if users is not None else {})}


def _judge(library: LibraryJar, core: Path, consumers: dict[str, Consumer], broken: dict[str, str | None]) -> dict[str, dict[str, str | None]]:
    states: dict[str, dict[str, str | None]] = {}
    for name, one in consumers.items():
        reached = sorted(broken if one.uses is None else one.uses & broken.keys())
        why = one.broken or (f"uses {', '.join(map(dotted, reached[:3]))}" if reached else None) or "; ".join(through_library(one.jars, library.jar, core)[:3]) or None
        states[name] = {"state": BROKEN if why else NOT_CHECKED if one.unread else OK, "why": why or one.unread}
    for _round in consumers:  # a mod may depend on one that depends on a third
        for name, one in consumers.items():
            for state in (BROKEN, NOT_CHECKED):
                worst = next((need for need in one.needs if need in states and states[need]["state"] == state), None)
                if worst and (states[name]["state"] == OK or state == BROKEN != states[name]["state"]):
                    states[name] = {"state": state, "why": f"depends on {worst}"}
    return states


def _unfit(core: Path, recorded: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """(the build this folder reports, why nothing can be said about it)."""
    from .targets import TargetError, core_build, core_fingerprint

    try:
        build = core_build(core)
        index = core_index(str(core.resolve()))
        there = [core / name for name in CORE_JARS if (core / name).is_file()]
        lost = sorted({name for jar in there for name in _class_names(jar) if _is_code(name)} - index.keys())
        if not index or lost:
            return build, f"{len(lost)} class(es) of the game could not be read, {lost[0]} first" if lost else "no class of the game could be read"
        if recorded and build != recorded["build"]:
            return build, f"its folder now holds {build}"
        if recorded and recorded.get("core_fingerprint") and recorded["core_fingerprint"] != core_fingerprint(core):
            return build, "its folder holds other jars than when it was recorded"
    except (TargetError, OSError, ValueError) as exc:
        return None, str(exc)
    return build, None


def check_build(library: LibraryJar, core: Path, consumers: dict[str, Consumer], recorded: dict[str, Any] | None = None) -> dict[str, Any]:
    """`recorded`: what `bridgeforge-state/targets` says of this folder; another build installed over it says nothing about that one."""
    build, why = _unfit(core, recorded)
    row = {"core": str(core), "build": recorded["build"] if recorded else build, "why": why}
    if why:
        return {**row, "status": NOT_CHECKED, "classes": {}, "through": {}, "plugin_hit": False, "consumers": {name: {"state": NOT_CHECKED, "why": None} for name in consumers}}
    direct = hits(library, core)
    broken = closure(library.uses, set(direct))
    return {**row, "status": BROKEN if broken else OK, "classes": {dotted(name): what for name, what in sorted(direct.items())}, "plugin_hit": library.plugin in broken,
            "through": {dotted(name): dotted(root) for name, root in sorted(broken.items()) if root}, "consumers": _judge(library, core, consumers, broken)}


def recorded_builds(state: Path) -> list[dict[str, Any]]:
    """What is on record of each build; one that cannot be read is still a build nothing was said about."""
    found = []
    for file in sorted((state / "targets").glob("*/build.json")):
        try:
            entry = json.loads(file.read_text(encoding="utf-8"))
            usable = isinstance(entry, dict) and isinstance(entry.get("core"), str) and isinstance(entry.get("build"), str)
        except (OSError, ValueError):  # the row below says so
            entry, usable = None, False
        found.append(entry if usable else {"build": file.parent.name, "core": f"{file} names no build and core"})
    return found


def library_builds(path: Path, cores: Sequence[Path | dict[str, Any]], users: Any = None) -> dict[str, Any]:
    """`cores`: folders, or the records of `recorded_builds`."""
    library = read_library(path)
    consumers = consumers_of(library, users)
    builds = [check_build(library, Path(core["core"]), consumers, core) if isinstance(core, dict) else check_build(library, core, consumers) for core in cores]
    coverage = users.get("coverage") if isinstance(users, dict) else None
    return {"schema_version": SCHEMA_VERSION, "mode": "LIBRARY_BUILDS", "library": str(library.jar), "library_sha256": sha256_file(library.jar), "library_classes": len(library.classes),
            "builds": builds, "mods_looked_at": coverage, "own_copies": sorted(users["own_copies"]) if isinstance(users, dict) else []}


def exit_code(result: dict[str, Any]) -> int:
    states = {state for build in result["builds"] for state in (build["status"], *(one["state"] for one in build["consumers"].values()))}
    return BROKEN_CODE if BROKEN in states else NOT_CHECKED_CODE if NOT_CHECKED in states else 0


def render(result: dict[str, Any]) -> str:
    lines = [f"{Path(result['library']).name}: {result['library_classes']} classes, {len(result['builds'])} build(s)."]
    for build in result["builds"]:
        lines.append(f"\n{build['build'] or build['core']}: {build['status']}" + (f" ({build['why']})" if build["why"] else ""))
        lines += [f"  {name}: {'; '.join(why[:3])}{f' and {len(why) - 3} more' if len(why) > 3 else ''}" for name, why in build["classes"].items()]
        if build["through"]:
            lines.append(f"  and {len(build['through'])} class(es) of the library that use these" + (", its own mod plugin among them: the game runs that at start for everybody" if build["plugin_hit"] else ""))
        elif build["plugin_hit"]:
            lines.append("  its own mod plugin is among them: the game runs that at start for everybody")
        lines += [f"  {one['state']}: {name}" + (f" ({one['why']})" if one["why"] else "") for state in (BROKEN, NOT_CHECKED, OK) for name, one in build["consumers"].items() if one["state"] == state]
    if result["mods_looked_at"] is None:
        lines.append("\nNo mod was looked at: give --users LIBRARY_USERS.json (from `library-users LIBRARY --write DIR`).")
    elif result["mods_looked_at"]["skipped"]:
        lines.append(f"\n{result['mods_looked_at']['skipped']} mod(s) were passed over by `library-users`; its report says why.")
    if result["own_copies"]:
        lines.append(f"\nWith their own copy of a library class, so which one runs depends on the mod order: {', '.join(result['own_copies'])}")
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("library-builds", help="on which game builds a library mod (RevenantLib) still finds what it asks the game for, and which fixer calls and mods are hit where it does not; exit 1: something is broken, 3: something could not be checked (read-only)")
    command.add_argument("library", type=Path, help="the library's jar, its mod folder, or a repository holding working/")
    command.add_argument("cores", type=Path, nargs="*", metavar="CORE", help="starsector-core folders; default: every build recorded in bridgeforge-state/targets")
    command.add_argument("--users", type=Path, metavar="FILE", help="LIBRARY_USERS.json of this jar: judge the mods that use it too")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import data_root
    from .targets import state_dir

    try:
        cores = args.cores or recorded_builds(state_dir(data_root()))
        if not cores:
            raise LibraryUsersError("no game build is recorded here: name a starsector-core folder.")
        result = library_builds(args.library, cores, json.loads(args.users.read_text(encoding="utf-8")) if args.users else None)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        print(f"bridgeforge: {exc if isinstance(exc, (ValueError, OSError)) else f'--users is damaged: {exc!r}'}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    return exit_code(result)
