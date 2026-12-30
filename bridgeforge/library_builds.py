"""`bridgeforge library-builds LIBRARY [CORE...]`: on which game builds a library mod still works, and who is hit where it does not.

A library such as RevenantLib is compiled once and calls the game for its users, so a game build that drops a method breaks mods that never name it (ROADMAP-3 110.8).
For each build every reference of the library's jar to the game is looked up, as Java does when the code runs, and the abstract methods the build asks of its classes.
A library class that is hit takes with it each class of the library that uses it, and each consumer that uses one of those:

- the calls BridgeForge's fixers write into mods (`revenantlib_contract.CONTRACT`), when the library has those classes;
- the projects the suite's record names as its consumers (`suite-graph`, 111.1): what they use of it is not recorded, so any break is theirs;
- the mods in `--users LIBRARY_USERS.json`, from `library-users LIBRARY --write DIR` for this very jar.

Outcomes, each apart: OK (nothing it uses is hit), BROKEN, and NOT CHECKED for a build whose folder is not on this machine or cannot be read: that is never counted as fine. A class is the
smallest part looked at: a mod that calls one method of a class that is broken in another one is named too. Without CORE it takes every build of `bridgeforge-state/targets`. That a
call is there says nothing about what it does. Read-only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .file_hash import sha256_file
from .library_changes import dotted
from .library_users import LibraryUsersError, library_jar
from .linkage import core_index, jar_classes, missing_interface_methods, reference_text, unresolved_references

SCHEMA_VERSION = 1
OK, BROKEN, NOT_CHECKED = "OK", "BROKEN", "NOT CHECKED"
BROKEN_CODE, NOT_CHECKED_CODE = 1, 3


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


def _uses(jar: Path) -> dict[str, set[str]]:
    classes = jar_classes(jar, uses=True)
    named = {name: {info.super_name or "", *info.interfaces, *info.pool_classes, *(owner for _kind, owner, _name, _descriptor in info.refs)} for name, info in classes.items()}
    return {name: (used & classes.keys()) - {name} for name, used in named.items()}


def hits(jar: Path, core: Path) -> dict[str, list[str]]:
    """{library class: what of it this build cannot serve}."""
    found: dict[str, list[str]] = {}
    for entry, problems in unresolved_references([jar], core).items():
        found.setdefault(_class_of(entry), []).extend(reference_text(problem, descriptor=False) for problem in problems)
    for entry, missing in missing_interface_methods([jar], core).items():
        found.setdefault(_class_of(entry), []).extend(f"must implement {method}" for method in missing)
    return found


def _class_of(entry: str) -> str:
    return entry.partition("!")[2].removesuffix(".class")


def consumers_of(jar: Path, users: dict[str, Any] | None) -> dict[str, set[str] | None]:
    """{consumer: the library classes it uses, by internal name; None: not recorded, so all of them}."""
    from .revenantlib_contract import CONTRACT
    from .suite_graph import BRIDGEFORGE, EDGES, REVENANTLIB

    classes = jar_classes(jar)
    found: dict[str, set[str] | None] = {}
    if any(owner in classes for owner, *_rest in CONTRACT):
        for owner, name, _descriptor, _replaces in CONTRACT:
            found[f"BridgeForge's fixers: {dotted(owner)}.{name}"] = {owner}
        found.update({edge.consumer: None for edge in EDGES if edge.producer == REVENANTLIB and edge.consumer != BRIDGEFORGE})
    if users is not None:
        if users.get("mode") != "LIBRARY_USERS" or users.get("library_sha256") != sha256_file(jar):
            raise LibraryUsersError("--users is not a LIBRARY_USERS.json of this very jar; run `library-users` for it again.")
        by_name = {dotted(name): name for name in classes}
        for mod in users["users"]:
            found[mod["mod"]] = {by_name[name] for name in (*mod["classes"], *mod["extends"]) if name in by_name}
    return found


def check_build(jar: Path, core: Path, uses: dict[str, set[str]], consumers: dict[str, set[str] | None], recorded: str | None = None) -> dict[str, Any]:
    """`recorded`: the build this folder was recorded as; another one installed over it says nothing about that build."""
    from .targets import TargetError, core_build

    build, why = None, None
    try:
        build = core_build(core)
        why = "no class of the game could be read" if not core_index(str(Path(core).resolve())) else f"its folder now holds {build}" if recorded not in (None, build) else None
    except (TargetError, OSError, ValueError) as exc:
        why = str(exc)
    if why:
        return {"core": str(core), "build": recorded or build, "status": NOT_CHECKED, "why": why, "classes": {}, "through": {}, "consumers": dict.fromkeys(consumers, NOT_CHECKED)}
    direct = hits(jar, core)
    broken = closure(uses, set(direct))
    states = {name: BROKEN if (broken if used is None else used & broken.keys()) else OK for name, used in consumers.items()}
    return {"core": str(core), "build": build, "status": BROKEN if broken else OK, "why": None, "classes": {dotted(name): why for name, why in sorted(direct.items())},
            "through": {dotted(name): dotted(root) for name, root in sorted(broken.items()) if root}, "consumers": states}


def recorded_builds(state: Path) -> list[tuple[str | None, Path]]:
    from .targets import load_build

    entries = [load_build(state, folder.parent.name) for folder in sorted((state / "targets").glob("*/build.json"))]
    return [(entry["build"], Path(entry["core"])) for entry in entries if entry]


def library_builds(library: Path, cores: list[tuple[str | None, Path]], users: dict[str, Any] | None = None) -> dict[str, Any]:
    jar = library_jar(library)
    uses = _uses(jar)
    if not uses:
        raise LibraryUsersError(f"{jar}: no class can be read.")
    consumers = consumers_of(jar, users)
    return {"schema_version": SCHEMA_VERSION, "mode": "LIBRARY_BUILDS", "library": str(jar), "library_sha256": sha256_file(jar), "library_classes": len(uses),
            "builds": [check_build(jar, core, uses, consumers, recorded) for recorded, core in cores], "mods_looked_at": users is not None}


def render(result: dict[str, Any]) -> str:
    lines = [f"{Path(result['library']).name}: {result['library_classes']} classes, {len(result['builds'])} build(s)."]
    for build in result["builds"]:
        lines.append(f"\n{build['build'] or build['core']}: {build['status']}" + (f" ({build['why']})" if build["why"] else ""))
        lines += [f"  {name}: {'; '.join(why[:3])}{f' and {len(why) - 3} more' if len(why) > 3 else ''}" for name, why in build["classes"].items()]
        if build["through"]:
            lines.append(f"  and {len(build['through'])} class(es) of the library that use these")
        for status in (BROKEN, OK, NOT_CHECKED):
            if names := [name for name, state in build["consumers"].items() if state == status]:
                lines.append(f"  {status}: {', '.join(names)}")
    if not result["mods_looked_at"]:
        lines.append("\nNo mod was looked at: give --users LIBRARY_USERS.json (from `library-users LIBRARY --write DIR`).")
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("library-builds", help="on which game builds a library mod (RevenantLib) still finds what it calls, and which fixers, projects and mods are hit where it does not (read-only)")
    command.add_argument("library", type=Path, help="the library's jar, its mod folder, or a repository holding working/")
    command.add_argument("cores", type=Path, nargs="*", metavar="CORE", help="starsector-core folders; default: every build recorded in bridgeforge-state/targets")
    command.add_argument("--users", type=Path, metavar="FILE", help="LIBRARY_USERS.json of this jar: name the mods that are hit too")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import data_root
    from .targets import state_dir

    try:
        named: list[tuple[str | None, Path]] = [(None, core) for core in args.cores]
        cores = named or recorded_builds(state_dir(data_root()))
        if not cores:
            raise LibraryUsersError("no game build is recorded here: name a starsector-core folder.")
        users = json.loads(args.users.read_text(encoding="utf-8")) if args.users else None
        result = library_builds(args.library, cores, users)
    except (ValueError, OSError, KeyError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="")
    states = {build["status"] for build in result["builds"]}
    return BROKEN_CODE if BROKEN in states else NOT_CHECKED_CODE if NOT_CHECKED in states else 0
