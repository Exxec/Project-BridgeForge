"""`bridgeforge obf-relink PATH --old-core OLD --new-core NEW [--apply]`: relink a mod's jars to renamed game internals (100.2).

0.98.5a-RC10 re-obfuscated the game: three archived mods (Wide Horizons, Station Augments, CTB Stellar Convenience Store) call
internals that have other names on RC10, and `target-impact` could only say "hand port". This command maps each obfuscated
class and member a mod's jars use on OLD to its counterpart on NEW by structure (`bytecode/obf_match`; scored on the 0.98a-RC8
-> 0.98.5a-RC9 name table Prepatcher ships), and, with --apply on a workspace, rewrites only the constant-pool names of the
affected classes (`bytecode/obf_rewrite`).

Without --apply it only reads (a Done/ archive, a mod folder or a workspace). With --apply, on `In operation/<Mod>` only:
- a jar is relinked only when its plan is READY (no UNKNOWN or MANUAL problem in any of its classes);
- the rewritten classes go into a copy of the jar with the JDK `jar` tool (never a Python- or .NET-rewritten jar: one
  loaded no class at all in the game, Station Augments 2026-10-11); every other entry must stay byte-identical;
- the copy must pass the checks before it replaces the jar: each planned reference is in the class under its new name and
  not its old one, and `linkage.unresolved_references` against NEW reports nothing for a relinked reference;
- the old jar goes to `scratch/obf-relink-<date>/`, the report to `reports/OBF_RELINK.json` and `.md`.

Every mapping is REVIEW, never SAFE: a renamed internal can mean something else, and compiling or linking is not proof.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path

from .bytecode.java_toolchain import find_jdk
from .bytecode.obf_plan import build_plan, rewrite_plan
from .bytecode.obf_rewrite import Plan, describe, rewrite_class_bytes
from .explain_proofs import record_install
from .paths import done_dir
from .safeio import atomic_write_json, atomic_write_text, verify_written
from .zipsafe import entry_sha256, javap_class_name, read_class

REPORT = "OBF_RELINK"


class ObfRelinkError(ValueError):
    pass


def _inside(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except ValueError:
        return False
    return True


def mod_folder(path: Path) -> tuple[Path, Path | None]:
    """(the mod folder, the workspace or None) for a workspace, a mod folder or a `Done/<Mod>/<Mod>` archive."""
    from .target_impact import _mod_folder

    path = Path(path).expanduser().resolve()
    folder = _mod_folder(path) if path.is_dir() else None
    if folder is None:
        raise ObfRelinkError(f"{path} holds no mod_info.json (itself, working/ or one folder down)")
    return folder, (path if folder == path / "working" else None)


def declared_jars(folder: Path) -> list[Path]:
    from .mod_files import read_mod_info
    from .target_impact import _declared_jars

    return _declared_jars(folder, read_mod_info(folder) or {})


def _check_rewritten(plan: dict, jar_name: str, class_name: str, data: bytes) -> list[str]:
    """Each planned reference of the class under its new name and not its old one; each renamed class gone from it."""
    use = describe(data)
    errors = []
    for p in plan["members"]:
        if (p["jar"], p["class"]) != (jar_name, class_name) or p.get("status") != "REVIEW":
            continue
        old = (p["kind"], p["owner"], p["name"], p["descriptor"])
        new = (p["kind"], p["new_owner"], p["new_name"], p["new_descriptor"])
        if new not in use.refs:
            errors.append(f"{class_name}: {'.'.join(new[1:3])}{new[3]} is not referenced after the rewrite")
        if old != new and old in use.refs:
            errors.append(f"{class_name}: {'.'.join(old[1:3])}{old[3]} is still referenced")
    sites = {(name, descriptor) for _o, _m, name, descriptor, _t in use.dynamic}
    for d in plan.get("dynamic", []):
        if (d["jar"], d["class"]) == (jar_name, class_name) and d["status"] == "REVIEW" \
                and (d["new_name"], d["new_site_descriptor"]) not in sites:
            errors.append(f"{class_name}: the lambda site {d['new_name']}{d['new_site_descriptor']} is missing after the rewrite")
    renamed = {old for old, c in plan["classes"].items() if c["renamed"]}
    images = {c["new"] for c in plan["classes"].values() if c["renamed"]}
    left = sorted((use.classes & renamed) - images)
    if left:
        errors.append(f"{class_name}: still names {', '.join(left)}")
    return errors


def _stage_jar(plan: dict, jar: Path, classes: list[str], stage: Path) -> dict[str, bytes]:
    """Rewrite the jar's classes into `stage` (entry paths); returns {entry: new bytes}."""
    from .bytecode.obf_plan import read_mod_classes

    entries = {use.name: entry for _j, entry, use in read_mod_classes([jar]).copies if use.name in classes}
    written: dict[str, bytes] = {}
    with zipfile.ZipFile(jar) as archive:
        for class_name in classes:
            entry = entries.get(class_name)
            if entry is None or javap_class_name(entry) is None:
                raise ObfRelinkError(f"{jar.name}: class {class_name} has no plain entry name to write")
            data = read_class(archive, entry)
            if data is None:
                raise ObfRelinkError(f"{jar.name}!{entry} is over the class size limit")
            if rewrite_class_bytes(data, Plan({})) != data:  # the pool must re-encode byte for byte before anything is renamed
                raise ObfRelinkError(f"{jar.name}!{entry}: its constant pool does not round-trip; not rewritten")
            new = rewrite_class_bytes(data, rewrite_plan(plan, jar.name, class_name))
            errors = _check_rewritten(plan, jar.name, class_name, new)
            if errors:
                raise ObfRelinkError("; ".join(errors))
            target = (stage / entry).resolve()
            if stage.resolve() not in target.parents:
                raise ObfRelinkError(f"{jar.name}!{entry} would be written outside the stage")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(new)
            written[entry] = new
    return written


