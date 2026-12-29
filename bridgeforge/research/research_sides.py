"""The two versions `research diff` compares: which mod a path means, and what differs besides method bodies (STATIC).

A class can change without one changed method body: a removed interface or field, a method made package-private, a `static final` value. So can
a loose script. Those were not looked at, and the result read "no changes" (106.3 B5)."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from bridgeforge.bytecode.class_code import ClassCodeError, member_differences
from bridgeforge.bytecode.java_toolchain import find_jdk
from ..dropped_sweep import mod_id, mod_roots
from ..zipsafe import ENTRY_ERRORS, MAX_CLASS_BYTES, read_limited
from bridgeforge.scan.scan_classfile import _loaded_mod_jars, iter_class_files_in_jars

CLASS_MAGIC = b"\xca\xfe\xba\xbe"
MAX_REFUSED_CLASSES = 8  # so many classes javap will not print one by one: it is javap, not the classes
_ACCESS = frozenset({"public", "protected", "private", "static", "final", "abstract", "synchronized", "native", "transient", "volatile", "strictfp"})
_BOTH = re.compile(r"\Athe jar has `(.*)`, the source makes `(.*)`\Z", re.DOTALL)
Members = dict[str, dict[str, str]]


class DiffError(ValueError):
    """A side that cannot be read, or the bytecode helper being unavailable (it is the one that decides)."""


@dataclass(frozen=True)
class Side:
    jars: list[Path]
    root: Path | None = None  # the mod folder; None for a single jar
    note: str = ""


@dataclass
class OtherChanges:
    """What differs besides method bodies, and what could not be compared."""
    members: Members = field(default_factory=dict)  # {class: {member or "class": how it differs}}
    scripts: dict[str, list[str]] = field(default_factory=lambda: {"changed": [], "added": [], "removed": []})
    scripts_compared: int = 0
    unread: list[str] = field(default_factory=list)


def _roots(path: Path) -> list[Path]:
    return [path] if (path / "mod_info.json").is_file() else mod_roots(path)


def own_id(path: Path) -> str:
    """The id of the one mod a path means; "" for a jar, or a folder of several mods."""
    path = Path(path).expanduser().resolve()
    roots = _roots(path) if path.is_dir() else []
    return mod_id(roots[0] / "mod_info.json") if len(roots) == 1 else ""


def _pick(path: Path, wanted: str) -> tuple[Path, str]:
    """(the mod folder, a note). Of several mods only the one with the other side's id is comparable: the first of a pack is another mod (106.3 B3)."""
    roots = _roots(path)
    if len(roots) < 2:
        return (roots[0] if roots else path), ""
    same = [root for root in roots if wanted and mod_id(root / "mod_info.json") == wanted]
    names = ", ".join(root.relative_to(path).as_posix() for root in roots[:8])
    if not same:
        raise DiffError(f"{path} holds {len(roots)} mods ({names}) and none has the other side's id ({wanted or 'unknown'}): name the mod's own folder")
    more = f"; {len(same)} folders have it, the first is compared" if len(same) > 1 else ""
    return same[0], f"{path.name} holds {len(roots)} mods; compared {same[0].relative_to(path).as_posix()}, which has the id {wanted}{more}"


def read_side(path: Path, wanted: str = "") -> Side:
    """A jar, a mod folder (its loaded jars) or a folder holding mod folders (the one with the id `wanted`); DiffError when it has no jar and no loose script."""
    path = Path(path).expanduser().resolve()
    if path.is_file():
        if path.suffix.lower() != ".jar":
            raise DiffError(f"{path} is not a .jar file or a folder")
        return Side([path])
    if not path.is_dir():
        raise DiffError(f"{path} does not exist")
    root, note = _pick(path, wanted)
    jars = _loaded_mod_jars(root) if (root / "mod_info.json").is_file() else sorted(path.rglob("*.jar"))
    if not jars and not _scripts(root):
        raise DiffError(f"{path} holds no jar")
    return Side(jars, root, note)


def _scripts(root: Path) -> dict[str, Path]:
    return {file.relative_to(root).as_posix(): file for file in sorted((root / "data").rglob("*.java")) if file.is_file()}


