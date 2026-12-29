"""Relink a jar call in the bytecode when the game changed only its return type from void (ROADMAP-3 100.23).

`relink` recompiles a class from its shipped or decompiled source. FSF ExtendPack's `aEP_BurstDissipate` and
`aEP_SoftfluxDissipate` are Kotlin with a member named `const`, which Java cannot express, so the decompiled source does
not compile (`<identifier> expected`, 2026-12-19) and the classes stayed broken on RC10: they call
`TooltipMakerAPI.addImageWithText(F)V`, which RC10 declares as `(F)Lcom/fs/starfarer/api/ui/UIPanelAPI;` (javap of RC10's
starfarer.api.jar). Owner 2026-12-19: "Yes" to fixing such a call without source.

For a class the source route cannot fix (no source, or the source route left its jar NOT_PATCHED), each unresolved
reference must pass `relink_plan`, checked against the target core itself, never against the finding's truncated
candidates:
- a method call (not a constructor) whose old return is void;
- the core declares exactly one method of that name taking the same parameters in the owner's hierarchy, returning a
  value, and it resolves from the owner;
- every invoke of it in the class matches that method's kind (static or not; interface or class owner).
Anything else refuses the class: another parameter list, a non-void old return (a supertype change would need the
class hierarchy to prove), two candidates. The helper (`bytecode.relink_return_type`) calls the new descriptor and pops
the value; the frame argument is in its javadoc. A rewritten class that still names the old method (a method handle, which
no invoke instruction carries) is refused too. Classification REVIEW: it runs under the queue's `jar-linkage-unresolved`
approval, as the source route does. The jar is written by `jar_patch.install_jar_classes`, the path `patch-jar-class` uses.
"""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from bridgeforge.linkage import ClassInfo, _resolve, _same_name, core_index, parse_class
from bridgeforge.zipsafe import MAX_CLASS_BYTES, read_limited

INVOKEVIRTUAL, INVOKESPECIAL, INVOKESTATIC, INVOKEINTERFACE = 182, 183, 184, 185
ACC_INTERFACE = 0x0200


def _declaring(core: dict[str, ClassInfo], owner: str, member: tuple[str, str]) -> ClassInfo | None:
    seen, stack = set(), [owner]
    while stack:
        current = stack.pop()
        info = core.get(current)
        if current in seen or info is None:
            continue
        seen.add(current)
        if member in info.methods:
            return info
        stack += [c for c in (info.super_name, *info.interfaces) if c]
    return None


def relink_plan(problems: list[dict], core: dict[str, ClassInfo]) -> tuple[list[tuple[str, str, str, str]], str | None]:
    """([(owner, name, old descriptor, new descriptor)], None) when every reference of one class is a void -> value
    return change the core proves, else ([], the first reason it is refused)."""
    relinks = []
    for p in problems:
        where = f"{p['owner'].replace('/', '.')}.{p['name']}{p['descriptor']}"
        if p["kind"] != "method" or p["name"].startswith("<"):
            return [], f"{where}: not a method call"
        old = p["descriptor"]
        if not old.endswith(")V"):
            return [], f"{where}: the old return is not void"
        params = old[:old.index(")") + 1]
        same = sorted({d for d in _same_name(core, p["owner"], "method", p["name"]) if d.startswith(params)})
        if len(same) != 1:
            return [], f"{where}: the core has {len(same)} methods of that name with the same parameters"
        if _resolve(core, p["owner"], "method", p["name"], same[0]) is not True:
            return [], f"{where}: {same[0]} does not resolve from the owner"
        relinks.append((p["owner"], p["name"], old, same[0]))
    return relinks, None


def _kind_ok(core: dict[str, ClassInfo], owner: str, name: str, new: str, opcodes: set[int]) -> bool:
    declaring = _declaring(core, owner, (name, new))
    if declaring is None or not opcodes:
        return False
    static = (name, new) in declaring.static_methods
    interface = bool(core[owner].access & ACC_INTERFACE)
    return all((op == INVOKESTATIC) == static and not (op == INVOKEINTERFACE and not interface)
               and not (op == INVOKEVIRTUAL and interface) for op in opcodes)


