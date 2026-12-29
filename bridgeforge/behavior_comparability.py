"""Whether two baselines may be compared at all, and which approvals may speak about them (split from behavior_evaluation.py, 106.3)."""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

# `r3`, a name's `[BF r3]`, or a version's `2.0.0+bf.4` (build_tag.py). The two are separate counters: one is bumped without the other.
_NAME_BUILD = re.compile(r"(?:.*\[\w+ )?r(\d+)\]?", re.I)
_VERSION_BUILD = re.compile(r"(.*)\+bf\.(\d+)", re.I)
# Only these describe a build; the others describe the original, in the old game or by its files.
_NOT_A_REVIVED_BUILD = frozenset({"static-floor", "partial-original"})
RERUN = "not-recorded: this diff does not say whether its two sides can be compared; run behavior-diff again"


def _build_parts(build: object) -> tuple[str, int] | None:
    """(which counter, its number), or None for a name that has none."""
    text = str(build or "").strip()
    if found := _NAME_BUILD.fullmatch(text):
        return "name", int(found[1])
    if found := _VERSION_BUILD.fullmatch(text):
        return "version " + found[1].strip().casefold(), int(found[2])
    return None


def is_later(build: object, than: object) -> bool | None:
    """Whether `build` came after `than`; None when their names cannot tell, e.g. `r3` and `r1b`, or two versions of the original."""
    if build and str(build).strip() == str(than).strip():
        return False
    one, other = _build_parts(build), _build_parts(than)
    if one is None or other is None:
        return None
    counters = {one[0], other[0]}
    if len(counters) > 1 and ("name" in counters or "version " not in counters):  # "+bf.3" names no version, so it is taken as the other's
        return None
    return one[1] > other[1]


def reference_kind(baseline: Mapping[str, Any]) -> str:
    reference = baseline.get("reference")
    return str((reference.get("kind") if isinstance(reference, dict) else None) or "reference not recorded")


def _input(baseline: Mapping[str, Any]) -> dict[str, Any]:
    source = baseline.get("input")
    return source if isinstance(source, dict) else {}


def _same_thing(before: Mapping[str, Any], after: Mapping[str, Any]) -> str | None:
    """Why both sides are one build, or None. Two observation files with the same bytes prove nothing: a change that broke nothing gives
    exactly that. Two saves with the same bytes are one save."""
    old, new = _input(before), _input(after)
    if old.get("kind") == "starsector-save" and old.get("sha256") and old["sha256"] == new.get("sha256"):
        return "both baselines were made from the same save"
    reference = before.get("reference")
    if isinstance(reference, dict) and reference.get("id") and reference == after.get("reference"):
        return f"both baselines are of {reference_kind(before)} {reference['id']}"
    return None


def comparability(before: Mapping[str, Any], after: Mapping[str, Any], compared: Mapping[str, int]) -> list[str]:
    """Why these two baselines cannot show that nothing changed (106.3, D6): two empty ones, of different scenarios, once gave PASS."""
    problems = []
    if not compared["runtime"] and not (reference_kind(before) == "static-floor" and compared["static"]):
        problems.append("nothing-compared: neither baseline holds an observation")
    if same := _same_thing(before, after):
        problems.append(f"same-on-both-sides: {same}")
    if (kind := reference_kind(after)) in _NOT_A_REVIVED_BUILD:
        problems.append(f"after-is-not-a-build: the after baseline is a {kind}, which describes the original")
    scenarios = [" ".join(str(side.get("scenario") or "").split()) or "not recorded" for side in (before, after)]
    remedy = "write one of the baselines again with the same --scenario, naming what was played, not the run"
    if "not recorded" in scenarios:
        problems.append(f"scenario-not-recorded: before {scenarios[0]}, after {scenarios[1]}; {remedy}")
    elif scenarios[0].casefold() != scenarios[1].casefold():
        problems.append(f"different-scenarios: before {scenarios[0]}, after {scenarios[1]}; {remedy}")
    return problems


def made_with(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, object]:
    """Whether both saves had the same mods. Said beside the result and not counted: a revival is always compared across game builds."""
    from .live.live_trust import compare_made_with

    if not before.get("made_with") and not after.get("made_with"):
        return {"status": "NOT_RECORDED"}
    return compare_made_with(before.get("made_with"), after.get("made_with"))


def diff_problems(diff: Mapping[str, Any]) -> list[str]:
    """Why a stored diff is no comparison. One written before 2026-12-29 does not say, and that is a reason too."""
    problems = diff.get("problems")
    return [str(problem) for problem in problems] if isinstance(problems, list) else [RERUN]


def is_save_scenario(scenario: str) -> bool:
    """`save-reload`, `load game`, but not `reload-missiles`, `preload` or `load-out check`: the word itself, not its letters."""
    words = re.findall(r"[a-z0-9]+", scenario.lower())
    loads = any(word == "load" and words[index + 1:index + 2] != ["out"] for index, word in enumerate(words))
    return loads or not {"save", "saves", "savegame", "saveload", "savereload"}.isdisjoint(words)


def with_status(entries: Iterable[object], statuses: Iterable[str]) -> list[dict[str, Any]]:
    """The entries of a risks or unknowns file that have one of these statuses, however it was typed."""
    wanted = {status.upper() for status in statuses}
    return [item for item in entries if isinstance(item, dict) and str(item.get("status") or "").strip().upper() in wanted]
