"""Name-blind matching of one core's obfuscated classes and members to another's, for `obf-relink` (ROADMAP-3 item 100.2).

Classes first, by fingerprint (`obf_model`): access flags, supertypes, the multiset of field descriptors and of method
descriptors with their code shape, and the string constants, with every obfuscated class name a hole. A fingerprint held by
exactly one class on each side is a match; matched classes then fill their holes on both sides (`=<new name>`) and the next
round splits groups that were tied. What is left (classes whose code changed) is scored by similarity on request, and taken
only when the best candidate is clearly ahead of the next and the match is mutual.

Members inside a matched pair: the same descriptor and code shape, held by one member on each side; then, for a class whose
declaration order is unchanged, the position among identical members; then the only member left with that descriptor.
Anything else is ambiguous and stays unmapped: picking the closest code among several members of one descriptor was wrong
2 times in 49 on the 0.98a-RC8 -> 0.98.5a-RC9 control, so it is not done. A mapping is evidence, never proof: callers report
it as REVIEW at most.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .obf_model import HOLE, ClassModel, MemberModel, load_core, map_descriptor

MAX_ROUNDS = 12
SIMILAR_MIN = 0.6  # the best candidate's score
# ... or this, when the best candidate also has the old class's name: a class kept unobfuscated whose constants changed
# (`com.fs.starfarer.Version`, 0.543 against 0.115 for the runner-up on RC9 -> RC10). The name supports the structure; it
# never picks a class on its own.
SAME_NAME_MIN = 0.4
SIMILAR_MARGIN = 0.15  # ... and its lead over the runner-up
_KIND_FLAGS = 0x0200 | 0x0400 | 0x2000 | 0x4000  # interface, abstract, annotation, enum
ACC_STATIC = 0x0008


@dataclass
class Matching:
    old: dict[str, ClassModel]
    new: dict[str, ClassModel]
    old_obf: frozenset[str]
    new_obf: frozenset[str]
    forward: dict[str, str] = field(default_factory=dict)
    backward: dict[str, str] = field(default_factory=dict)
    evidence: dict[str, dict] = field(default_factory=dict)
    rounds: int = 0

    def old_token(self, name: str) -> str:
        if name in self.forward:
            return "=" + self.forward[name]
        return HOLE if name in self.old_obf else name

    def new_token(self, name: str) -> str:
        if name in self.backward:
            return "=" + name
        return HOLE if name in self.new_obf else name

    def token(self, side: str):
        return self.old_token if side == "old" else self.new_token

    def add(self, old: str, new: str, evidence: dict) -> None:
        self.forward[old], self.backward[new] = new, old
        self.evidence[old] = evidence


def member_key(member: MemberModel, token) -> tuple:
    return (member.access, map_descriptor(member.descriptor, token), member.shape, tuple(token(r) for r in member.obf_refs))


def class_key(model: ClassModel, token) -> tuple:
    return (model.access & ~0x0020, token(model.super_name), tuple(sorted(token(i) for i in model.interfaces)),
            tuple(sorted((f.access, map_descriptor(f.descriptor, token)) for f in model.fields)),
            tuple(sorted(member_key(m, token) for m in model.methods)), tuple(sorted(model.strings)))


def _exact_rounds(matching: Matching) -> None:
    for round_number in range(1, MAX_ROUNDS + 1):
        groups: dict[tuple, tuple[list[str], list[str]]] = defaultdict(lambda: ([], []))
        for name, model in matching.old.items():
            if name not in matching.forward:
                groups[class_key(model, matching.old_token)][0].append(name)
        for name, model in matching.new.items():
            if name not in matching.backward:
                groups[class_key(model, matching.new_token)][1].append(name)
        found = [(olds[0], news[0]) for olds, news in groups.values() if len(olds) == 1 and len(news) == 1]
        for old, new in found:
            matching.add(old, new, {"method": "exact", "round": round_number})
        matching.rounds = round_number
        if not found:
            break


@lru_cache(maxsize=2)
def _match_cached(old_core: str, new_core: str, _stamp: tuple) -> Matching:
    old, old_obf, _ = load_core(Path(old_core))
    new, new_obf, _ = load_core(Path(new_core))
    matching = Matching(old, new, old_obf, new_obf)
    _exact_rounds(matching)
    return matching


def match_cores(old_core: Path, new_core: Path) -> Matching:
    """The exact class matching of two cores' obfuscated jars (cached per process). Similar matches are added on request
    (`match_similar`), so the same object grows; each similar match records its scores."""
    old_root, new_root = Path(old_core).expanduser().resolve(), Path(new_core).expanduser().resolve()
    stamp = tuple(sorted((str(p), p.stat().st_mtime_ns) for root in (old_root, new_root) for p in root.glob("*_obf.jar")))
    return _match_cached(str(old_root), str(new_root), stamp)


def _features(model: ClassModel, token) -> list[Counter]:
    return [Counter((m.access & ACC_STATIC, map_descriptor(m.descriptor, token)) for m in model.methods),
            Counter((f.access & ACC_STATIC, map_descriptor(f.descriptor, token)) for f in model.fields),
            Counter(m.shape for m in model.methods if m.shape),
            Counter(model.strings),
            Counter(ref for m in model.methods for ref in m.fixed_refs)]


def _jaccard(a: Counter, b: Counter) -> float | None:
    if not a and not b:
        return None
    union = sum((a | b).values())
    return sum((a & b).values()) / union if union else None


def similarity(a: list[Counter], b: list[Counter]) -> float:
    scores = [s for s in (_jaccard(x, y) for x, y in zip(a, b)) if s is not None]
    return sum(scores) / len(scores) if scores else 0.0


def _ranked(features: list[Counter], model: ClassModel, pool: dict[str, tuple[ClassModel, list[Counter]]]) -> list[tuple[float, str]]:
    ranked = [(similarity(features, other_features), name) for name, (other, other_features) in pool.items()
              if other.access & _KIND_FLAGS == model.access & _KIND_FLAGS]
    return sorted(ranked, reverse=True)


def match_similar(matching: Matching, wanted: list[str]) -> None:
    """Match each wanted old class the exact rounds left open to the clearly most similar unmatched new class, when the
    choice is mutual (that new class has no closer unmatched old class). Then the exact rounds run again."""
    open_old = {n: (m, _features(m, matching.old_token)) for n, m in matching.old.items() if n not in matching.forward}
    open_new = {n: (m, _features(m, matching.new_token)) for n, m in matching.new.items() if n not in matching.backward}
    added = False
    for name in sorted(set(wanted)):
        if name not in open_old:
            continue
        model, features = open_old[name]
        ranked = _ranked(features, model, open_new)
        if not ranked:
            continue
        best, runner = ranked[0], ranked[1] if len(ranked) > 1 else (0.0, None)
        evidence = {"method": "similar", "score": round(best[0], 3), "runner_up": round(runner[0], 3), "runner_up_class": runner[1]}
        floor = SAME_NAME_MIN if best[1] == name else SIMILAR_MIN
        if best[1] == name:
            evidence["same_name"] = True
        if best[0] < floor or best[0] - runner[0] < SIMILAR_MARGIN:
            matching.evidence.setdefault(name, {**evidence, "method": "ambiguous", "best_class": best[1]})
            continue
        reverse = _ranked(open_new[best[1]][1], open_new[best[1]][0], open_old)
        if reverse and reverse[0][1] != name and reverse[0][0] >= best[0]:  # a tie is not a mutual choice
            matching.evidence.setdefault(name, {**evidence, "method": "ambiguous", "best_class": best[1], "reverse_best": reverse[0][1]})
            continue
        matching.add(name, best[1], evidence)
        open_new.pop(best[1])
        added = True
    if added:
        _exact_rounds(matching)


def _pair_tables(matching: Matching, old: ClassModel, new: ClassModel):
    for kind, old_members, new_members in (("field", old.fields, new.fields), ("method", old.methods, new.methods)):
        if kind == "field":
            old_keys = [(m.access, map_descriptor(m.descriptor, matching.old_token)) for m in old_members]
            new_keys = [(m.access, map_descriptor(m.descriptor, matching.new_token)) for m in new_members]
        else:
            old_keys = [member_key(m, matching.old_token) for m in old_members]
            new_keys = [member_key(m, matching.new_token) for m in new_members]
        yield kind, old_members, new_members, old_keys, new_keys


def member_map(matching: Matching, old_class: str) -> dict[tuple[str, str, str], dict]:
    """{(kind, old name, old descriptor): {"name": new name or None, "descriptor": mapped descriptor, "how": ..., ...}} for
    every member of a matched class. "name" None means ambiguous: no new member is chosen."""
    new_class = matching.forward.get(old_class)
    if new_class is None:
        return {}
    old, new = matching.old[old_class], matching.new[new_class]
    result: dict[tuple[str, str, str], dict] = {}
    for kind, old_members, new_members, old_keys, new_keys in _pair_tables(matching, old, new):
        taken: set[int] = set()
        chosen: dict[int, tuple[int, str]] = {}
        old_groups, new_groups = defaultdict(list), defaultdict(list)
        for i, key in enumerate(old_keys):
            old_groups[key].append(i)
        for j, key in enumerate(new_keys):
            new_groups[key].append(j)
        same_order = old_keys == new_keys
        for key, olds in old_groups.items():
            news = new_groups.get(key, [])
            if len(olds) == len(news) and (len(olds) == 1 or same_order):
                for i, j in zip(olds, news):
                    chosen[i] = (j, "same descriptor and code" if len(olds) == 1 else "same position among identical members")
                    taken.add(j)
        for i, member in enumerate(old_members):
            if i in chosen:
                continue
            descriptor = old_keys[i][1]
            static = member.access & ACC_STATIC
            candidates = [j for j, other in enumerate(new_members) if j not in taken and other.access & ACC_STATIC == static
                          and new_keys[j][1] == descriptor and (other.name == "<init>") == (member.name == "<init>")]
            rivals = [k for k, other in enumerate(old_members) if k not in chosen and other.access & ACC_STATIC == static
                      and old_keys[k][1] == descriptor and (other.name == "<init>") == (member.name == "<init>")]
            if len(candidates) == 1 and len(rivals) == 1:  # one left on each side: with two old ones, which survived is a guess
                chosen[i] = (candidates[0], "only member left with this descriptor")
                taken.add(candidates[0])
        for i, member in enumerate(old_members):
            pick = chosen.get(i)
            entry = {"descriptor": old_keys[i][1], "name": None, "how": "ambiguous or removed"}
            if pick is not None:
                target = new_members[pick[0]]
                entry = {"name": target.name, "descriptor": target.descriptor, "how": pick[1]}
            result[(kind, member.name, member.descriptor)] = entry
    return result


def declaring_class(models: dict[str, ClassModel], owner: str, kind: str, name: str, descriptor: str) -> str | None:
    """The class of `models` that declares the member a reference to `owner` resolves to (superclasses, then interfaces),
    or None when it is declared outside `models` (the JDK or the API: such a name is not obfuscated) or nowhere."""
    seen, stack = set(), [owner]
    while stack:
        current = stack.pop(0)
        if current in seen or current not in models:
            continue
        seen.add(current)
        model = models[current]
        members = model.fields if kind == "field" else model.methods
        if any(m.name == name and m.descriptor == descriptor for m in members):
            return current
        if kind == "method" and name == "<init>":
            return None
        stack += [c for c in (model.super_name, *model.interfaces) if c]
    return None


def implementer_check(matching: Matching, old_class: str, name: str, descriptor: str, new_name: str) -> dict:
    """How many of the old core's direct subtypes of `old_class` that implement `name descriptor` with code have that
    implementation matched by code to a method called `new_name` on the new core ("agree"), or to another name
    ("disagree"). Evidence for a member matched only by its position, as an interface's abstract methods are."""
    agree = disagree = 0
    for sub, model in matching.old.items():
        if old_class not in (model.super_name, *model.interfaces) or sub not in matching.forward:
            continue
        if not any(m.shape and (m.name, m.descriptor) == (name, descriptor) for m in model.methods):
            continue
        entry = member_map(matching, sub).get(("method", name, descriptor), {})
        if entry.get("name") is None or str(entry.get("how", "")).startswith("same position"):
            continue
        if entry["name"] == new_name:
            agree += 1
        else:
            disagree += 1
    return {"agree": agree, "disagree": disagree}
