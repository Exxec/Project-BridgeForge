"""Whether the mods one run enables link against each other (ROADMAP-3 item 95.11 follow-up, owner 2026-12-20: "yes to all").

Group 30 of the RC10 smoke runs (RC10RV-G30-0985a-20261219) died with `IllegalAccessError`: Roider Union 2.3.2 reads
`retroLib.RetrofitsKeeper.CONVERTORS`, a field RetroLib 1.1.1 declares `private static final` and 1.1.2 `public static final`
(javap -p of both jars, 2026-12-20). The planner had picked each provider on its own. This reads every declared jar of the
set and judges each reference a class of one mod makes to a class another mod of the set defines:

- `missing`: no class of that hierarchy declares the field or method (a NoSuchFieldError or NoSuchMethodError when it runs);
- `private`: the member that resolves is private to another class (an IllegalAccessError when it runs).

Package-private and protected access are not judged. A reference whose owner no mod of the set defines (an optional
integration, a mod not enabled, the game or the JDK), whose owner two mods define, or whose hierarchy leaves the set and the
core is counted as not judged, never reported. A class resolves lazily, so a reported reference fails only when its code runs.
Read only: the jars are read with bounded reads (`linkage.jar_classes`) and nothing is written.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from bridgeforge.linkage import OBJECT_METHODS, ClassInfo, core_index, jar_classes, jar_read_error, reference_text

OWNER_IN_NO_MOD = "owner defined by no mod of the set"
OWNER_IN_TWO_MODS = "owner defined by two or more mods of the set"
LEAVES_SET = "hierarchy leaves the set and the core"


def declared_jars(folder: Path) -> list[Path]:
    """The jars a mod's mod_info.json declares that exist: what the game loads."""
    from bridgeforge.probe.probe_group import _mod_info

    info = _mod_info(Path(folder))
    return [Path(folder) / j for j in info.get("jars") or [] if isinstance(j, str) and (Path(folder) / j).is_file()]


class _Hierarchy:
    """The set's classes (each defined by exactly one mod) and the core's, for resolving a member the way the JVM does."""

    def __init__(self, classes: dict[str, list[tuple[str, ClassInfo]]], core: dict[str, ClassInfo]) -> None:
        self.classes, self.core = classes, dict(core)
        # Every hierarchy ends at Object, core or not (as `linkage.core_index` adds it).
        self.core.setdefault("java/lang/Object", ClassInfo("java/lang/Object", None, [], methods=set(OBJECT_METHODS)))

    def lookup(self, name: str) -> tuple[str | None, ClassInfo] | None:
        defs = self.classes.get(name) or []
        if len(defs) == 1:
            return defs[0]
        if not defs and name in self.core:
            return None, self.core[name]
        return None if not defs else ("", defs[0][1])  # "" marks a class two mods define: not judged

    def resolve(self, owner: str, kind: str, name: str, descriptor: str) -> tuple[str, tuple[str | None, ClassInfo] | None]:
        """("found", (mod or None for the core, declaring class)), ("missing", None) or ("unknown", None). Fields: the class,
        its interfaces, then its superclass (JVMS 5.4.3.2); methods: the superclass chain, then the interfaces (5.4.3.3). A
        constructor resolves on the owner alone."""
        if kind == "method" and name == "<init>":
            hit = self.lookup(owner)
            if hit is None or hit[0] == "":
                return "unknown", None
            return ("found", hit) if (name, descriptor) in hit[1].methods else ("missing", None)
        seen: set[str] = set()
        unknown = False

        def declares(info: ClassInfo) -> bool:
            return (name, descriptor) in (info.fields if kind == "field" else info.methods)

        def visit_field(current: str):
            nonlocal unknown
            if current in seen:
                return None
            seen.add(current)
            hit = self.lookup(current)
            if hit is None or hit[0] == "":
                unknown = True
                return None
            if declares(hit[1]):
                return hit
            for parent in (*hit[1].interfaces, hit[1].super_name):
                if parent and (found := visit_field(parent)):
                    return found
            return None

        if kind == "field":
            found = visit_field(owner)
        else:
            found, interfaces, current = None, [], owner
            while current and found is None:
                if current in seen:
                    break
                seen.add(current)
                hit = self.lookup(current)
                if hit is None or hit[0] == "":
                    unknown = True
                    break
                if declares(hit[1]):
                    found = hit
                interfaces += hit[1].interfaces
                current = hit[1].super_name
            while found is None and interfaces:
                current = interfaces.pop(0)
                if current in seen:
                    continue
                seen.add(current)
                hit = self.lookup(current)
                if hit is None or hit[0] == "":
                    unknown = True
                    continue
                if declares(hit[1]):
                    found = hit
                interfaces += hit[1].interfaces
        if found:
            return "found", found
        return ("unknown", None) if unknown else ("missing", None)


