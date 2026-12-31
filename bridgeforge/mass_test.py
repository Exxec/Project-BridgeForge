"""Mass-test many mods across the Java/launcher environments (ROADMAP item 62).

`java-matrix run` boots one mod set through every variant. This walks a whole archive (`Done/`) one mod at a
time, each with its declared dependencies and nothing else, through the same variants, and reports which mods
behave differently by environment. The interesting result is not "mod X fails" (it fails everywhere: that is
the mod) but "mod X passes on vanilla Java 25 and fails with Fast Rendering or Java 28" (the environment).

Cost control, because a boot is minutes and the archive is hundreds of mods:
- `screen` boots only the baseline (direct, lowest Java) and the stress variant (Fast Rendering on the highest
  Java) first. Both pass -> SCREEN_PASS; only a mismatch or a failure boots the remaining variants.
- `skip_baseline_validated` does not re-boot the baseline for a mod whose ARCHIVE_NOTE says LIVE_VALIDATED
  (it already passed there), so only the new environments cost time.
- the ledger (java_matrix) reuses recorded all-passes, and a checkpoint resumes an interrupted run.

Needs the game install and a rig, so a live run is local-only (docs/LOCAL_HANDOFF.md).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from bridgeforge.bytecode import java_matrix
from .boot_test import LAUNCH_NO_PROCESS
from .file_hash import tree_state
from .game_version import core_game_version
from .mod_info_version import version_text
from .progress import Checkpoint, report
from bridgeforge.mod_files import read_mod_info

# Folders inside a Done/<Mod>/ archive that hold other copies of the mod, never the shipped one.
NON_SHIPPED = {"original", "alt-original-descriptions", "workspace", "checkpoints", "reports", "scratch", "working"}
STATUS_RE = re.compile(r"Revival report status:\s*\*\*(\w+)\*\*")


def _mod_info(folder: Path) -> dict | None:
    info = read_mod_info(folder)
    return info if info is not None and isinstance(info.get("id"), str) else None


def _dep_ids(info: dict) -> list[str]:
    deps = info.get("dependencies")
    return [d["id"] for d in deps if isinstance(d, dict) and isinstance(d.get("id"), str)] if isinstance(deps, list) else []


def collect_targets(done_dir: Path, only: list[str] | None = None) -> list[dict]:
    return survey(done_dir, only)[0]


def survey(done_dir: Path, only: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """(targets, left out). One target per `Done/<Name>/` archive: the shipped mod folder (Done/<Name>/ itself for a flat archive, as
    `done_audit.archived_root` reads it), its id, version, status and dependencies. Left out: {name, reason} of every archive or part of
    one this does not test (106.3: 188 flat archives were passed over without a word)."""
    targets: list[dict] = []
    archives = sorted(p for p in Path(done_dir).iterdir() if p.is_dir())
    wanted, present = {name.casefold() for name in only or []}, {p.name.casefold() for p in archives}
    left_out = [{"name": name, "reason": "a folder of set-aside archives, not a mod" if name.casefold() in present else "no such archive"}
                for name in only or [] if name.casefold() not in present or name.startswith("_")]
    for archive in archives:
        if wanted and archive.name.casefold() not in wanted:
            continue
        if archive.name.startswith("_"):
            # Done/_previous, _replaced-<date> and _wrong-archive-<date> hold set-aside archives, not a mod: the first mass run
            # (2026-10-11) "passed" `_previous` as a mod because one of its children carries a mod_info.json.
            continue
        shipped = [c for c in sorted(archive.iterdir()) if c.is_dir() and c.name not in NON_SHIPPED and (c / "mod_info.json").is_file()]
        if (archive / "mod_info.json").is_file():
            shipped.insert(0, archive)  # the mod itself; a mod folder inside it is an extra it carries
        if not shipped:
            left_out.append({"name": archive.name, "reason": "no mod_info.json"})
            continue
        info = _mod_info(shipped[0])
        if info is None:
            left_out.append({"name": archive.name, "reason": "mod_info.json is unreadable or names no id"})
            continue
        if len(shipped) > 1:
            left_out.append({"name": archive.name, "reason": f"several mod folders: only {shipped[0].name} is tested, not {', '.join(p.name for p in shipped[1:])}"})
        note = archive / "ARCHIVE_NOTE.md"
        match = STATUS_RE.search(note.read_text(encoding="utf-8", errors="replace")) if note.is_file() else None
        total_conversion = str(info.get("totalConversion", "")).strip().lower() == "true"
        replaces = bool(info.get("replace"))
        targets.append({"name": archive.name, "id": info["id"], "version": version_text(info.get("version")), "folder": str(shipped[0]), "status": match.group(1) if match else None, "dependencies": _dep_ids(info), "bundleable": not (total_conversion or replaces)})
    return targets, left_out


def index_providers(roots: list[Path]) -> dict[str, Path]:
    """id -> mod folder for every mod found directly under each root (first root wins)."""
    found: dict[str, Path] = {}
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for child in sorted(p for p in root.iterdir() if p.is_dir()):
            info = _mod_info(child) if (child / "mod_info.json").is_file() else None
            if info is not None:
                found.setdefault(info["id"], child)
    return found


def resolve_needs(target: dict, providers: dict[str, Path]) -> dict:
    """The target plus the transitive closure of its dependencies. `missing` lists ids no provider supplies."""
    folders: dict[str, Path] = {target["id"]: Path(target["folder"])}
    missing: list[str] = []
    queue = list(target["dependencies"])
    while queue:
        dep = queue.pop(0)
        if dep in folders or dep in missing:
            continue
        folder = providers.get(dep)
        if folder is None:
            missing.append(dep)
            continue
        folders[dep] = folder
        info = _mod_info(folder)
        queue += _dep_ids(info) if info else []
    return {"ids": sorted(folders), "folders": [folders[i] for i in sorted(folders)], "missing": sorted(missing)}


def pick_screen_variants(variants: list[dict]) -> tuple[dict, dict]:
    """(baseline, stress): direct launcher on the lowest Java, Fast Rendering on the highest Java."""
    direct = [v for v in variants if v["launcher"] == "direct"] or variants
    fr = [v for v in variants if v["launcher"] in ("fr", "miko", "miko-noprep")] or variants
    return min(direct, key=lambda v: v["major"]), max(fr, key=lambda v: v["major"])


NEVER_STARTED = ("REFUSED", LAUNCH_NO_PROCESS)  # no game ran, so such a boot says nothing about the mod
UNTESTED = ("REFUSED", "NOT_RUN")


def _never_started(variant: dict) -> bool:
    return bool(variant["statuses"]) and all(status in NEVER_STARTED for status in variant["statuses"])


def _rate(variant: dict) -> float | None:
    """The pass rate over the boots in which a game ran."""
    ran = [status for status in variant["statuses"] if status not in NEVER_STARTED]
    if len(ran) == len(variant["statuses"]):
        return variant["pass_rate"]
    return sum(status == "PASS" for status in ran) / len(ran) if ran else None


def classify(matrix: list[dict]) -> str:
    """ALL_PASS | ALL_FAIL | ENVIRONMENT_SENSITIVE | FLAKY, from per-variant pass rates (assumed passes count). A variant that failed decides
    first; with none, REFUSED or NOT_RUN when a variant that should have booted did not. A KNOWN_FAIL variant has no vote, as in
    `java_matrix._verdict`: it is the launcher that is known to fail there, whatever the mod."""
    matrix = [m for m in matrix if m["statuses"] != ["KNOWN_FAIL"]]
    rates = [rate for m in matrix if (rate := _rate(m)) is not None]
    if all(r == 1.0 for r in rates):
        if len(rates) == len(matrix) and rates:
            return "ALL_PASS"
        return "REFUSED" if any(_never_started(m) for m in matrix) else "NOT_RUN"
    if all(r == 0.0 for r in rates):
        return "ALL_FAIL"
    if any(0.0 < r < 1.0 for r in rates):
        return "FLAKY"
    return "ENVIRONMENT_SENSITIVE"


DEFAULT_BUNDLE_HEAP_GB = 5  # a bundle loads several mods at once


def plan_bundles(targets: list[dict], size: int) -> list[list[dict]]:
    """Greedy groups of up to `size` mods booted together. A total conversion or a mod that replaces core files
    never shares a boot (it changes what every other mod sees, so a failure could not be placed); everything
    else may. size 1 means no bundling."""
    if size <= 1:
        return [[t] for t in targets]
    groups: list[list[dict]] = []
    current: list[dict] = []
    for target in targets:
        if not target.get("bundleable", True):
            groups.append([target])
            continue
        current.append(target)
        if len(current) == size:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _union_needs(needs_list: list[dict]) -> dict:
    folders: dict[str, Path] = {}
    for needs in needs_list:
        for mod_id, folder in zip(needs["ids"], needs["folders"]):
            folders.setdefault(mod_id, folder)
    ids = sorted(folders)
    return {"ids": ids, "folders": [folders[i] for i in ids], "missing": []}


def _settle(rig: Path, group: list[dict], providers: dict[str, Path], variants: list[dict], opts: dict) -> list[dict]:
    """Rows for every mod in `group`. A group of one is a full test; a larger one boots together on the screen
    variants and, if that fails, is split in halves until the failure is placed. Halves that each pass although
    the whole failed are recorded as a bundle conflict, not an environment problem."""
    if len(group) == 1:
        target = group[0]
        needs = resolve_needs(target, providers)
        if needs["missing"]:
            return [{"name": target["name"], "id": target["id"], "version": target["version"], "stage": "none", "verdict": "SKIPPED_MISSING_DEPENDENCY", "missing": needs["missing"], "matrix": []}]
        return [_test_one(rig, target, needs, variants, opts["screen"], opts["skip_baseline_validated"], opts["repeats"], opts["timeout"], opts["parallel"], opts["ledger"], opts["skip_known"], opts["logs"], opts.get("lunalib_needs"))]
    resolved = [(t, resolve_needs(t, providers)) for t in group]
    rows = [row for t, n in resolved if n["missing"] for row in _settle(rig, [t], providers, variants, opts)]
    ready = [(t, n) for t, n in resolved if not n["missing"]]
    if len(ready) < 2:
        return rows + [row for t, _n in ready for row in _settle(rig, [t], providers, variants, opts)]
    names = [t["name"] for t, _n in ready]
    baseline, stress = pick_screen_variants(variants)
    all_validated = all(t["status"] == "LIVE_VALIDATED" for t, _n in ready)
    first = [stress] if (opts["skip_baseline_validated"] and all_validated) or baseline is stress else [baseline, stress]
    first = [dict(v, heap_gb=DEFAULT_BUNDLE_HEAP_GB) for v in first]
    result = java_matrix.run_java_matrix(rig, _union_needs([n for _t, n in ready])["ids"], first, repeats=opts["repeats"], timeout=opts["timeout"], quiet=True, parallel=min(opts["parallel"], len(first)), mod_sources=_union_needs([n for _t, n in ready])["folders"], keep_logs=opts["logs"] / ("bundle-" + "+".join(names))[:120], log_name="mass-bundle")
    if all(m["pass_rate"] == 1.0 for m in result["matrix"]):
        return rows + [{"name": t["name"], "id": t["id"], "version": t["version"], "stage": f"bundle({len(ready)})", "verdict": "SCREEN_PASS", "bundle": names, "matrix": result["matrix"]} for t, _n in ready]
    mid = len(ready) // 2
    left = _settle(rig, [t for t, _n in ready[:mid]], providers, variants, opts)
    right = _settle(rig, [t for t, _n in ready[mid:]], providers, variants, opts)
    if all(r["verdict"] in ("SCREEN_PASS", "ALL_PASS") for r in left + right):
        for r in left + right:
            r["bundle_conflict"] = names  # each half passes alone, the whole failed: a mod-vs-mod conflict
    return rows + left + right


LUNALIB_SIGNATURE = re.compile(r"NoClassDefFoundError: lunalib/")


def _failed_for_lunalib(log_dir: Path, variant_id: str) -> bool:
    """A kept boot log of this variant ends in a missing lunalib class (GraphicsLib 1.12.1's ShaderLib.init under Fast Rendering)."""
    for log in sorted(Path(log_dir).glob(f"*-{variant_id}-*.stdout.log")):
        try:
            if LUNALIB_SIGNATURE.search(log.read_text(encoding="utf-8", errors="replace")):
                return True
        except OSError:
            continue
    return False


def _retry_with_lunalib(rig: Path, target: dict, needs: dict, variants: list[dict], row: dict, run_kwargs: dict, lunalib_needs: dict, log_dir: Path) -> None:
    """Every failing variant died on a missing lunalib class: boot those variants again with LunaLib enabled. All pass: the
    verdict becomes NEEDS_LUNALIB (a library gap, not the mod's code). The mass test enables only declared dependencies, so a
    mod that reaches GraphicsLib without LunaLib shows up as environment-sensitive on Fast Rendering (11 mods, 2026-10-11)."""
    failing = [m["id"] for m in row["matrix"] if m["pass_rate"] == 0.0]
    if not failing or not all(_failed_for_lunalib(log_dir, vid) for vid in failing):
        return
    union = _union_needs([needs, lunalib_needs])
    again = java_matrix.run_java_matrix(rig, union["ids"], [v for v in variants if v["id"] in failing], **{**run_kwargs, "mod_sources": union["folders"], "keep_logs": log_dir / "with-lunalib", "parallel": min(run_kwargs["parallel"], len(failing))})
    row["lunalib_retry"] = {m["id"]: m["pass_rate"] for m in again["matrix"]}
    if again["matrix"] and all(m["pass_rate"] == 1.0 for m in again["matrix"]):
        row["verdict"] = "NEEDS_LUNALIB"


def log_name_for(mod_id: str) -> str:
    """`mass-<id>` with anything but ASCII letters, digits, `.`, `_` and `-` replaced: the name reaches cmd.exe's launch line and
    a PowerShell screenshot path, and a mod's id is the mod's to choose (ROADMAP-3 93.47)."""
    return "mass-" + (re.sub(r"[^A-Za-z0-9._-]+", "_", str(mod_id))[:80] or "_")


def _test_one(rig: Path, target: dict, needs: dict, variants: list[dict], screen: bool, skip_baseline_validated: bool, repeats: int, timeout: int, parallel: int, ledger: Path | None, skip_known: bool, keep_logs: Path, lunalib_needs: dict | None = None) -> dict:
    run_kwargs = dict(repeats=repeats, timeout=timeout, quiet=True, parallel=parallel, ledger=ledger, skip_known=skip_known, mod_sources=needs["folders"], keep_logs=keep_logs / target["name"], log_name=log_name_for(target["id"]))
    baseline, stress = pick_screen_variants(variants)
    assumed: list[dict] = []
    first = variants
    if screen:
        first = [baseline] if baseline is stress else [baseline, stress]
    if skip_baseline_validated and target["status"] == "LIVE_VALIDATED" and baseline in first and len(first) > 1:
        first = [v for v in first if v is not baseline]
        assumed.append(baseline)
    result = java_matrix.run_java_matrix(rig, needs["ids"], first, **{**run_kwargs, "parallel": min(parallel, max(1, len(first)))}) if first else {"matrix": []}
    matrix = list(result["matrix"])
    stage = "screen" if screen else "full"
    if screen:
        screened_ok = bool(matrix) and all(m["pass_rate"] == 1.0 for m in matrix)
        rest = [v for v in variants if v not in first and v not in assumed]
        if not screened_ok and rest:
            more = java_matrix.run_java_matrix(rig, needs["ids"], rest, **{**run_kwargs, "parallel": min(parallel, len(rest))})
            matrix += more["matrix"]
            stage = "screen+expanded"
    for v in assumed:
        matrix.append({"id": v["id"], "major": v["major"], "launcher": v["launcher"], "java_version": v["java_version"], "runs": 0, "passed": 0, "pass_rate": 1.0, "statuses": ["ASSUMED_PASS"], "results": []})
    order = {v["id"]: i for i, v in enumerate(variants)}
    matrix.sort(key=lambda m: order.get(m["id"], 99))
    verdict = classify(matrix)
    if stage == "screen" and verdict == "ALL_PASS":
        verdict = "SCREEN_PASS"
    row = {"name": target["name"], "id": target["id"], "version": target["version"], "stage": stage, "verdict": verdict, "matrix": matrix}
    if verdict in ("ENVIRONMENT_SENSITIVE", "ALL_FAIL") and lunalib_needs:
        _retry_with_lunalib(rig, target, needs, variants, row, run_kwargs, lunalib_needs, keep_logs / target["name"])
    return row


def run_mass(rig: Path, targets: list[dict], variants: list[dict], providers: dict[str, Path], output: Path, screen: bool = True, skip_baseline_validated: bool = True, repeats: int = 1, timeout: int = 240, parallel: int = 3, ledger: Path | None = None, skip_known: bool = False, quiet: bool = False, limit: int | None = None, bundle: int = 1, left_out: list[dict] | None = None) -> dict:
    """Test each target (or bundle of targets) in turn, parallel instances within a test; resumable; writes
    MASS_TEST.json/.md. `bundle` > 1 needs `screen`: mods are booted together and only split on a failure. `left_out` (from `survey`) is
    written into the result."""
    rig = Path(rig).expanduser().resolve()
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    chosen = targets[:limit] if limit is not None else targets
    header = {"rig": str(rig), "mods": [t["name"] for t in chosen], "screen": screen, "repeats": repeats,
              "variants": ", ".join(v["id"] for v in variants),  # not a list: one that grew would keep rows of mods never booted on the new variant (106.3)
              "core": core_game_version(rig / "starsector-core")}
    # A row of an interrupted run counts only while the mod and its dependencies are the files it was tested with (106.3).
    needed = {t["name"]: resolve_needs(t, providers)["folders"] for t in chosen}
    each = {folder: tree_state(folder) for folder in {folder for folders in needed.values() for folder in folders}}
    states = {name: [each[folder] for folder in folders] for name, folders in needed.items()}
    rows: list[dict] = []
    started_all = time.monotonic()
    with Checkpoint(output / "mass-test.partial.jsonl", header) as ckpt:
        lunalib = providers.get("lunalib")
        lunalib_info = _mod_info(lunalib) if lunalib else None
        lunalib_needs = resolve_needs({"id": "lunalib", "folder": str(lunalib), "dependencies": _dep_ids(lunalib_info) if lunalib_info else []}, providers) if lunalib else None
        opts = {"lunalib_needs": lunalib_needs, "screen": screen, "skip_baseline_validated": skip_baseline_validated, "repeats": repeats, "timeout": timeout, "parallel": parallel, "ledger": ledger, "skip_known": skip_known, "logs": output / "logs"}
        done = 0
        pending = []
        for target in chosen:
            saved = ckpt.get(target["name"])
            if saved is None or saved.get("state") != states[target["name"]]:
                pending.append(target)
                continue
            saved = {key: value for key, value in saved.items() if key != "state"}
            rows.append(saved)
            done += 1
            if not quiet:
                report(done, len(chosen), target["name"], saved["verdict"], None)
        for group in plan_bundles(pending, bundle if screen else 1):
            started = time.monotonic()
            settled = _settle(rig, group, providers, variants, opts)
            per_mod = (time.monotonic() - started) / max(1, len(settled))
            for row in settled:
                if row["verdict"] != "REFUSED":  # nothing was booted: the resumed run tries again
                    ckpt.add(row["name"], {**row, "state": states[row["name"]]})
                rows.append(row)
                done += 1
                if not quiet:
                    report(done, len(chosen), row["name"], row["verdict"] + (" [bundle conflict]" if row.get("bundle_conflict") else ""), per_mod)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    result = {"schema_version": 1, "mode": "MASS_TEST", "date": time.strftime("%Y-%m-%d"), "variants": [v["id"] for v in variants], "screen": screen, "tested": len(rows), "left_out": left_out or [], "not_reached": len(targets) - len(chosen), "counts": counts, "elapsed_seconds": round(time.monotonic() - started_all, 1), "mods": rows}
    (output / "MASS_TEST.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (output / "MASS_TEST.md").write_text(render_markdown(result), encoding="utf-8")
    (output / "mass-test.partial.jsonl").unlink(missing_ok=True)
    return result


def coverage_line(result: dict) -> str:
    return f"Coverage: {result['tested']} mod(s) looked at, {result.get('not_reached', 0)} beyond --limit, {len(result.get('left_out') or [])} left out."


def render_markdown(result: dict) -> str:
    lines = [f"# Mass test {result['date']}", "", f"Variants: {', '.join(result['variants'])}. Screening: {result['screen']}. {result['tested']} mod(s) in {result['elapsed_seconds']}s.", "", coverage_line(result), ""]
    lines += ["| Verdict | Mods |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(result["counts"].items())] + [""]
    sensitive = [m for m in result["mods"] if m["verdict"] in ("ENVIRONMENT_SENSITIVE", "FLAKY")]
    lines += ["## Environment-sensitive (pass in some variants, fail in others)", ""]
    if not sensitive:
        lines.append("None.")
    for m in sensitive:
        cells = ", ".join(f"{x['id']}={x['pass_rate']}" for x in m["matrix"])
        lines.append(f"- **{m['name']}** {m['version']}: {m['verdict']} ({cells})")
    needs_luna = [m for m in result["mods"] if m["verdict"] == "NEEDS_LUNALIB"]
    lines += ["", "## Needs LunaLib (fail only without it; pass with it enabled)", ""]
    lines += [f"- **{m['name']}** {m['version']}: failed on {', '.join(k for k, v in (m.get('lunalib_retry') or {}).items())} without LunaLib" for m in needs_luna] or ["None."]
    lines += ["", "## Failing everywhere (the mod itself)", ""]
    failing = [m for m in result["mods"] if m["verdict"] == "ALL_FAIL"]
    for m in failing:
        never = [x["id"] for x in m["matrix"] if _never_started(x)]
        lines.append(f"- {m['name']} {m['version']}" + (f" (never started on {', '.join(never)})" if never else ""))
    if not failing:
        lines.append("None.")
    missing = [m for m in result["mods"] if m["verdict"] == "SKIPPED_MISSING_DEPENDENCY"]
    lines += ["", "## Not tested: dependency not found", ""]
    lines += [f"- {m['name']}: {', '.join(m['missing'])}" for m in missing] or ["None."]
    lines += ["", "## Not tested: refused or never booted", ""]
    lines += [f"- {m['name']}: {m['verdict']}" for m in result["mods"] if m["verdict"] in UNTESTED] or ["None."]
    lines += ["", "## Left out of this test", ""]
    lines += [f"- {m['name']}: {m['reason']}" for m in result.get("left_out") or []] or ["None."]
    return "\n".join(lines) + "\n"