def _script_changes(old: Side, new: Side, wanted: Callable[[str], bool], out: OtherChanges) -> None:
    if old.root is None or new.root is None:
        out.unread += [] if old.root is None and new.root is None else ["loose scripts: one side is a single jar"]
        return
    before, now = ({rel: file for rel, file in _scripts(root).items() if wanted(rel.removesuffix(".java"))} for root in (old.root, new.root))
    out.scripts["added"], out.scripts["removed"] = sorted(set(now) - set(before)), sorted(set(before) - set(now))
    for rel in sorted(set(before) & set(now)):
        try:
            texts = [file.read_bytes().replace(b"\r\n", b"\n") for file in (before[rel], now[rel])]
        except OSError as exc:
            out.unread.append(f"{rel}: {exc}")
            continue
        out.scripts_compared += 1
        if texts[0] != texts[1]:
            out.scripts["changed"].append(rel)


def _class_bytes(table: dict[str, dict], names: list[str], out: OtherChanges) -> dict[str, bytes]:
    by_jar: dict[Path, list[str]] = {}
    for name in names:
        by_jar.setdefault(table[name]["jar"], []).append(name)
    found: dict[str, bytes] = {}
    for jar, wanted in by_jar.items():
        try:
            with zipfile.ZipFile(jar) as archive:
                for name in wanted:
                    try:
                        found[name] = read_limited(archive, f"{name}.class", MAX_CLASS_BYTES)
                    except ENTRY_ERRORS as exc:
                        out.unread.append(f"{jar.name}!{name}.class: {type(exc).__name__}: {exc}"[:200])
        except ENTRY_ERRORS as exc:
            out.unread.append(f"{jar.name}: {type(exc).__name__}: {exc}"[:200])
    return found


def damaged_classes(jar: Path) -> list[str]:
    """Each class entry of the jar that cannot be unpacked or is no class file, with why; the jar itself when it does not open."""
    closed: list[str] = []
    skipped: list[str] = []
    foreign = [f"{name}: not a class file" for _jar, name, data in iter_class_files_in_jars([jar], closed, skipped_entries=skipped) if not data.startswith(CLASS_MAGIC)]
    return [text.removeprefix(f"{jar}!").removeprefix(f"{jar}: ")[:200] for text in closed + skipped] + foreign


def _compare_pairs(pairs: dict[str, tuple[bytes, bytes]], out: OtherChanges) -> Members:
    """`member_differences`, class by class when one of them cannot be compared, so that one does not hide the rest."""
    jdk = find_jdk()
    if jdk is None or not jdk.javap.is_file():
        out.unread.append(f"headers, fields and constants of {len(pairs)} class(es): no javap found")
        return {}
    try:
        return member_differences(jdk.javap, pairs)
    except (ClassCodeError, OSError):
        pass  # one class of the batch: below each is tried alone, and the one that fails is named
    found: Members = {}
    refused = 0
    for number, (name, pair) in enumerate(pairs.items()):
        try:
            found |= member_differences(jdk.javap, {name: pair})
        except (ClassCodeError, OSError) as exc:
            refused += 1
            out.unread.append(f"headers, fields and constants of {name}: {exc}"[:200])
            if refused == MAX_REFUSED_CLASSES and len(pairs) > number + 1:
                out.unread.append(f"headers, fields and constants of {len(pairs) - number - 1} more class(es)")
                break
    return found


def _wording(text: str) -> str:
    both = _BOTH.match(text)
    if both:
        return f"was `{both.group(1) or 'package-private'}`, is `{both.group(2) or 'package-private'}`"
    return {"is in the jar's class only": "removed", "is made by the source only": "added"}.get(text, text)


def _is_access(text: str) -> bool:
    both = _BOTH.match(text)
    return both is not None and {word for side in both.groups() for word in side.split()} <= _ACCESS


def other_changes(old: Side, new: Side, old_table: dict[str, dict], new_table: dict[str, dict], names: list[str], method_rows: list[dict],
                  wanted: Callable[[str], bool]) -> OtherChanges:
    """Class headers, fields, access and constants of the classes `names` (on both sides), and loose scripts. A method already listed for its body
    is repeated only for a changed access."""
    out = OtherChanges()
    before, now = _class_bytes(old_table, names, out), _class_bytes(new_table, names, out)
    pairs = {name: (before[name], now[name]) for name in names if name in before and name in now and before[name] != now[name]}
    listed = {(row["class"], f"{row['name']}:{row['descriptor']}") for row in method_rows}
    for name, members in (_compare_pairs(pairs, out) if pairs else {}).items():
        kept = {member: _wording(text) for member, text in members.items() if (name, member) not in listed or _is_access(text)}
        if kept:
            out.members[name] = kept
    _script_changes(old, new, wanted, out)
    return out
