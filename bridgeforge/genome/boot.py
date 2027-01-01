"""94.G2: the boot halves of a gene's proofs, `gene boot stage` and `gene boot evaluate`.

`gene prove` writes the static halves and two copies under the proof's `work/`: the donor without the gene (`subtraction`) and
the gene alone in a carrier mod (`carrier`). Each copy's boot half is a live run on the test rig. P1's two boots
(P1B-SUB2-20261120, P1B-CAR3-20261122) were staged and read by hand; this is that procedure as a command.

- `stage` copies one half's work copy into a boot queue as a workspace (`<queue>/<proof>-<half>/working`) with a marker,
  `GENE_BOOT_STAGED.json`, naming the proof, the half, the gene identity and the copy's tree hash. The marker is written
  before the copy, so even a copy that failed part-way is never taken for a revival. An older copy is moved to
  `<queue>/_replaced-<date>/`, never deleted. It refuses when the half's static proof did not pass, or the rig lacks a mod the
  gene needs. `probe-group plan --retest` and `install` then stage it as for any mod.
- `evaluate` reads the run back. The run must be bound to the proof: its manifest names the half's mod, staged with exactly the
  bytes of the proof's work copy, and the shared evaluator finds the log is this run's with nothing drifted. The game must
  have read the copy (`Found mod`, and no `Error loading mod`, 93.65), and the window watcher must have watched (its
  `<TESTID>.windows.txt`: a Fatal can be on screen only, P1B-SUB2-20261120). The verdict:
  - carrier: PASS when it loaded, reached the main menu, the probe report passes it, and the log shows no Fatal and no mod
    error. Each id the gene provides is listed as observed by the probe or not;
  - subtraction: PASS (`BOOTED`) when the donor loaded and reached the main menu with no Fatal and no mod error. Owner
    2026-11-20 ("Expected outcome"): when every Fatal and mod error names an id the gene provides, through a dependent the static
    proof recorded whose load condition held in this run, it is `BLOCKED_BY_DEPENDENT` and the gene still passes. Anything else
    fails it.
  What shows nothing either way is UNKNOWN: neither the main menu nor a Fatal (P1B-SUB-20261120 stalled before the game's
  agents started), no dialog log, or another enabled mod that did not load.

  It copies the log, the dialog log and the manifest to `<proof>/boot/<TESTID>/` and writes `<proof>/boot-<half>-<TESTID>.json`
  with the common evidence header (kind `gene-boot`); a failure part-way removes the copies again. The static proofs are not
  changed.

- A carrier's boot also asks whether the gene works in play (94.G6, `expression.py`): `stage` writes the gene's probe checks
  into the workspace, and `evaluate` records what the probe saw as `expression`. It never changes the boot's verdict.

Since 106.3 (review area 5) the static proof holds the hash of the work copy it scanned: `stage` and `evaluate` refuse a copy that
is not that one, because a carrier edited by hand after `gene prove` booted and passed as the proof's own. A proof made before has no
hash; it is still read, and every result says that its work copy was "not recorded". The evidence also names the core and the mods the
run had (`made_against`).

A gene boot run is never recorded or archived: `probe-group record` and `archive` refuse a workspace that carries the marker.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

BOOT_KIND = "gene-boot"
STAGED_MARKER = "GENE_BOOT_STAGED.json"
# The static proof each half boots: a carrier is a gene's (`gene prove`) or a gene set's (`gene prove-set`).
HALVES = {"subtraction": ("subtraction-proof.json",), "carrier": ("isolation-proof.json", "set-isolation-proof.json")}
BLOCKED, BOOTED = "BLOCKED_BY_DEPENDENT", "BOOTED"
MESSAGE_CHARS = 300  # of each Fatal or error line kept in the evidence; lines are judged whole
# A gene's provided kinds and the probe config list that checks that kind (probe_group's group_members); the probe has no
# check of the other kinds, so their ids are never observed.
PROBE_LISTS = {"hull": "hulls", "variant": "variants", "wing": "wings", "faction": "factions", "commodity": "commodities"}
# RC7's launcher logs each mod folder whose mod_info it read: `launcher.ModManager - Found mod: <id> [<path>\mods\<folder>]`
# (P034-TANIA-20261122, P1B-SUB2-20261120, P1B-CAR3-20261122 on Test1, read 2026-11-22). An id may hold spaces.
_FOUND_MOD = re.compile(r"ModManager\s+-\s+Found mod: (?P<id>.+?) \[(?P<path>[^\]]+)\]\s*$")


class BootError(ValueError):
    """The proof, the queue, the rig or the run cannot be used: nothing was written."""


def _read_json(path: Path, what: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BootError(f"cannot read {what} {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BootError(f"{what} {path} is not a JSON object")
    return data


def _proof_parts(proof: Path, half: str) -> tuple[dict, dict, Path]:
    """(gene.json, the half's static proof, the half's work copy) of a proof folder whose static half passed."""
    if half not in HALVES:
        raise BootError(f"unknown half {half!r} (one of {', '.join(HALVES)})")
    proof = Path(proof)
    gene = _read_json(proof / "gene.json", "the gene manifest")
    static_path = next((proof / name for name in HALVES[half] if (proof / name).is_file()), proof / HALVES[half][0])
    static = _read_json(static_path, f"the {half} proof")
    work = proof / "work" / half
    if not (work / "mod_info.json").is_file():
        raise BootError(f"{work} holds no mod_info.json: not a proof's work copy")
    if (static.get("gene") or {}).get("identity") != gene.get("identity"):
        raise BootError(f"{static_path} is about another gene than {proof / 'gene.json'}")
    if static.get("verdict") != "PASS":
        raise BootError(f"the {half} proof's static half reads {static.get('verdict')!r}, not PASS: there is nothing to boot")
    return gene, static, work


def _mod_id(folder: Path) -> str:
    from bridgeforge.mod_files import read_mod_info

    info = read_mod_info(folder) or {}
    if not isinstance(info.get("id"), str) or not info["id"]:
        raise BootError(f"{folder / 'mod_info.json'} names no mod id")
    return info["id"]


def _rig_mod_ids(rig: Path) -> set[str]:
    from bridgeforge.mod_files import read_mod_info

    mods = Path(rig) / "mods"
    if not mods.is_dir():
        raise BootError(f"{rig} has no mods folder: not a test rig")
    ids = set()
    for folder in sorted(mods.iterdir()):
        info = read_mod_info(folder) if folder.is_dir() else None
        if isinstance(info, dict) and isinstance(info.get("id"), str):
            ids.add(info["id"])
    return ids


def _checks_of(proof: Path, gene: dict) -> tuple[list[dict], list[str]]:
    """What the game must show: of a gene, from its manifest; of a composition (94.G7), what its record says the design promises."""
    from .compose import RECORD
    from .expression import checks

    if (Path(proof) / RECORD).is_file():
        record = _read_json(Path(proof) / RECORD, "the composition record")
        return list(record.get("expression_checks") or []), list(record.get("expression_unchecked") or [])
    return checks(gene)


def _composition(proof: Path, work: Path) -> dict | None:
    """The record when the proof is a composition's; BootError when its mod is not the one composed and checked."""
    from .compose import RECORD, tree_identity

    if not (Path(proof) / RECORD).is_file():
        return None
    record = _read_json(Path(proof) / RECORD, "the composition record")
    if tree_identity(work) != record.get("tree"):
        raise BootError(f"{work} changed since it was composed; compose it again")
    return record


