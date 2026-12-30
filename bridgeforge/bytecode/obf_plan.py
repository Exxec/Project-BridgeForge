"""The relink plan of `obf-relink`: which obfuscated game names a mod's jars use, and their names on the new core (100.2).

For each class of the mod's jars (`obf_rewrite.describe`): every obfuscated class it names (Class entries, descriptors,
signatures, supertypes) is mapped by `obf_match`; every member it references through an obfuscated class is followed to the
class that declares it on the old core and mapped inside that class's match; a method of the mod that overrides an obfuscated
game method takes that method's new name, and so does every reference to it. Each rewritten reference is then resolved on
the new core and must land on the image of the member it named on the old core.

Every proposal is REVIEW (a renamed internal can change meaning, and compiling is not proof). A class with no unique match,
a member with no unique match, a descriptor that maps two ways or a resolution that lands elsewhere is UNKNOWN; a string
constant spelling an old obfuscated name (a reflective lookup) is MANUAL. A jar is relinked only when none of its classes
has an UNKNOWN or MANUAL problem.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..atlas.atlas_classfile import ClassFormatError
from ..linkage import _class_names, _resolve, core_index
from ..scan.scan_classfile import iter_class_files_in_jars
from .obf_match import Matching, declaring_class, implementer_check, match_cores, match_similar, member_map
from .obf_rewrite import ClassUse, Plan, describe

ACC_STATIC, ACC_PRIVATE = 0x0008, 0x0002


@dataclass
class ModClasses:
    uses: dict[str, ClassUse] = field(default_factory=dict)  # class name -> its first copy (the one the game loads first)
    # every copy: two jars of one mod can ship a class of the same name (CTB's CjyToyBox.jar and its Halo Dynamics jar)
    copies: list[tuple[Path, str, ClassUse]] = field(default_factory=list)  # (jar, entry, use)
    unreadable: list[str] = field(default_factory=list)


def read_mod_classes(jars: list[Path]) -> ModClasses:
    mod = ModClasses()
    for jar, entry, data in iter_class_files_in_jars(jars, mod.unreadable, skipped_entries=mod.unreadable):
        try:
            use = describe(data)
        except ClassFormatError:
            mod.unreadable.append(f"{jar.name}!{entry}")
            continue
        mod.uses.setdefault(use.name, use)
        mod.copies.append((jar, entry, use))
    return mod


class _Planner:
    def __init__(self, mod: ModClasses, matching: Matching, provided: set[str], old_core: Path, new_core: Path) -> None:
        self.mod, self.m, self.provided = mod, matching, provided
        self.old_core, self.new_core = old_core, new_core
        self.members: dict[str, dict] = {}
        self.problems: dict[str, list[dict]] = {}
        self.proposals: dict[tuple, dict] = {}
        self.overrides: dict[tuple[str, str, str], dict] = {}
        self.dynamic: list[dict] = []

    # -- old-core hierarchy, through the mod's own classes and the obfuscated jars
    def obf(self, name: str) -> bool:
        return name in self.m.old_obf and name not in self.provided

    def _declares(self, name: str, kind: str, member: str, descriptor: str) -> bool:
        use = self.mod.uses[name]
        return any(n == member and d == descriptor for _a, n, d in (use.fields if kind == "field" else use.methods))

    def game_declaring(self, cls: str, name: str, descriptor: str) -> str | None:
        """The obfuscated class declaring the method a mod class's own method overrides, found above every mod class of
        its chain (a mod class B extending mod class A extending a game class overrides the game's method too)."""
        use = self.mod.uses[cls]
        seen, queue = set(), [c for c in (use.super_name, *use.interfaces) if c]
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if current in self.mod.uses:
                parent = self.mod.uses[current]
                queue += [c for c in (parent.super_name, *parent.interfaces) if c]
            elif self.obf(current):
                found = declaring_class(self.m.old, current, "method", name, descriptor)
                if found is not None:
                    return found
        return None

    def declaring(self, owner: str, kind: str, name: str, descriptor: str) -> str | None:
        """The mod class or obfuscated class declaring the member a reference resolves to; None when it is outside both."""
        seen, queue = set(), [owner]
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if current in self.mod.uses:
                if self._declares(current, kind, name, descriptor):
                    return current
                if kind == "method" and name == "<init>":
                    return None
                use = self.mod.uses[current]
                queue += [c for c in (use.super_name, *use.interfaces) if c]
            elif self.obf(current):
                return declaring_class(self.m.old, current, kind, name, descriptor)
        return None

    def _api_named(self, declaring: str, name: str, descriptor: str) -> bool:
        """The obfuscated class's method implements or overrides one an API class (or Object) declares: its name is the
        API's and the obfuscator kept it, even where the members of that class do not match one to one."""
        core = core_index(str(Path(self.old_core).resolve()))
        seen, queue = set(), [declaring]
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if current in self.m.old:
                model = self.m.old[current]
                queue += [c for c in (model.super_name, *model.interfaces) if c]
            elif current in core and _resolve(core, current, "method", name, descriptor):
                return True
        return False

    def member_of(self, declaring: str, kind: str, name: str, descriptor: str) -> dict:
        if kind == "method" and name not in ("<init>", "<clinit>") and self._api_named(declaring, name, descriptor):
            return {"name": name, "how": "implements an API or Object method: the name is kept"}
        if declaring not in self.members:
            self.members[declaring] = member_map(self.m, declaring)
        target = self.members[declaring].get((kind, name, descriptor), {"name": None, "how": "not in the class"})
        if not str(target.get("how", "")).startswith("same position") or target.get("name") is None:
            return target
        return self._position_only(declaring, kind, name, descriptor, target)

    def _position_only(self, declaring: str, kind: str, name: str, descriptor: str, target: dict) -> dict:
        """A match resting only on declaration order is labelled so, and for a method checked against the game's own
        implementations of it: each subtype's implementation, matched by its code, must carry the proposed new name."""
        model = self.m.old[declaring]
        has_code = any(m.shape for m in model.methods if (m.name, m.descriptor) == (name, descriptor)) if kind == "method" else False
        how = "position only" + ("" if has_code else " (no code to compare)")
        if kind != "method":
            return {**target, "how": how, "position_only": True}
        check = implementer_check(self.m, declaring, name, descriptor, target["name"])
        how += f"; game implementations agree {check['agree']}, disagree {check['disagree']}"
        result = {**target, "how": how, "position_only": True, "implementations": check}
        return {**result, "name": None} if check["disagree"] else result

    def problem(self, owner: str, level: str, text: str) -> None:
        self.problems.setdefault(owner, []).append({"level": level, "problem": text})

    # -- the plan
    def class_map(self, used: set[str]) -> dict[str, str]:
        unmatched = [n for n in used if n not in self.m.forward]
        if unmatched:
            match_similar(self.m, unmatched)
        return {n: self.m.forward[n] for n in used if n in self.m.forward}

    def used_obf(self) -> dict[tuple[str, str], set[str]]:
        """{(jar name, class): the obfuscated classes that copy names}."""
        used = {}
        for jar, _entry, use in self.mod.copies:
            names = set(use.classes) | {o for _k, o, _n, _d in use.refs} | {use.super_name, *use.interfaces}
            used[(jar.name, use.name)] = {n for n in names if n and self.obf(n)}
        return used


def _override_renames(planner: _Planner) -> dict[tuple[str, str, str], dict]:
    """{(mod class, name, descriptor): {"name": new name or None, ...}} for each mod method overriding an obfuscated one."""
    renames: dict[tuple[str, str, str], dict] = {}
    for _jar, _entry, use in planner.mod.copies:
        name = use.name
        for access, method, descriptor in use.methods:
            if access & (ACC_STATIC | ACC_PRIVATE) or method in ("<init>", "<clinit>"):
                continue
            declaring = planner.game_declaring(name, method, descriptor)
            if declaring is not None:
                target = planner.member_of(declaring, "method", method, descriptor)
                renames[(name, method, descriptor)] = {**target, "declaring": declaring}
    return renames


def _new_resolution(planner: _Planner, full: Plan, owner: str, kind: str, name: str, descriptor: str) -> str | None:
    """The new-core class declaring a reference after the relink (mod classes as rewritten, then the new obfuscated jars)."""
    m = planner.m
    current, seen, queue = None, set(), [owner]
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        if current in planner.mod.uses:
            use = planner.mod.uses[current]
            members = use.fields if kind == "field" else use.methods
            for _a, own_name, own_descriptor in members:
                renamed = planner.overrides.get((current, own_name, own_descriptor), {}).get("name") or own_name
                if renamed == name and full.descriptor(own_descriptor) == descriptor:
                    return current
            queue += [c for c in (use.super_name, *use.interfaces) if c]
        elif current in m.new:
            return declaring_class(m.new, current, kind, name, descriptor)
    return None


def _forward(planner: _Planner) -> dict[str, str]:
    return {old: new for old, new in planner.m.forward.items() if old not in planner.provided}


def build_plan(jars: list[Path], old_core: Path, new_core: Path, provider_jars: list[Path] | None = None) -> dict:
    """The relink plan for a mod's jars (read-only)."""
    mod = read_mod_classes(jars)
    provided = set(mod.uses)
    for jar in provider_jars or []:
        provided |= _class_names(jar)
    matching = match_cores(old_core, new_core)
    # A library that bundles a game class does not provide it: the game's own is loaded first (96.11, 106.3).
    provided -= matching.old.keys() - set(mod.uses)
    planner = _Planner(mod, matching, provided, old_core, new_core)
    used = planner.used_obf()
    all_used = set().union(*used.values()) if used else set()
    class_map = planner.class_map(all_used)
    for name in sorted(all_used - set(class_map)):
        evidence = planner.m.evidence.get(name, {})
        planner.problem(name, "UNKNOWN", "no unique counterpart on the new core" + (f" ({_describe(evidence)})" if evidence else ""))
    _plan_members(planner, class_map)
    return _summarise(planner, jars, class_map, used, old_core, new_core)


def _plan_members(planner: _Planner, class_map: dict[str, str]) -> None:
    overrides = planner.overrides = _override_renames(planner)
    for (cls, method, descriptor), target in sorted(overrides.items()):
        if target.get("name") is None:
            planner.problem(cls, "UNKNOWN", f"{method}{descriptor} overrides {target['declaring']}'s member, which has no unique match")
    full = Plan(_forward(planner))
    core = core_index(str(Path(planner.new_core).resolve()))
    for jar, _entry, use in planner.mod.copies:
        cls = use.name
        for kind, owner, name, descriptor in sorted(use.refs):
            if not (planner.obf(owner) or owner in planner.mod.uses):
                continue
            declaring = planner.declaring(owner, kind, name, descriptor)
            if declaring is None and not planner.obf(owner):
                continue  # a mod class's own member or one inherited from outside the game's internals
            if declaring in planner.mod.uses:
                target = overrides.get((declaring, name, descriptor)) or {}
                if not target:
                    continue
            elif declaring is not None:
                target = {**planner.member_of(declaring, kind, name, descriptor), "declaring": declaring}
            else:
                target = {"name": name, "how": "declared outside the obfuscated jars", "declaring": None}
            key = (kind, owner, name, descriptor)
            proposal = {"jar": jar.name, "class": cls, "kind": kind, "owner": owner, "name": name, "descriptor": descriptor,
                        "declaring": target.get("declaring") or declaring, "how": target.get("how")}
            if target.get("name") is None:
                planner.problem(cls, "UNKNOWN", f"{kind} {owner}.{name}{descriptor}: {target.get('how')}")
                planner.proposals[(jar.name, cls, *key)] = {**proposal, "status": "UNKNOWN"}
                continue
            new_owner, new_descriptor = full.class_name(owner), full.descriptor(descriptor)
            if target.get("descriptor") and declaring not in planner.mod.uses and target["descriptor"] != new_descriptor:
                planner.problem(cls, "UNKNOWN", f"{kind} {owner}.{name}{descriptor}: the member maps to {target['descriptor']} "
                                                f"but its classes map to {new_descriptor}")
                planner.proposals[(jar.name, cls, *key)] = {**proposal, "status": "UNKNOWN"}
                continue
            proposal.update({"new_owner": new_owner, "new_name": target["name"], "new_descriptor": new_descriptor})
            landed = _new_resolution(planner, full, new_owner, kind, target["name"], new_descriptor)
            expected = full.class_name(proposal["declaring"]) if proposal["declaring"] else None
            if proposal["declaring"] is None:
                resolves = _resolve(core, new_owner, kind, target["name"], new_descriptor) is not False
            else:
                resolves = landed == expected
            proposal["verified_on_new_core"] = resolves
            if not resolves:
                planner.problem(cls, "UNKNOWN", f"{kind} {owner}.{name}{descriptor} -> {new_owner}.{target['name']}{new_descriptor} "
                                                f"resolves to {landed or 'nothing'} on the new core, not {expected}")
            planner.proposals[(jar.name, cls, *key)] = {**proposal, "status": "REVIEW" if resolves else "UNKNOWN"}
    _plan_dynamic(planner, full)
    _reflection(planner)


_LAMBDA = "java/lang/invoke/LambdaMetafactory"


def _plan_dynamic(planner: _Planner, full: Plan) -> None:
    """Lambdas whose functional interface is an obfuscated class: the call site is named after the interface's method, and
    LambdaMetafactory implements that name, so a renamed method renames the site. altMetafactory (marker interfaces,
    bridges) and a game bootstrap method are MANUAL; other bootstraps (string concatenation) only need descriptors."""
    planner.dynamic = []
    for jar, _entry, use in planner.mod.copies:
        for owner, method, name, descriptor, types in use.dynamic:
            interface = descriptor.rpartition(")")[2]
            interface = interface[1:-1] if interface.startswith("L") else ""
            if owner != _LAMBDA:
                if planner.obf(owner):
                    planner.problem(use.name, "MANUAL", f"invokedynamic {name}{descriptor} bootstraps through game internal {owner}")
                continue
            if not planner.obf(interface):
                continue
            row = {"jar": jar.name, "class": use.name, "interface": interface, "name": name, "site_descriptor": descriptor,
                   "descriptor": types[0] if types else None}
            if method != "metafactory" or not types:
                planner.problem(use.name, "MANUAL", f"lambda {name}{descriptor} uses LambdaMetafactory.{method}: not followed")
                planner.dynamic.append({**row, "status": "MANUAL"})
                continue
            declaring = planner.declaring(interface, "method", name, types[0])
            target = planner.member_of(declaring, "method", name, types[0]) if declaring else {"name": name, "how": "declared outside the obfuscated jars"}
            row.update({"declaring": declaring, "how": target.get("how"), "new_name": target.get("name"),
                        "new_interface": full.class_name(interface), "new_site_descriptor": full.descriptor(descriptor)})
            landed = declaring_class(planner.m.new, full.class_name(interface), "method", target.get("name") or "", full.descriptor(types[0]))
            if target.get("name") is None or (declaring and landed != full.class_name(declaring)):
                planner.problem(use.name, "UNKNOWN", f"lambda for {interface}.{name}{types[0]}: {target.get('how')}")
                planner.dynamic.append({**row, "status": "UNKNOWN"})
                continue
            planner.dynamic.append({**row, "status": "REVIEW"})


_REFLECTION = frozenset({("java/lang/Class", n) for n in ("forName", "getMethod", "getDeclaredMethod", "getField", "getDeclaredField")}
                       | {("java/lang/invoke/MethodHandles$Lookup", n) for n in ("findVirtual", "findStatic", "findGetter",
                                                                                "findSetter", "findStaticGetter", "findClass")})


def _reflection(planner: _Planner) -> None:
    """In a class that looks members up by name (Class.getDeclaredMethod and the like), a string constant spelling an old
    obfuscated class name, or the old name of a renamed member of a game class the mod uses, is a lookup the rewrite cannot
    follow (MANUAL). Without such a call the strings are text: yGuard names members `void` and `null`, words a mod prints."""
    renamed_classes = {n for n, new in planner.m.forward.items() if new != n}
    renamed_members = {old for members in planner.members.values() for (_k, old, _d), e in members.items()
                       if e.get("name") and e["name"] != old and old not in ("<init>", "<clinit>")}
    for _jar, _entry, use in planner.mod.copies:
        cls = use.name
        if not any((owner, name) in _REFLECTION for _k, owner, name, _d in use.refs):
            continue
        hits = sorted({s for s in use.strings if s.replace(".", "/") in renamed_classes or s in renamed_members})
        for hit in hits:
            planner.problem(cls, "MANUAL", f"string constant \"{hit}\" spells an old obfuscated name and the class looks members "
                                           "up by name: not rewritten")


def _describe(evidence: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in evidence.items() if v is not None)


def _summarise(planner: _Planner, jars: list[Path], class_map: dict[str, str], used: dict[tuple[str, str], set[str]],
               old_core: Path, new_core: Path) -> dict:
    m = planner.m
    changes = {old: new for old, new in class_map.items() if old != new}
    collisions = sorted(old for old, new in changes.items() if old in m.new)
    per_jar = []
    for jar in jars:
        classes = [use.name for j, _e, use in planner.mod.copies if j == jar]
        blocked = sorted(c for c in classes if planner.problems.get(c) or any(planner.problems.get(n) for n in used.get((jar.name, c), ())))
        renames = [p for p in planner.proposals.values() if p["jar"] == jar.name and p.get("status") == "REVIEW"
                   and (p["new_name"], p["new_owner"], p["new_descriptor"]) != (p["name"], p["owner"], p["descriptor"])]
        touched = sorted({c for c in classes if used.get((jar.name, c), set()) & set(changes)} | {p["class"] for p in renames}
                         | {c for c, n, _d in planner.overrides if c in classes and planner.overrides[(c, n, _d)].get("name") != n}
                         | {d["class"] for d in planner.dynamic if d["jar"] == jar.name and d.get("new_name") not in (None, d["name"])})
        status = "REFUSED" if blocked else ("READY" if touched else "NOTHING_TO_DO")
        per_jar.append({"jar": jar.name, "path": str(jar), "status": status, "classes_to_rewrite": touched, "blocked_classes": blocked,
                        "unreadable_classes": sum(1 for text in planner.mod.unreadable if jar.name in text)})
    classes_out = {old: {"new": class_map.get(old), "evidence": m.evidence.get(old, {}), "renamed": class_map.get(old) not in (None, old),
                         "old_name_now_names_another_class": old in collisions}
                   for old in sorted(set().union(*used.values()) if used else set())}
    return {"schema_version": 1, "mode": "OBF_RELINK_PLAN", "old_core": str(old_core), "new_core": str(new_core),
            "confidence": "REVIEW", "jars": per_jar,
            "classes": classes_out,
            "members": sorted(planner.proposals.values(), key=lambda p: (p["class"], p["owner"], p["name"], p["descriptor"])),
            "overrides": [{"class": c, "name": n, "descriptor": d, "new_name": t.get("name"), "how": t.get("how"),
                           "declaring": t.get("declaring")} for (c, n, d), t in sorted(planner.overrides.items())],
            "dynamic": planner.dynamic,
            "problems": [{"class": c, **p} for c, items in sorted(planner.problems.items()) for p in items],
            "unreadable": planner.mod.unreadable,
            "matcher": {"exact_rounds": m.rounds, "matched_classes": len(m.forward), "old_classes": len(m.old)}}


def rewrite_plan(plan: dict, jar_name: str, class_name: str) -> Plan:
    """The `obf_rewrite.Plan` for one mod class of one jar from a plan `build_plan` returned."""
    classes = {old: c["new"] for old, c in plan["classes"].items() if c["renamed"]}
    refs = {(p["kind"], p["owner"], p["name"], p["descriptor"]): p["new_name"] for p in plan["members"]
            if (p["jar"], p["class"]) == (jar_name, class_name) and p.get("status") == "REVIEW" and p["new_name"] != p["name"]}
    declared = {(o["name"], o["descriptor"]): o["new_name"] for o in plan["overrides"]
                 if o["class"] == class_name and o.get("new_name") and o["new_name"] != o["name"]}
    dynamic = {(d["name"], d["site_descriptor"]): d["new_name"] for d in plan.get("dynamic", [])
               if (d["jar"], d["class"]) == (jar_name, class_name) and d["status"] == "REVIEW" and d["new_name"] != d["name"]}
    return Plan(classes, refs, declared, dynamic)