def check_links(mods: dict[str, Path], core: Path | None = None) -> dict:
    """{"problems": [...], "not_judged": {reason: count}, "judged": n, "unread": [...]} for `mods` ({mod id: folder}), each
    folder's declared jars read; `core` (a starsector-core) lets a hierarchy that reaches the game be judged."""
    classes: dict[str, list[tuple[str, ClassInfo]]] = {}
    unread = []
    for mod_id, folder in sorted(mods.items()):
        own: dict[str, ClassInfo] = {}
        for jar in declared_jars(folder):
            if (why := jar_read_error(jar)) is not None:
                unread.append({"mod": mod_id, "jar": str(jar), "why": why})
            for name, info in jar_classes(jar).items():
                own.setdefault(name, info)
        for name, info in own.items():
            classes.setdefault(name, []).append((mod_id, info))
    hierarchy = _Hierarchy(classes, core_index(str(Path(core).resolve())) if core else {})
    problems, not_judged, judged = [], Counter(), 0
    for class_name, defs in sorted(classes.items()):
        for mod_id, info in defs:
            for kind, owner, name, descriptor in sorted(info.refs):
                owners = {m for m, _ in classes.get(owner) or []}
                if mod_id in owners:
                    continue  # its own class, compiled with it
                if not owners:
                    if not owner.startswith(("java/", "javax/", "kotlin/")) and owner not in hierarchy.core and not owner.startswith("com/fs/"):
                        not_judged[OWNER_IN_NO_MOD] += 1
                    continue
                if len(owners) > 1:
                    not_judged[OWNER_IN_TWO_MODS] += 1
                    continue
                state, hit = hierarchy.resolve(owner, kind, name, descriptor)
                if state == "unknown":
                    not_judged[LEAVES_SET] += 1
                    continue
                judged += 1
                ref = {"kind": kind, "owner": owner, "name": name, "descriptor": descriptor}
                base = {"mod": mod_id, "class": class_name.replace("/", "."), "reference": reference_text(ref, descriptor=kind == "method"), "provider": next(iter(owners))}
                if state == "missing":
                    problems.append({**base, "problem": "missing"})
                elif hit[0] and hit[0] != mod_id and (kind, name, descriptor) in hit[1].private_members:
                    problems.append({**base, "problem": "private", "declared_in": hit[1].name.replace("/", "."), "declared_by": hit[0]})
    return {"mods": sorted(mods), "problems": problems, "not_judged": dict(sorted(not_judged.items())), "judged": judged, "unread": unread}


def render_lines(result: dict) -> list[str]:
    lines = [f"links: {len(result['mods'])} mod(s), {result['judged']} cross-mod reference(s) judged, {len(result['problems'])} problem(s)"]
    for p in result["problems"]:
        what = (f"private to {p['declared_in']} ({p['declared_by']}): IllegalAccessError when it runs" if p["problem"] == "private"
                else f"not declared by {p['provider']}: NoSuchFieldError/NoSuchMethodError when it runs")
        lines.append(f"  {p['mod']}: {p['class']} uses {p['reference']}, {what}")
    for reason, count in result["not_judged"].items():
        lines.append(f"  not judged: {count} reference(s), {reason}")
    lines += [f"  not read: {u['mod']} {u['jar']}: {u['why']}" for u in result["unread"]]
    return lines