def _work_copy(static: dict, work: Path, composition: dict | None) -> str:
    """How the work copy compares with the one the static half scanned; BootError when it is another one."""
    from .isolation import NOT_RECORDED
    from .proof import ProofError, work_tree

    if composition is not None:  # `_composition` compared every file with its record
        return "the composed one"
    if not static.get("work_tree_sha256"):
        return f"{NOT_RECORDED} in the static proof (made before 106.3), so nothing shows it is the copy that was scanned"
    try:
        now = work_tree(work)
    except ProofError as exc:
        raise BootError(str(exc)) from exc
    if now != static["work_tree_sha256"]:
        raise BootError(f"{work} is not the copy the static half scanned: it changed since; run the proof again into a new folder")
    return "the one the static half scanned"


def _static_words(proof: Path, half: str, gene: dict, static: dict, composition: dict | None) -> str:
    """The static half's verdict in its own words: a carrier known to lack a part never reads as a plain PASS."""
    from .isolation import stated_of, undecided_words

    if half == "subtraction" or composition is not None:
        return f"{static.get('verdict')}{undecided_words(static)}"
    carried = [_read_json(path, "a carried gene") for path in sorted((Path(proof) / "closure").glob("*.json"))]
    return stated_of(static, carried or [gene])


def _needed_mods(gene: dict, composition: dict | None, half: str, work: Path) -> list[str]:
    """The mods the copy needs: the gene's own, and what a carrier's mod_info.json declares (a library that holds a part of it)."""
    from bridgeforge.bytecode.java_toolchain import declared_dependencies

    own = (composition or {}).get("needs_mods") or (gene.get("needs") or {}).get("mods") or []
    return sorted({*own, *(declared_dependencies(work) if half == "carrier" else [])})