def _check_copy(original: Path, copy: Path, written: dict[str, bytes]) -> list[str]:
    """Every original entry kept, each untouched one byte-identical, each rewritten one exactly as staged."""
    errors = []
    with zipfile.ZipFile(original) as before, zipfile.ZipFile(copy) as after:
        names = set(after.namelist())
        for info in before.infolist():
            if info.filename not in names:
                errors.append(f"{info.filename} is missing from the rebuilt jar")
            elif info.filename in written:
                if read_class(after, info.filename) != written[info.filename]:
                    errors.append(f"{info.filename} is not the rewritten class")
            elif entry_sha256(before, info) != entry_sha256(after, info.filename):
                errors.append(f"{info.filename} changed but was not rewritten")
        # `jar uf` adds the directory entries a jar written without them lacks; a directory entry holds nothing.
        extra = sorted(n for n in names - {i.filename for i in before.infolist()} if not n.endswith("/"))
        errors += [f"{name} was added" for name in extra]
    return errors


def _linkage_after(plan: dict, jar: Path, new_core: Path, providers: list[Path]) -> list[str]:
    from .linkage import unresolved_references

    planned = {(p["kind"], p["new_owner"], p["new_name"], p["new_descriptor"]) for p in plan["members"] if p.get("status") == "REVIEW"}
    renamed = {c["new"] for c in plan["classes"].values() if c["renamed"]}
    found = []
    for entry, problems in unresolved_references([jar], new_core, providers).items():
        for p in problems:
            if (p["kind"], p["owner"], p["name"], p["descriptor"]) in planned or p["owner"] in renamed:
                found.append(f"{entry}: {p['kind']} {p['owner']}.{p['name']}{p['descriptor']} does not resolve on the new core")
    return found


