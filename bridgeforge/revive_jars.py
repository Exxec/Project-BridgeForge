"""Revive's approved jar rebuilds, and fixers whose tool could not run (ROADMAP-3 104.6; moved out of revive.py, at its cap).

A fixer that ran and declined is FIXER_REFUSED. One whose tool could not build or run (a bytecode helper in an access-denied
temp folder, no JDK) is FIXER_REFUSED with `cause: TOOL_UNAVAILABLE`: revive lists it with its reason, makes it an owner
packet (an agent cannot make the helper run), and its command exits 1. On 2026-12-19 such a refusal became an agent packet
with no reason shown and the run exited 0 on six workspaces, as if nothing were left to do. The exit 1 applies only when the
fixer would have run (`fails_run`: --apply, and approved or all SAFE; owner 2026-12-19, "Yes"): a dry run or an unapproved
fixer still lists it in REVIVE.md and REVIVE.json.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .bytecode.bytecode import BytecodeUnavailable

TOOL_UNAVAILABLE = "TOOL_UNAVAILABLE"


def refusal(finding: str, reason: str, *, unavailable: bool = False, fails_run: bool = True, **extra) -> dict:
    """A FIXER_REFUSED entry; `unavailable` when the fixer's tool could not build or run, and then `fails_run` when this run
    would have applied it (the approved rebuilds below run only then)."""
    cause = {"cause": TOOL_UNAVAILABLE, "fails_run": fails_run} if unavailable else {}
    return {"finding": finding, "state": "FIXER_REFUSED", "reason": reason, **extra, **cause}


def could_not_run(entry: dict | None) -> bool:
    return bool(entry) and entry.get("state") == "FIXER_REFUSED" and entry.get("cause") == TOOL_UNAVAILABLE


def partial_refusals(entries: list[dict]) -> list[dict]:
    """{finding, reason} of each file a fixer left alone while changing others, once each, in order (ROADMAP-3 104.10). These
    never fail the run, unlike a fixer that could not run: the rest of the fixer's work was done and the finding stays."""
    seen: dict[tuple[str, str], dict] = {}
    for entry in entries:
        if entry.get("partial"):
            seen.setdefault((entry["finding"], entry["reason"]), {"finding": entry["finding"], "reason": entry["reason"]})
    return list(seen.values())


def approved_rebuilds(workspace: Path, findings: list[dict], *, approved: set[str], apply: bool, vanilla_core: Path | None,
                      reference_core: Path | None, libs: list[Path] | None,
                      rescan: Callable[[], list[dict]]) -> tuple[list[tuple[dict, int]], list[dict], list[dict]]:
    """(applied entries with the finding count before each, findings after, refusals) of the jar rebuilds a policy approved:
    src-to-jar for edited sources (92.25), relink for return-type-only calls, interface ports. Each needs --apply and a core."""
    steps: list[tuple[dict, int]] = []
    refused: list[dict] = []
    if not apply or vanilla_core is None:
        return steps, findings, refused
    working = Path(workspace) / "working"

    def present(finding: str) -> bool:
        return finding in approved and any(f["id"] == finding for f in findings)

    if present("jar-source-not-rebuilt"):
        built = _src_to_jar(workspace, working, vanilla_core, reference_core, libs, refused)
        if built:
            steps.append(({"finding": "jar-source-not-rebuilt", "files": built, "why": "approved (src-to-jar)"}, len(findings)))
            findings = rescan()
    # Relink: recompile classes whose game calls changed only by return type, from unedited source, patched only when nothing
    # else changes (jar_batch; 19 queued mods by hand, 2026-09-30).
    if present("jar-linkage-unresolved"):
        from bridgeforge.bytecode.jar_batch import relink_workspace

        try:
            relinked = relink_workspace(workspace, vanilla_core, apply=True)
        except BytecodeUnavailable as exc:
            refused.append(refusal("jar-linkage-unresolved", f"relink: {exc}", unavailable=True))
            relinked = {"state": None, "jars": []}
        if relinked["state"] in ("RELINKED", "PARTIAL") and any(j.get("state") == "RELINKED" for j in relinked["jars"]):
            steps.append(({"finding": "jar-linkage-unresolved", "files": [j["jar"] for j in relinked["jars"] if j.get("state") == "RELINKED"],
                           "why": "approved (relink)"}, len(findings)))
            findings = rescan()
    # Interface ports: known contract changes on jar classes (jar_batch.port_interfaces).
    if present("jar-interface-method-missing"):
        from bridgeforge.bytecode.jar_batch import port_interfaces

        try:
            done = [j["jar"] for j in port_interfaces(workspace, vanilla_core, apply=True)["jars"] if j.get("state") == "PORTED"]
        except BytecodeUnavailable as exc:
            refused.append(refusal("jar-interface-method-missing", f"port-interfaces: {exc}", unavailable=True))
            done = []
        if done:
            steps.append(({"finding": "jar-interface-method-missing", "files": done, "why": "approved (port-interfaces)"}, len(findings)))
            findings = rescan()
    return steps, findings, refused