def _rewrite_class(data: bytes, relinks: list[tuple[str, str, str, str]], core: dict[str, ClassInfo], work: Path) -> tuple[bytes | None, str | None]:
    """(new class bytes, None), or (None, why) when a call's kind does not fit or the old reference survives."""
    from bridgeforge.bytecode.bytecode import inspect_bytecode, relink_return_type

    current = work / "0.class"
    current.write_bytes(data)
    for step, (owner, name, old, new) in enumerate(relinks, 1):
        references = inspect_bytecode([current])["classes"][0]["references"]
        opcodes = [r.get("opcode") for r in references if r.get("kind") == "method" and r.get("owner") == owner
                   and r.get("name") == name and r.get("descriptor") == old]
        if not _kind_ok(core, owner, name, new, set(opcodes)):
            return None, f"{owner.replace('/', '.')}.{name}{old}: no invoke instruction of the new method's kind (static, interface)"
        following = work / f"{step}.class"
        relink_return_type(current, following, owner, name, old, new, len(opcodes))
        current = following
    result = current.read_bytes()
    parsed = parse_class(result)
    left = [f"{o}.{n}{d}" for o, n, d, _ in relinks if parsed is None or ("method", o, n, d) in parsed.refs]
    if left:
        return None, f"the old reference survives the rewrite (a method handle?): {', '.join(left)}"
    return result, None


def relink_jar_classes(workspace: Path, jar_rel: str, problems: dict[str, list[dict]], vanilla_core: Path, *, apply: bool,
                       providers: list[Path] | None = None) -> dict:
    """The bytecode route for one jar: `problems` is {class entry: its unresolved references}. One row, as the source
    route's: state WOULD_RELINK, RELINKED, PARTIAL (some classes refused) or NOT_PATCHED (none could be). A helper that
    cannot build or run raises BytecodeUnavailable, which revive reports as a fixer that could not run (104.6), never as a
    class with nothing to do."""
    from bridgeforge.bytecode.jar_patch import install_jar_classes
    from bridgeforge.linkage import unresolved_references

    ws = Path(workspace).expanduser().resolve()
    jar_path = ws / "working" / jar_rel
    core = core_index(str(Path(vanilla_core).expanduser().resolve()))
    row: dict = {"jar": jar_rel, "route": "bytecode", "classification": "REVIEW", "classes": len(problems), "relinks": [], "refused": []}
    new_classes: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="bf-relink-") as directory, zipfile.ZipFile(jar_path) as archive:
        for index, (entry, refs) in enumerate(sorted(problems.items())):
            relinks, why = relink_plan(refs, core)
            data = None
            if why is None:
                work = Path(directory) / str(index)
                work.mkdir()
                try:
                    data, why = _rewrite_class(read_limited(archive, archive.getinfo(entry), MAX_CLASS_BYTES), relinks, core, work)
                except (KeyError, ValueError) as exc:  # the helper refused this class's shape
                    why = f"bytecode helper: {exc}"
            if data is None:
                row["refused"].append({"class": entry, "why": why})
                continue
            new_classes[entry] = data
            row["relinks"] += [f"{entry}: {o.replace('/', '.')}.{n}{d} -> {new}" for o, n, d, new in relinks]
    if not new_classes:
        row["state"] = "NOT_PATCHED"
        return row
    if not apply:
        row["state"] = "WOULD_RELINK" if not row["refused"] else "PARTIAL"
        return row
    _backup, kept = install_jar_classes(ws, jar_path, new_classes, by="relink")
    row["backup"] = str(kept)
    left = {e for e in unresolved_references([jar_path], vanilla_core, providers) if e.partition("!")[2] in new_classes}
    row["state"] = "RELINKED" if not left and not row["refused"] else "PARTIAL"
    if left:
        row["still_unresolved"] = sorted(left)
    return row
