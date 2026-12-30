"""Revive's step for game internals a new build renamed: `obf-relink` inside revive (ROADMAP-3 item 96.11, 2026-12-19).

Every RC10 break (Station Augments, Wide Horizons, CTB) was relinked by hand outside revive (100.8). When a revive scan
reports a `jar-linkage-unresolved` reference into the game's obfuscated internals, revive now computes `obf-relink`'s plan
from the core the working copy's jars link against to the target core, and applies it only when a person named it for
this run (`revive --approve obf-relink`). Why named only: every mapping is REVIEW (structure, not proof; some rest on
declaration order alone, `obf_relink` module docstring and 100.2), so a standing approval in AUTOMATION_POLICY.json, or
the queue's standing `jar-linkage-unresolved` approval for return-type recompiles, never covers it. Without the name the
plan is reported and nothing in working/ changes.

The old core is the installed core whose own version is exactly the build working/mod_info.json declared when revive
started (before the gameVersion fixers rewrite it), or `--relink-from CORE`. Never the reference core: that one is read
from original/ and matched by base version (Station Augments' original says 0.98a-RC5; its jar named RC9's internals).
"""
from __future__ import annotations

import os
import zipfile
from collections.abc import Callable
from pathlib import Path

from .bytecode.bytecode import BytecodeUnavailable  # noqa: F401  re-exported for revive._try_fixers (revive.py is at its line ceiling)
from .mod_files import read_mod_info

OBF_RELINK = "obf-relink"
LINKAGE_FINDING = "jar-linkage-unresolved"


def declared_build(working: Path) -> str | None:
    """working/mod_info.json gameVersion, read before revive changes anything."""
    value = (read_mod_info(working) or {}).get("gameVersion")
    return value.strip() if isinstance(value, str) and value.strip() else None


def exact_core_for(declared: str | None, search_roots: list[Path], *, exclude: Path | None = None) -> Path | None:
    """The installed starsector-core whose own version is exactly `declared` (not just its base version), or None."""
    from .game_version import core_game_version

    if not declared:
        return None
    skip = Path(exclude).resolve() if exclude else None
    for root in search_roots:
        root = Path(root)
        candidates = [root, root / "starsector-core"]
        if root.is_dir():
            candidates += [child / "starsector-core" for child in sorted(root.iterdir()) if child.is_dir()]
        for core in candidates:
            if not (core / "starfarer_obf.jar").is_file() or (skip and core.resolve() == skip):
                continue
            if (core_game_version(core) or "").lower() == declared.lower():
                return core
    return None


def linked_core(declared: str | None, vanilla_core: Path, explicit: Path | None = None) -> Path | None:
    """The core the working copy's jars link against: `--relink-from`, else the installed core of the declared build,
    among the installs beside the target core."""
    if explicit is not None:
        return Path(explicit)
    return exact_core_for(declared, [Path(vanilla_core).resolve().parent.parent], exclude=Path(vanilla_core))


def _internal_owner(evidence: str) -> bool:
    from .obfuscated_members import is_internal

    return is_internal(evidence.split(" ", 1)[0].replace(".", "/"))


def internal_breaks(findings: list[dict]) -> list[str]:
    """Files of `jar-linkage-unresolved` findings that name an obfuscated game internal (the plan costs ~13 s on Station
    Augments, so it is computed only when one exists)."""
    return sorted({f.get("file") or "" for f in findings
                   if f.get("id") == LINKAGE_FINDING and any(_internal_owner(str(e)) for e in f.get("evidence") or [])})


def _summary(plan: dict) -> dict:
    weak = sum(1 for p in [*plan["members"], *plan["overrides"]] if "position only" in str(p.get("how")))
    return {"jars": [{key: row.get(key) for key in ("jar", "status", "classes_to_rewrite", "blocked_classes", "installed", "errors")
                      if row.get(key) is not None} for row in plan["jars"]],
            "position_only_mappings": weak, "problems": [f"{p['level']} {p['class']}: {p['problem']}" for p in plan["problems"]][:12]}


def obf_relink_step(workspace: Path, findings: list[dict], *, declared: str | None, vanilla_core: Path | None,
                    relink_from: Path | None, named: set[str], apply: bool, provider_roots: list[Path] | None) -> tuple[dict | None, dict | None]:
    """(applied entry or None, report or None). No report when no finding names a game internal."""
    from .atlas.atlas_classfile import ClassFormatError
    from .obf_relink import ObfRelinkError, _inside, declared_jars, run
    from .scan.scan_jarchecks import other_mod_jars

    files = internal_breaks(findings)
    if vanilla_core is None or not files:
        return None, None
    old_core = linked_core(declared, vanilla_core, relink_from)
    report = {"files": files, "old_core": str(old_core) if old_core else None, "new_core": str(vanilla_core), "declared": declared}
    if old_core is None:
        return None, {**report, "state": "NO_OLD_CORE",
                      "reason": f"no installed core reports the declared build {declared!r} beside the target; pass --relink-from "
                                "<the starsector-core the jars were built or last relinked against>"}
    permitted = OBF_RELINK in named
    working = Path(workspace) / "working"
    providers = other_mod_jars(working, (read_mod_info(working) or {}).get("id"), Path(vanilla_core), provider_roots)
    outside = [jar for jar in declared_jars(working) if not _inside(jar, working)]
    if outside and permitted and apply:  # a `..` or linked jar entry: revive writes only under working/
        return None, {**report, "state": "REFUSED", "reason": f"jar(s) outside working/: {', '.join(map(str, outside))}"}
    try:
        result = run(workspace, Path(old_core), Path(vanilla_core), apply=permitted and apply, provider_jars=providers)
    except (ObfRelinkError, OSError, ValueError, zipfile.BadZipFile, ClassFormatError, KeyError, IndexError, AttributeError) as exc:
        # The matcher meets jars nobody wrote for it: a failure is this step's report, never a revive with no REVIVE.json.
        return None, {**report, "state": "FAILED", "reason": f"{type(exc).__name__}: {exc}"}
    report.update(_summary(result))
    changed = result.get("changed_jars") or []
    if changed:
        paths = sorted(Path(os.path.relpath(Path(row["path"]).resolve(), working.resolve())).as_posix()
                       for row in result["jars"] if row.get("installed"))
        entry = {"finding": LINKAGE_FINDING, "files": paths, "why": f"approved ({OBF_RELINK}, REVIEW: live-test)"}
        # PARTIAL keeps the build stamp held: a jar left REFUSED or failing its checks still names the old build's internals.
        whole = all(row.get("installed") or row["status"] == "NOTHING_TO_DO" for row in result["jars"])
        return entry, {**report, "state": "APPLIED" if whole else "PARTIAL", "changed_jars": changed}
    if not any(row["status"] == "READY" for row in result["jars"]):
        return None, {**report, "state": "REFUSED", "reason": "no jar's plan is READY (see problems)"}
    if result.get("applied"):
        return None, {**report, "state": "NOT_INSTALLED", "reason": "a READY jar failed its checks after the rewrite (see errors)"}
    if not permitted:
        return None, {**report, "state": "AWAITING_APPROVAL",
                      "reason": f"name it for this run: --approve {OBF_RELINK} (a standing approval does not cover it; every mapping is REVIEW)"}
    return None, {**report, "state": "READY_NOT_APPLIED", "reason": "rerun with --apply"}