def _src_to_jar(workspace: Path, working: Path, vanilla_core: Path, reference_core: Path | None, libs: list[Path] | None,
                refused: list[dict]) -> list[str]:
    """Rebuild jar classes whose src/ BridgeForge edited, proven against the reference core first, so a jar built from other
    source is refused, never overwritten. Returns the jars installed."""
    from bridgeforge.bytecode.jar_batch import _info
    from bridgeforge.bytecode.src_to_jar import SrcToJarError, src_to_jar

    built = []
    for jar_rel in [j for j in _info(working).get("jars") or [] if isinstance(j, str) and (working / j).is_file()]:
        try:
            run = src_to_jar(workspace, jar_rel, vanilla_core=Path(vanilla_core), reference_core=reference_core,
                             extra_classpath=libs, apply=True)
        except (SrcToJarError, OSError, BytecodeUnavailable) as exc:
            refused.append(refusal("jar-source-not-rebuilt", f"{jar_rel}: {exc}", unavailable=isinstance(exc, BytecodeUnavailable)))
            continue
        if run.get("installed"):
            built.append(jar_rel)
        elif run["status"] != "NOTHING_TO_BUILD":
            reasons = run.get("refusals") or [str(e) for e in (run.get("compile") or {}).get("errors", [])[:3]]
            refused.append(refusal("jar-source-not-rebuilt", f"{jar_rel}: " + "; ".join(reasons)))
    return built


def rebuild_after_fix(workspace: Path, packet: dict, changed: list[str]) -> dict | None:
    """After a verified agent fix was copied into `working/`: rebuild the jar its sources are compiled into (ROADMAP-3 93.15), or None
    when no jar holds them. {"built": [jars], "refused": [why]}. The fix used to wait in the source, and the game ran the old class,
    until a later revive was approved to rebuild it.

    `src_to_jar` decides as it does there: the author's source must reproduce the shipped class with the core the mod was made for, and
    the new class may lose only the fields the packets list. Library jars come from the `mods/` beside that core."""
    from .bytecode.src_to_jar import SrcToJarError, src_to_jar
    from .escalation.escalation import JAR_SOURCE_ROOTS
    from .revive_version import _resolve_reference_core
    from .scan.scan_jarchecks import other_mod_jars

    backed = {source: jar for source, jar in (packet.get("jar_sources") or {}).items() if source in changed}
    if not backed:
        return None
    if not packet.get("vanilla_core"):
        return {"built": [], "refused": ["no target core in the packet: run revive with --vanilla-core, then src-to-jar"]}
    core, working = Path(packet["vanilla_core"]), Path(workspace) / "working"
    reference = _resolve_reference_core(Path(workspace), core)
    libs = other_mod_jars(working, None, reference, None) if reference else []
    built, refused = [], []
    for jar, root in sorted({(jar, next((r for r in JAR_SOURCE_ROOTS if source.startswith(r)), "")) for source, jar in backed.items()}):
        if not root:
            refused.append(f"{jar}: its source is under none of {', '.join(JAR_SOURCE_ROOTS)}; rebuild it with src-to-jar --source-root")
            continue
        try:
            run = src_to_jar(workspace, jar, vanilla_core=core, reference_core=reference, source_root=root.rstrip("/"), extra_classpath=libs, apply=True)
        except (SrcToJarError, OSError, ValueError, BytecodeUnavailable) as exc:
            refused.append(f"{jar}: {exc}")
            continue
        if run.get("installed"):
            built.append(jar)
        else:
            why = run.get("refusals") or [str(e) for e in (run.get("compile") or {}).get("errors", [])[:3]] or [run["status"]]
            refused.append(f"{jar}: " + "; ".join(map(str, why)))
    return {"built": built, "refused": refused}