def _run_against(manifest: dict, mod_id: str, needed: list[str]) -> dict:
    """What the run had: the core the rig linked to at launch, the needed mods as staged, and apart from them every other enabled mod
    (the probe, say): a change there does not make the evidence old."""
    from .made_against import core_record

    core = Path(str(manifest.get("rig_core") or ""))
    held = core_record(core) if core.is_dir() and core.is_absolute() else {"core_build": None, "core_sha256": None, "rig_core": str(manifest.get("rig_core") or "")}
    others = [{"id": e.get("id"), "version": e.get("version"), "sha256": e.get("staged_sha256")}
              for e in manifest.get("enabled") or [] if e.get("id") != mod_id]
    return {**held, "providers": [mod for mod in others if mod["id"] in needed], "other_mods": [mod for mod in others if mod["id"] not in needed],
            "providers_not_given": sorted(set(needed) - {mod["id"] for mod in others})}


def _cores_words(static: dict, run: dict) -> str:
    """Whether the static half and the run were about the same game."""
    from .made_against import ONLY_SOURCES, core_difference, in_words

    made = static.get("made_against")
    if run["core_sha256"] is None:
        return f"static half: {in_words(made)}; the run's core cannot be read here ({run['rig_core'] or 'not recorded'}), so the two were not compared"
    if not isinstance(made, dict):
        return f"static half: {in_words(made)}; the run had core {run['core_build']}"
    build = made.get("core_build")
    if build != run["core_build"]:
        return f"NOTE: the static half was made against core {build}, the run had another core, {run['core_build']}"
    differs = core_difference(made, run)
    if differs in (None, ONLY_SOURCES):
        return f"static half and run had the same core, {build}" + (f" ({differs})" if differs else "")
    return f"NOTE: the static half and the run both had core {build}, but not the same one: {differs}"