def deferring_stamp(findings: list[dict]) -> list[dict]:
    """The findings revive's fixer rounds may act on: without the gameVersion finding while a jar names a game internal the
    target renamed. That fixer writes another base version (0.97a -> 0.98.5a) in the rounds, before the relink; owner
    2026-12-19, on 96.11's question 3: hold it as the same-base stamp is held. `relink_then_stamp` runs it afterwards."""
    from .revive_version import STAMP_FINDING

    return [f for f in findings if f.get("id") != STAMP_FINDING] if internal_breaks(findings) else findings


def relink_then_stamp(workspace: Path, findings: list[dict], *, rescan: Callable[[], list[dict]], declared: str | None,
                      vanilla_core: Path | None, relink_from: Path | None, named: set[str], apply: bool,
                      provider_roots: list[Path] | None, target: str, approved: set[str],
                      reference_core: Path | None = None) -> tuple[list[tuple[dict, int]], list[dict], dict | None, dict | None]:
    """obf-relink, then the gameVersion fixes, which are HELD while a jar still names the old build's internals: a target
    label on such jars would hide the core the next run must relink from. The same-base stamp (100.11) and the other-base
    fixer the rounds deferred (`deferring_stamp`) both wait. Returns ([(applied entry, findings before it)], findings
    after, obf-relink report, build stamp report)."""
    from .revive import _try_fixers
    from .revive_version import STAMP_FINDING, stamp_target_build

    steps: list[tuple[dict, int]] = []
    working = Path(workspace) / "working"
    relinked, report = obf_relink_step(workspace, findings, declared=declared, vanilla_core=vanilla_core, relink_from=relink_from,
                                       named=named, apply=apply, provider_roots=provider_roots)
    if relinked:
        steps.append((relinked, len(findings)))
        findings = rescan()
    hold = report is not None and report["state"] != "APPLIED"
    deferred = [f for f in findings if f.get("id") == STAMP_FINDING] if report is not None else []
    if deferred and not hold:  # relinked: the other-base gameVersion fix the rounds held back runs now, under its own gate
        applied, _pending = _try_fixers(working, deferred, target=target, vanilla_core=vanilla_core, approved=approved, apply=apply,
                                        named=named, reference_core=reference_core)
        steps += [(entry, len(findings)) for entry in applied]
        if applied:
            findings = rescan()
    stamped, stamp = stamp_target_build(working, target, approved=approved, apply=apply and not hold)
    if hold and report is not None and (stamp or deferred):
        stamp = {**(stamp or {"from": declared, "to": target}), "state": "HELD",
                 "reason": f"obf-relink {report['state']}: the jars still name {declared}'s internals"}
    if stamped:
        steps.append((stamped, len(findings)))
        findings = rescan()
    return steps, findings, report, stamp


def render_lines(report: dict | None, workspace: Path) -> list[str]:
    """REVIVE.md's obf-relink section."""
    if not report:
        return []
    lines = ["", f"## Renamed game internals: obf-relink {report['state']}", "",
             f"- {len(report['files'])} jar class(es) call internals the target renamed; old core `{report['old_core']}` "
             f"(declared `{report['declared']}`) -> `{report['new_core']}`."]
    lines += [f"- {row['jar']}: {row['status']}" + (" (installed)" if row.get("installed") else "")
              + (f"; {'; '.join(row['errors'])}" if row.get("errors") else "") for row in report.get("jars") or []]
    if report.get("position_only_mappings"):
        lines.append(f"- {report['position_only_mappings']} mapping(s) rest on declaration order alone: live-test those paths first.")
    lines += [f"- not relinked: {problem}" for problem in report.get("problems") or []]
    if report.get("reason"):
        lines.append(f"- {report['reason']}")
    if report["state"] in ("AWAITING_APPROVAL", "READY_NOT_APPLIED"):
        lines.append(f"- Review the plan (`bridgeforge obf-relink \"{workspace}\" --old-core \"{report['old_core']}\" --new-core "
                     f"\"{report['new_core']}\"`), then `bridgeforge revive \"{workspace}\" --apply --approve {OBF_RELINK}`.")
    return lines
