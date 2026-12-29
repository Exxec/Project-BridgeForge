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
    from bridgeforge.mod_files import jar_entries

    built = []
    for jar_rel in [j for j in jar_entries(_info(working)) if (working / j).is_file()]:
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


def rebuild_after_fix(workspace: Path, packet: dict, changed: list[str], *, reference_core: Path | None = None,
                      libs: list[Path] | None = None) -> dict | None:
    """After a verified agent fix was copied into `working/`: rebuild each jar its sources are compiled into (ROADMAP-3 93.15), or None
    when no jar holds them. {"built": [jars], "classes": [what went in], "refused": [why]}. The fix used to wait in the source, and the
    game ran the old class, until a later revive was approved to rebuild it.

    Only this packet's sources are built, and a class may lose only the fields this packet lists: nobody approved the rest. Else
    `src_to_jar` decides as ever: the author's source must reproduce the shipped class with the core the mod was made for. Whatever goes
    wrong is a refusal, never an exception: the source is changed already, and the run must record that."""
    backed = {source: jars for source, jars in (packet.get("jar_sources") or {}).items() if source in changed}
    if not backed:
        return None
    result: dict[str, list[str]] = {"built": [], "classes": [], "refused": []}
    by_jar: dict[str, list[str]] = {}
    for source, jars in backed.items():
        for jar in jars:
            by_jar.setdefault(jar, []).append(source)
    for jar, sources in sorted(by_jar.items()):
        try:
            classes = _rebuild_one(Path(workspace), packet, jar, sources, reference_core, libs)
        except Exception as exc:  # noqa: BLE001 - a damaged jar or tool: said in the result, as the docstring promises
            result["refused"].append(f"{jar}: {type(exc).__name__}: {exc}" if not isinstance(exc, _Refused) else f"{jar}: {exc}")
        else:
            result["built"].append(jar)
            result["classes"] += classes
    return result


class _Refused(Exception):
    """Why one jar was not rebuilt."""


def _source_root(working: Path, source: str) -> str:
    """The folder a source's package path starts in: `src` for `src/a/b/C.java` of package a.b."""
    from .jar_backed import class_entry

    path, entry = Path(source), class_entry(working / source)
    root = path.parents[entry.count("/")] if len(path.parents) > entry.count("/") else None
    if root is None or (root / f"{entry}.java").as_posix() != path.as_posix():
        raise _Refused(f"{source} does not lie in its package's folder; rebuild it by hand")
    if root == Path("."):
        raise _Refused(f"{source} is a loose script whose class the jar holds too, and the game takes the jar's; decide which one the mod needs")
    return root.as_posix()


def _patched_apart(workspace: Path, jar: str, source: str) -> bool:
    """Was the class in the working jar changed without its source (a translated string, a relink)? A rebuild would undo that."""
    import zipfile

    from .bytecode.src_to_jar import class_sha, original_root, read_ledger
    from .jar_backed import class_entry
    from .linkage import _class_names
    from .zipsafe import read_class

    original, entry = original_root(workspace), class_entry(workspace / "working" / source)
    if original is None or not (original / jar).is_file():
        return False
    if source in read_ledger(workspace / "working"):  # built since: only an edit of the class after that build would be lost
        then = {key.rpartition("|")[0]: sha for key, sha in read_ledger(workspace / "working", "classes").items() if key.endswith(f"|{source}")}
        built = then.get(Path(jar).as_posix())
        if built is not None:
            return class_sha(workspace / "working" / jar, entry) != built
        if not then:  # a ledger from before 104.61 does not say
            return False  # and when only another jar was built, this one is compared with the original as before
    if not all(entry in _class_names(path) for path in (original / jar, workspace / "working" / jar)):
        return False
    with zipfile.ZipFile(original / jar) as before, zipfile.ZipFile(workspace / "working" / jar) as now:
        return read_class(before, f"{entry}.class") != read_class(now, f"{entry}.class")


def _rebuild_one(workspace: Path, packet: dict, jar: str, sources: list[str], reference_core: Path | None, libs: list[Path] | None) -> list[str]:
    """The classes put into `jar`. Raises _Refused."""
    from .bytecode.src_to_jar import src_to_jar
    from .jar_backed import movable_fields
    from .mod_files import read_mod_info
    from .revive_version import _resolve_reference_core
    from .scan.scan_jarchecks import other_mod_jars

    working = workspace / "working"
    if not packet.get("vanilla_core"):
        raise _Refused("no target core in the packet: run revive with --vanilla-core, then src-to-jar")
    core = Path(packet["vanilla_core"])
    recorded = packet.get("reference_core")
    reference = Path(reference_core) if reference_core else Path(recorded) if recorded else _resolve_reference_core(workspace, core)
    if reference is None:
        raise _Refused("the game version the mod was made for is not known: give --reference-core CORE here, or run "
                       f'`bridgeforge src-to-jar "{workspace}" --jar {jar} --vanilla-core "{core}" --reference-core CORE --apply`')
    apart = [source for source in sources if _patched_apart(workspace, jar, source)]
    if apart:
        raise _Refused(f"the class of {', '.join(apart)} was changed in the jar without its source (a translation or a relink), and a rebuild would undo that")
    libraries = [*(libs or [Path(p) for p in packet.get("libs") or []]), *other_mod_jars(working, (read_mod_info(working) or {}).get("id"), reference, None)]
    classes: list[str] = []
    for root in sorted({_source_root(working, source) for source in sources}):
        run = src_to_jar(workspace, jar, vanilla_core=core, reference_core=reference, source_root=root, extra_classpath=libraries, apply=True,
                         only=[source.removeprefix(f"{root}/") for source in sources if source.startswith(f"{root}/")], movable=movable_fields(packet))
        if not run.get("installed"):
            raise _Refused("; ".join(map(str, run.get("refusals") or [str(e) for e in (run.get("compile") or {}).get("errors", [])[:3]] or [run["status"]])))
        classes += run["classes"]
    return classes