def stage(proof: Path, half: str, queue: Path, rig: Path, *, today: str | None = None) -> dict:
    """Copy the proof's `half` work copy into `queue` as a boot workspace with its marker. Raises BootError."""
    from bridgeforge.archive import ArchiveError, _move_aside
    from bridgeforge.probe.probe_expectations import EXPECTATIONS_FILE
    from bridgeforge.run_manifest import ManifestError, _tree_hash
    from bridgeforge.safeio import atomic_write_json

    proof = Path(proof).resolve()
    gene, static, work = _proof_parts(proof, half)
    mod_id = _mod_id(work)
    composition = _composition(proof, work) if half == "carrier" else None
    said = {"static": _static_words(proof, half, gene, static, composition), "work_copy": _work_copy(static, work, composition)}
    missing = sorted(set(_needed_mods(gene, composition, half, work)) - _rig_mod_ids(rig))
    if missing:
        raise BootError(f"the rig {rig} lacks mod(s) the gene needs: {', '.join(missing)}")
    try:
        tree = _tree_hash(work)
    except ManifestError as exc:
        raise BootError(str(exc)) from exc
    queue = Path(queue)
    queue.mkdir(parents=True, exist_ok=True)
    workspace = queue / f"{proof.name}-{half}"
    replaced = None
    if workspace.exists():
        try:
            replaced = _move_aside(workspace, queue, today or date.today().isoformat())
        except (ArchiveError, OSError) as exc:
            raise BootError(f"cannot move the older {workspace} aside: {exc}") from exc
    marker = {"schema_version": 1, "mode": "GENE_BOOT_STAGED", "proof": str(proof), "half": half, "mod_id": mod_id,
              "gene": {"identity": gene["identity"], "schema_version": gene.get("schema_version")}, "tree_sha256": tree, **said,
              "staged_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    workspace.mkdir()
    atomic_write_json(workspace / STAGED_MARKER, marker, indent=2)  # first: a copy that fails part-way is still marked
    gene_checks, unchecked = _checks_of(proof, gene) if half == "carrier" else ([], [])
    if gene_checks:
        atomic_write_json(workspace / EXPECTATIONS_FILE, {"gene_checks": gene_checks}, indent=2)
    shutil.copytree(work, workspace / "working")
    return {**marker, "workspace": str(workspace), "replaced": str(replaced) if replaced else None,
            "gene_checks": [check["ref"] for check in gene_checks], "unchecked": unchecked}


def staged_boot_workspaces(workspaces: list[Path]) -> list[Path]:
    """The workspaces among `workspaces` that `stage` made: their runs are evaluated, never recorded."""
    return [Path(w) for w in workspaces if w is not None and (Path(w) / STAGED_MARKER).is_file()]


def _binding(rig: Path, test_id: str, mod_id: str, work: Path) -> tuple[dict, dict, list[str]]:
    """(manifest, the staged entry, problems): is the run bound to this work copy?"""
    from bridgeforge.run_manifest import ManifestError, _tree_hash, evaluate_run, read_manifest

    try:
        manifest = read_manifest(rig, test_id)
    except ManifestError as exc:
        raise BootError(f"run {test_id} is not bound to anything: {exc}") from exc
    entry = next((e for e in manifest.get("enabled") or [] if e.get("id") == mod_id), None)
    if entry is None or mod_id not in (manifest.get("targets") or {}):
        raise BootError(f"run {test_id} did not test {mod_id}: its manifest names no such target")
    problems = []
    if entry["staged_sha256"] != _tree_hash(work):
        problems.append(f"the rig's {entry['folder']} was not the proof's work copy when the run was prepared")
    # The milestones are this module's own judgement per half (a subtraction boot may stop at a Fatal by design), so the shared
    # evaluator is asked only whether the log is this run's and nothing staged drifted.
    evidence = evaluate_run(rig, {**manifest, "expected_milestones": []}, rig / "logs" / f"{test_id}.stdout.log", mods_dir=rig / "mods")
    problems += evidence["problems"]
    problems += [f"{mod_id}: {p}" for p in (evidence["members"].get(mod_id) or {}).get("problems", [])]
    return manifest, entry, problems


def _condition_held(loaded: str, enabled: set[str]) -> bool:
    """Did a dependent's load condition hold in a probe boot? `always` does; `with A, B` when one of them was enabled; a
    mission's (`on mission start`) never does, the probe starts its own; `unknown` never does."""
    from .dependents import ALWAYS

    if loaded == ALWAYS:
        return True
    if loaded.startswith("with "):
        return any(mod.strip() in enabled for mod in loaded[len("with "):].split(","))
    return False


def _explained(lines: list[str], dependents: list[dict], enabled: set[str], provides: list[str]) -> tuple[list[dict], list[str]]:
    """([{line, dependents}], unexplained lines): a line is explained by the recorded dependents whose target is an id the
    gene provides, named in the line as a whole token, and whose load condition held."""
    from .dependents import _named

    usable = [d for d in dependents if d.get("to") in provides and _condition_held(str(d.get("loaded", "")), enabled)]
    explained, unexplained = [], []
    for line in lines:
        by = [f"{d['from']} -> {d['to']}" for d in usable if _named(line, str(d["to"]).split(":", 1)[-1])]
        if by:
            explained.append({"line": line[:MESSAGE_CHARS], "dependents": by})
        else:
            unexplained.append(line)
    return explained, unexplained


def _observed(gene: dict, member: dict | None, config_lists: dict, content_ran: bool) -> dict[str, str]:
    """{provided ref: OBSERVED | NOT_OBSERVED}: observed when the probe's content check ran, its list for the id's kind held
    the id, and no FAIL named it. P2B-CAR-20261122 stalled at load, yet its evidence listed ten variants OBSERVED: the
    probe never ran, so its lists showed nothing (advisor review 2026-11-23)."""
    failed = {entry.split("|", 2)[1].split(":", 1)[-1] for entry in (member or {}).get("failures", []) if entry.count("|") >= 2}
    result = {}
    for ref in gene.get("provides") or []:
        kind, _, ident = ref.partition(":")
        checked = content_ran and ident in (config_lists.get(PROBE_LISTS.get(kind, ""), []) or [])
        result[ref] = "OBSERVED" if checked and ident not in failed else "NOT_OBSERVED"
    return result


def _found(text: str, folder: str, mod_id: str) -> bool:
    """Did the launcher read this mod's folder (`Found mod: <id> [..\\mods\\<folder>]`)?"""
    for line in text.splitlines():
        match = _FOUND_MOD.search(line)
        if match and match["id"] == mod_id and re.split(r"[\\/]", match["path"].rstrip("\\/"))[-1].lower() == folder.lower():
            return True
    return False


def _log_facts(rig: Path, log: Path, folder: str, mod_id: str) -> dict:
    from bridgeforge.log_triage import triage_log
    from bridgeforge.probe.probe_record import _enabled_mod_ids, mod_load_failures

    triage = triage_log(log, mods_dir=rig / "mods")
    text = log.read_text(encoding="utf-8", errors="replace")
    failures = mod_load_failures(text, rig / "mods")  # of enabled mods only
    own = [f for f in failures if f["folder"].lower() == folder.lower() or f["mod_id"] == mod_id]
    return {"main_menu": bool(triage["milestones"]["main_menu_reached"]), "found": _found(text, folder, mod_id),
            "load_failures": own, "other_load_failures": [f for f in failures if f not in own],
            "dialogs_watched": log.with_name(log.name.replace(".stdout.log", ".windows.txt")).is_file(),
            "fatal": [str(e.get("message", "")) for e in triage["fatal"]],
            "mod_errors": [str(e.get("message", "")) for e in triage["mod_errors"]],
            # errors triage attributes to no mod (vanilla, libraries): reported, not judged, as `probe-group report` does
            "other_errors": triage["counts"]["OTHER"], "enabled": _enabled_mod_ids(rig / "mods") or set()}


def _not_loaded(facts: dict, what: str) -> tuple[str, str, str] | None:
    """The verdict when the game did not read the copy, or the run shows nothing either way; None when it loaded."""
    if facts["load_failures"]:
        return "FAIL", "NOT_LOADED", f"the game did not load the {what} (93.65)"
    if not facts["found"]:
        if facts["main_menu"] or facts["fatal"]:
            return "FAIL", "NOT_LOADED", f"the launcher never logged `Found mod` for the {what}"
        return "UNKNOWN", "NO_MAIN_MENU", "the log shows neither the main menu nor a Fatal"
    return None


def _other_not_loaded(facts: dict) -> tuple[str, str, str]:
    """A run without a mod that should have been there shows nothing for either copy (106.3: the carrier's passed)."""
    folders = ", ".join(f["folder"] for f in facts["other_load_failures"])
    return "UNKNOWN", "OTHER_NOT_LOADED", f"another enabled mod did not load ({folders})"


def _judge_subtraction(facts: dict, static: dict, provides: list[str]) -> dict:
    lines = facts["fatal"] + facts["mod_errors"]
    explained, unexplained = _explained(lines, static.get("dependents") or [], facts["enabled"], provides)
    outcome = _not_loaded(facts, "subtracted donor")
    if outcome and outcome[0] == "FAIL":
        verdict, boot, why = outcome
    elif unexplained:
        verdict, boot, why = "FAIL", "FAILED", f"{len(unexplained)} Fatal or error line(s) name no recorded dependent"
    elif outcome:
        verdict, boot, why = outcome
    elif facts["other_load_failures"]:
        verdict, boot, why = _other_not_loaded(facts)
    elif not facts["dialogs_watched"]:
        verdict, boot, why = "UNKNOWN", "NO_DIALOG_LOG", "no dialog log: an on-screen Fatal would not have been seen"
    elif lines:
        verdict, boot, why = "PASS", BLOCKED, "every Fatal and error names a dependent the static proof recorded (owner 2026-11-20)"
    elif not facts["main_menu"]:
        verdict, boot, why = "UNKNOWN", "NO_MAIN_MENU", "the log shows neither the main menu nor a Fatal"
    else:
        verdict, boot, why = "PASS", BOOTED, "the donor without the gene reached the main menu with no Fatal and no mod error"
    return {"verdict": verdict, "boot_verdict": boot, "why": why, "explained": explained,
            "unexplained": [line[:MESSAGE_CHARS] for line in unexplained]}


def _judge_carrier(facts: dict, member: dict | None) -> dict:
    member_verdict = (member or {}).get("verdict", "NOT_IN_REPORT")
    outcome = _not_loaded(facts, "carrier")
    if outcome and outcome[0] == "FAIL":
        verdict, boot, why = outcome
    elif facts["fatal"] or facts["mod_errors"]:
        verdict, boot, why = "FAIL", "FAILED", f"{len(facts['fatal'])} Fatal and {len(facts['mod_errors'])} mod error line(s)"
    elif outcome:
        verdict, boot, why = outcome
    elif facts["other_load_failures"]:
        verdict, boot, why = _other_not_loaded(facts)
    elif not facts["main_menu"]:
        verdict, boot, why = "UNKNOWN", "NO_MAIN_MENU", "the log shows neither the main menu nor a Fatal"
    elif not facts["dialogs_watched"]:
        verdict, boot, why = "UNKNOWN", "NO_DIALOG_LOG", "no dialog log: an on-screen Fatal would not have been seen"
    elif member_verdict != "PASS":
        verdict, boot, why = "FAIL", "FAILED", f"the probe report reads {member_verdict} for the carrier"
    else:
        verdict, boot, why = "PASS", BOOTED, "the carrier loaded, the probe passed it, and the log shows no Fatal and no mod error"
    return {"verdict": verdict, "boot_verdict": boot, "why": why, "member_verdict": member_verdict}


def _copy_run_files(rig: Path, test_id: str, target: Path) -> list[tuple[str, str]]:
    """Copy the run's log, dialog log and manifest into the proof; the evidence header's inputs, relative to the proof."""
    from bridgeforge.run_manifest import manifest_path

    target.mkdir(parents=True)
    logs = rig / "logs"
    inputs = []
    for role, source in (("boot-log", logs / f"{test_id}.stdout.log"), ("boot-dialogs", logs / f"{test_id}.windows.txt"),
                         ("boot-manifest", manifest_path(rig, test_id))):
        if source.is_file():
            shutil.copy2(source, target / source.name)
            inputs.append((role, f"boot/{test_id}/{source.name}"))
    return inputs


def _judge(proof: Path, half: str, gene: dict, static: dict, facts: dict, rig: Path, log: Path, mod_id: str) -> dict:
    from bridgeforge.probe.probe_record import group_report
    from bridgeforge.run_manifest import CONFIG_RELATIVE

    from .expression import OBSERVED, judge

    if half == "subtraction":
        return _judge_subtraction(facts, static, list(gene.get("provides") or []))
    config_path = rig / CONFIG_RELATIVE
    config = _read_json(config_path, "the probe config") if config_path.is_file() else {}
    report = group_report(log, config, mods_dir=rig / "mods")
    member = report["members"].get(mod_id)
    lists = (config.get("group_members") or {}).get(mod_id) or {}
    provided = _observed(gene, member, lists, bool(report.get("content_ids_ran")))
    expression = judge(log, *_checks_of(proof, gene), config.get("gene_checks") or [])
    provided.update({ref: OBSERVED for ref, seen in expression["checks"].items() if seen["status"] == OBSERVED and ref in provided})
    return {**_judge_carrier(facts, member), "provided": provided, "expression": expression,
            "gene_checks": config.get("gene_checks") or []}  # as launched with: `_binding` checked the config is that one


def evaluate(proof: Path, half: str, rig: Path, test_id: str) -> dict:
    """Read the boot run `test_id` of the proof's `half` and write its evidence into the proof. Raises BootError, writing nothing,
    when the run is not bound to the proof's work copy or was evaluated before."""
    from bridgeforge.run_manifest import check_run_id
    from bridgeforge.safeio import atomic_write_json, safe_rmtree

    from .evidence import header

    proof, rig = Path(proof).resolve(), Path(rig).resolve()
    check_run_id(test_id)
    gene, static, work = _proof_parts(proof, half)
    out, copies = proof / f"boot-{half}-{test_id}.json", proof / "boot" / test_id
    if out.exists() or copies.exists():
        raise BootError(f"run {test_id} was evaluated for this proof before ({out.name}); a new run needs a new id")
    mod_id = _mod_id(work)
    composition = _composition(proof, work) if half == "carrier" else None
    said = {"static": _static_words(proof, half, gene, static, composition), "work_copy": _work_copy(static, work, composition)}
    manifest, entry, problems = _binding(rig, test_id, mod_id, work)
    if problems:
        raise BootError(f"run {test_id} is not bound to the proof's {half} copy: " + "; ".join(problems[:5]))
    # Bound means nothing drifted since launch: the manifest pins the enabled list and the probe config (runtime_hashes), so the
    # rig's are this run's own. P1B-CAR3-20261122 could not be judged after RevenantLib's test replaced _rig-genes' config.
    log = rig / "logs" / f"{test_id}.stdout.log"
    facts = _log_facts(rig, log, entry["folder"], mod_id)
    judged = _judge(proof, half, gene, static, facts, rig, log, mod_id)
    try:
        against = _run_against(manifest, mod_id, _needed_mods(gene, composition, half, work))
        words = {**said, "cores": _cores_words(static, against), "made_against": against}
        made = header(BOOT_KIND, gene, root=proof, inputs=_copy_run_files(rig, test_id, copies), verdict=judged["verdict"])
        record = {**made, "half": "boot", "boot_half": half, "test_id": test_id, "mod_id": mod_id,
                  **({"composition": composition["design"]["id"]} if composition else {}),
                  "manifest_id": manifest["manifest_id"], "staged_sha256": entry["staged_sha256"], **words,
                  **{k: v for k, v in judged.items() if k != "verdict"},
                  **{k: facts[k] for k in ("main_menu", "found", "dialogs_watched", "load_failures", "other_load_failures", "other_errors")},
                  "fatal": [m[:MESSAGE_CHARS] for m in facts["fatal"]], "mod_errors": [m[:MESSAGE_CHARS] for m in facts["mod_errors"]]}
        atomic_write_json(out, record, indent=2)
    except (OSError, ValueError) as exc:
        safe_rmtree(copies, [proof / "boot"])  # this call's own copies, so the run can be evaluated again
        raise BootError(f"could not write the evidence of run {test_id}: {exc}") from exc
    return {**record, "written": str(out)}