def _install(jar: Path, copy: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    kept, n = backup_dir / f"{jar.name}.before", 2
    while kept.exists():
        kept, n = backup_dir / f"{jar.name}.before-{n}", n + 1
    shutil.copy2(jar, kept)
    payload = copy.read_bytes()
    for attempt in range(10):  # an indexer may hold a fresh jar open for a moment (jar_patch, 2026-09-30)
        try:
            os.replace(copy, jar)
            break
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(1)
    verify_written(jar, payload)
    return kept


def relink_jar(plan: dict, row: dict, jar: Path, new_core: Path, providers: list[Path], backup_dir: Path, jdk: Path | None) -> dict:
    """Rewrite, rebuild with the JDK jar tool, check and install one READY jar. Nothing is installed when a check fails."""
    toolchain = find_jdk(jdk)
    if toolchain is None or not toolchain.jar.is_file():
        raise ObfRelinkError("no JDK with a jar tool found (pass --jdk)")
    with tempfile.TemporaryDirectory(prefix="bf-obf-relink-") as scratch:
        stage, copy = Path(scratch) / "stage", Path(scratch) / jar.name
        written = _stage_jar(plan, jar, row["classes_to_rewrite"], stage)
        shutil.copy2(jar, copy)
        done = subprocess.run([str(toolchain.jar), "uf", str(copy), "-C", str(stage), "."], capture_output=True, text=True, check=False)
        if done.returncode:
            raise ObfRelinkError(f"jar tool failed: {(done.stderr or done.stdout).strip()}")
        errors = _check_copy(jar, copy, written) + _linkage_after(plan, copy, new_core, providers)
        if errors:
            return {**row, "installed": False, "errors": errors}
        final = jar.with_name(jar.name + ".obf-relink.tmp")
        shutil.copy2(copy, final)
    kept = _install(jar, final, backup_dir)
    record_install(backup_dir.parent.parent, jar, "obf-relink")  # backup_dir is <workspace>/scratch/obf-relink-<date>
    return {**row, "installed": True, "backup": str(kept), "rewritten_entries": sorted(written)}


def run(path: Path, old_core: Path, new_core: Path, *, apply: bool = False, provider_jars: list[Path] | None = None,
        jdk: Path | None = None) -> dict:
    folder, workspace = mod_folder(path)
    if apply and workspace is None:
        raise ObfRelinkError(f"--apply works on a workspace (In operation/<Mod> with working/), not {path}: "
                             "restore an archive with restore-from-done first")
    if workspace is not None and apply and _inside(workspace, done_dir()):
        raise ObfRelinkError(f"--apply never writes into Done/ ({workspace}): restore-from-done makes a workspace")
    jars = declared_jars(folder)
    if not jars:
        raise ObfRelinkError(f"{folder} declares no jar that exists")
    providers = list(provider_jars or [])
    plan = build_plan(jars, old_core, new_core, providers)
    result = {**plan, "mode": "OBF_RELINK", "path": str(folder), "applied": False}
    if workspace is not None and apply:
        backup_dir = workspace / "scratch" / f"obf-relink-{date.today().isoformat()}"
        rows = []
        try:
            for row in plan["jars"]:
                if row["status"] != "READY":
                    rows.append(row)
                    continue
                try:
                    rows.append(relink_jar(plan, row, Path(row["path"]), new_core, providers, backup_dir, jdk))
                except (ObfRelinkError, OSError, ValueError, zipfile.BadZipFile) as exc:  # the other jars still go on
                    rows.append({**row, "installed": False, "errors": [f"{type(exc).__name__}: {exc}"]})
        finally:  # whatever happened, the report says which jars changed
            done = {row["jar"] for row in rows}
            rows += [{**row, "installed": False, "errors": ["not reached"]} for row in plan["jars"] if row["jar"] not in done]
            result.update({"jars": rows, "applied": True, "changed_jars": [row["jar"] for row in rows if row.get("installed")]})
            atomic_write_json(workspace / "reports" / f"{REPORT}.json", result)
            atomic_write_text(workspace / "reports" / f"{REPORT}.md", render(result))
    return result


def render(result: dict) -> str:
    folder = Path(result["path"])
    lines = [f"# obf-relink: {folder.parent.name if folder.name == 'working' else folder.name}", "",
             f"{result['old_core']} -> {result['new_core']}. Every mapping is REVIEW (structure, not proof); live-test before archiving.", ""]
    if result.get("applied"):
        lines += [f"Jars changed: {', '.join(result.get('changed_jars') or []) or 'none'}.", ""]
    for row in result["jars"]:
        state = "installed" if row.get("installed") else ("NOT installed: " + "; ".join(row["errors"]) if row.get("errors") else row["status"])
        lines.append(f"- {row['jar']}: {row['status']} ({state}); classes {', '.join(row['classes_to_rewrite']) or 'none'}"
                     + (f"; blocked by {', '.join(row['blocked_classes'])}" if row["blocked_classes"] else ""))
    if result.get("unreadable"):  # said, not judged: what such a class names is not known (106.3)
        lines += ["", "## Not read, so not relinked", ""] + [f"- {text}" for text in result["unreadable"]]
    renamed = [(o, c) for o, c in result["classes"].items() if c["renamed"]]
    if renamed:
        lines += ["", "## Classes", ""]
        for old, c in renamed:
            evidence = ", ".join(f"{k} {v}" for k, v in c["evidence"].items())
            lines.append(f"- {old} -> {c['new']} ({evidence})" + ("; the old name now names another class" if c["old_name_now_names_another_class"] else ""))
    members = [p for p in result["members"] if p.get("new_name") and (p["new_name"], p["new_owner"]) != (p["name"], p["owner"])]
    overrides = [o for o in result["overrides"] if o.get("new_name") and o["new_name"] != o["name"]]
    lambdas = [d for d in result.get("dynamic", []) if d.get("new_name") and d["new_name"] != d["name"]]
    if members or overrides or lambdas:
        lines += ["", "## Members", ""]
        lines += [f"- {p['owner']}.{p['name']}{p['descriptor']} -> {p['new_owner']}.{p['new_name']}{p['new_descriptor']} ({p['how']}; "
                  f"in {p['class']})" for p in members]
        lines += [f"- {o['class']} overrides {o['declaring']}.{o['name']}{o['descriptor']}: renamed to {o['new_name']} ({o['how']})"
                  for o in overrides]
        lines += [f"- lambda for {d['interface']}.{d['name']} in {d['class']}: site renamed to {d['new_name']} ({d['how']})" for d in lambdas]
    weak = sorted({f"- {p.get('declaring')}.{p['name']}{p['descriptor']} -> {p.get('new_name')} ({p['how']})"
                   for p in [*result["members"], *result["overrides"]] if "position only" in str(p.get("how"))})
    if weak:
        lines += ["", "## Position-only evidence", "",
                  "These rest on the members' declaration order among identical ones; live-test them first:", ""] + weak
    if result["problems"]:
        lines += ["", "## Not relinked", ""] + [f"- {p['level']} {p['class']}: {p['problem']}" for p in result["problems"]]
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    command = subcommands.add_parser("obf-relink", help="map the obfuscated game classes and members a mod's jars use on OLD_CORE to their renamed "
                                                        "counterparts on NEW_CORE by structure, and with --apply rewrite those names in a "
                                                        "workspace's jars (REVIEW; read-only without --apply)")
    command.add_argument("path", type=Path, help="a workspace (In operation/<Mod>), a mod folder or a Done/ archive (no --apply)")
    command.add_argument("--old-core", type=Path, required=True, help="starsector-core the jars were linked against")
    command.add_argument("--new-core", type=Path, required=True, help="starsector-core to relink to (@target)")
    command.add_argument("--provider-jar", type=Path, action="append", default=[], help="a library jar whose classes are not the game's; repeatable")
    command.add_argument("--apply", action="store_true", help="rewrite READY jars of a workspace (backups in scratch/obf-relink-<date>/)")
    command.add_argument("--jdk", type=Path, help="JDK home whose jar tool rebuilds the jar")
    command.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    try:
        result = run(args.path, args.old_core, args.new_core, apply=args.apply, provider_jars=args.provider_jar, jdk=args.jdk)
    except (ObfRelinkError, FileNotFoundError, zipfile.BadZipFile) as exc:
        print(f"obf-relink: {exc}")
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="" if not args.json else "\n")
    failed = any(row.get("errors") for row in result["jars"]) or any(row["status"] == "REFUSED" for row in result["jars"])
    return 1 if failed else 0
