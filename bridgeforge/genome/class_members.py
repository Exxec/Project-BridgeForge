"""The code members of a gene: the classes and loose scripts the game runs, and the check that none is left out (split from
gene.py, ROADMAP-3 106.3).

`uncarried_classes` is the safety net under the closure. The scanner does not notice a class missing from a carrier's jar or
scripts, so a class the closure loses would show only in the game, as a NoClassDefFoundError. Every class of the donor that a member's
code names (the constant pool of a jar class; the imports, names and class-name strings of a script) must be a member too, or it
is listed as missing.
"""
from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

from bridgeforge.class_uses import used_by_class, used_by_source
from bridgeforge.scan.scan_javatext import _blank_java_comments
from bridgeforge.zipsafe import MAX_CLASS_BYTES, read_limited

_PACKAGE_DECL = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_LITERAL = re.compile(r'"([^"\n]+)"')


def _loaded_classes(root: Path) -> dict[str, str]:
    """{entry `a/B.class`: the loaded jar's path in the mod} for the jars the game loads (a jar class beats a loose script)."""
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars
    from bridgeforge.vendor_plan import jar_path, loaded_jars

    found: dict[str, str] = {}
    names = {jar: jar_path(Path(root), jar) for jar in loaded_jars(Path(root))}
    for jar, member, _data in iter_class_files_in_jars(names):  # the canonical walk (WP6)
        found.setdefault(member, names[jar])
    return found


def _jar_member(root: Path, member: str) -> dict:
    """The member for `<jar, by its path in the mod>!<entry>`. By the path, not the jar's name: `backup/mod.jar` was taken for
    `jars/mod.jar` (ROADMAP-3 106.3)."""
    from bridgeforge.genome.gene import GeneError

    jar, _, entry = member.partition("!")
    try:
        with zipfile.ZipFile(Path(root) / jar) as archive:
            data = read_limited(archive, entry, MAX_CLASS_BYTES)
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as exc:
        raise GeneError(f"{member}: the class the closure names cannot be read: {exc}") from exc
    return {"what": "jar-class", "path": member, "sha256": hashlib.sha256(data).hexdigest()}


def _nested_classes(root: Path, members: list[dict]) -> list[dict]:
    """The nested and anonymous classes (`Outer$Inner.class`, `Outer$1.class`) of the gene's jar classes, from the same jar,
    that it does not hold yet. They are part of their outer class: javac writes them beside it and the JVM loads them when it
    first uses them, but vendor-plan follows source imports, which never name them. P4 (2026-11-22): `bt_murtach_start$1`,
    the Script the custom start's execute() adds, was missing, and so were 7 listener and enum classes in P3's set closure
    (a hull mod's listener, a controller's side enum, ...), so its carrier lacked them."""
    from bridgeforge.genome.gene import GeneError
    from bridgeforge.scan.scan_classfile import iter_class_files_in_jars

    have = {m["path"] for m in members if m["what"] == "jar-class"}
    outers: dict[str, list[str]] = {}
    for path in sorted(have):
        jar, _, entry = path.partition("!")
        outers.setdefault(jar, []).append(entry[: -len(".class")])
    found = []
    for jar, stems in outers.items():
        unreadable: list[str] = []
        skipped: list[str] = []
        for _path, name, data in iter_class_files_in_jars([Path(root) / jar], unreadable, skipped_entries=skipped):
            # the longest outer first, so a class nested twice names its nearest member; `Outer$` alone is not nested
            outer = max((stem for stem in stems if name.startswith(stem + "$") and len(name) > len(stem) + len("$.class")),
                        key=len, default=None)
            if outer is not None and f"{jar}!{name}" not in have:
                found.append({"what": "jar-class", "path": f"{jar}!{name}", "sha256": hashlib.sha256(data).hexdigest(),
                              "reason": f"a nested class of {outer.replace('/', '.')}"})
        unread = unreadable + [entry for entry in skipped if any(stem + "$" in entry for stem in stems)]
        if unread:  # a gene silently missing a nested class would boot into NoClassDefFoundError
            raise GeneError(f"{jar}: the nested classes of its members could not all be read: {'; '.join(unread[:3])}")
    return sorted(found, key=lambda m: m["path"])


def _loaded_member(root: Path, entry: dict, loaded: dict[str, str]) -> dict | None:
    """What the game loads for a `.java` vendor-plan names (94.G2, P2 2026-11-19): the class from a loaded jar when one has
    it; else the file, only when it sits at its package path (the loose-script loader resolves `a.b.C` to `a/b/C.java`);
    else nothing. vendor-plan prefers the source on purpose (RevenantLib rebuilds from it); a gene names what runs."""
    from bridgeforge.genome.gene import _file_member

    path = entry["path"]
    text = (root / path).read_text(encoding="utf-8-sig", errors="replace")
    package = _PACKAGE_DECL.search(text)
    stem = Path(path).stem
    expected = (package.group(1).replace(".", "/") + "/" if package else "") + stem
    if f"{expected}.class" in loaded:
        member = _jar_member(root, f"{loaded[f'{expected}.class']}!{expected}.class")
        return {**member, "reason": f"{entry['reason']}; the game loads the jar class (source {path} is not a member)"}
    if path == f"{expected}.java":
        return _file_member(root, path)
    return None


def _code_members(root: Path, plan: dict) -> list[dict]:
    """The code a plan names, as the members the game loads (a jar class beats its source)."""
    loaded = _loaded_classes(root)
    found = []
    for entry in plan["include"]:
        if entry["what"] == "file" and entry["path"].endswith(".java"):
            member = _loaded_member(root, entry, loaded)
            if member is not None:
                found.append(member)
        elif entry["what"] == "jar-class":
            found.append(_jar_member(root, entry["path"]))
    # Review of P4: a nested class's literals and campaign rows count as the gene's code too (an anonymous Script may name
    # an id its outer class does not), so the closure follows them.
    return found + _nested_classes(root, found)


def _class_of(root: Path, member: dict) -> str | None:
    """The dotted class a code member holds, or None for any other member."""
    if member["what"] == "jar-class":
        return member["path"].partition("!")[2].removesuffix(".class").replace("/", ".")
    if member["what"] == "file" and member["path"].endswith(".java"):
        return member["path"].removesuffix(".java").replace("/", ".")
    return None


def uncarried_classes(root: Path, members: list[dict]) -> list[str]:
    """`class X (...)` for each class of the donor the gene's code names that is no member: the carrier would lack it."""
    from bridgeforge.class_uses import ClassNames
    from bridgeforge.vendor_plan import _Index

    held = {name: member for member in members if (name := _class_of(root, member))}
    if not held:
        return []
    index = _Index(Path(root), loaded=True)
    loadable = {name for name, path in index.sources.items() if path == Path(root) / f"{name.replace('.', '/')}.java"}
    donor = ClassNames({*index.jar_classes, *loadable})
    users: dict[str, list[str]] = {}
    for name, member in sorted(held.items()):
        if member["what"] == "jar-class" and name in index.jar_classes:
            info = index.jar_classes[name][1]
            used = [*used_by_class(name, info, donor), *(info.string_constants or ())]
        elif member["what"] == "file":
            text = (Path(root) / member["path"]).read_text(encoding="utf-8-sig", errors="replace")
            used = [*used_by_source(name, text, donor), *_LITERAL.findall(_blank_java_comments(text))]
        else:
            continue
        for other in used:
            if other in donor.names and other not in held:
                users.setdefault(other, []).append(name)
    return [f"class {other} (used by {', '.join(names[:3])}; the gene does not hold it)" for other, names in sorted(users.items())]


__all__ = ["uncarried_classes"]
