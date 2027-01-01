"""Run a few scanner checks over every workspace's original/ and working/ copy, in parallel, and list what they report.

    python sweep_check.py OUT.json module:function [module:function ...] [--core CORE] [--jobs N] [--compare OLD.json]

`module` is under bridgeforge.scan (`scan_fire_sounds:_scan_fire_sounds`). The checkout the current folder is in is the code that runs;
the workspaces come from paths.data_root() (set BRIDGEFORGE_DATA_ROOT from a worktree). Read-only. 668 copies took 48 s with 16 jobs
(2026-12-28). A finding in original/ is a candidate hit; one in working/ of a mod that passed a live run is probably a false alarm.
"""
from __future__ import annotations

import argparse
import importlib
import inspect
import json
import os
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, os.getcwd())


def copies(queue: Path) -> list[tuple[str, str, Path]]:
    found = []
    for workspace in sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_")):
        for kind in ("original", "working"):
            base = workspace / kind
            try:
                folders = [base] if (base / "mod_info.json").is_file() else sorted(base.iterdir()) if base.is_dir() else []
                mods = [folder for folder in folders if (folder / "mod_info.json").is_file()]
                found += [(kind, workspace.name, folder) for folder in mods]
                if not mods and base.is_dir():
                    print(f"not swept: {base}: no mod in it", file=sys.stderr)
            except OSError as exc:
                print(f"not swept: {base}: {exc.strerror}", file=sys.stderr)
    return found


def run_checks(root: Path, names: list[str], core: Path, providers: list[Path]) -> list[list]:
    from bridgeforge.models import ScanResult, TargetProfile
    from bridgeforge.scan.scan_once import one_scan
    from bridgeforge.scan.scanner import _dependency_roots, _scan_metadata

    result = ScanResult(input_path=root, target=TargetProfile())
    known = {"root": root, "result": result, "vanilla_core": core, "vanilla_root": core, "provider_roots": providers}
    try:
        with one_scan():
            result.migration_context["dependency_roots"] = [str(p) for p in _dependency_roots(root, providers)]
            _scan_metadata(root, result)
            before = len(result.findings)
            for name in names:
                module, _, function = name.partition(":")
                check = getattr(importlib.import_module(f"bridgeforge.scan.{module}"), function)
                check(**{key: value for key, value in known.items() if key in inspect.signature(check).parameters})
        return [[f.id, f.severity, f.confidence, f.evidence[:6]] for f in result.findings[before:]]
    except Exception:  # noqa: BLE001 - one unreadable mod must not end the sweep; it is listed as an ERROR row
        return [["ERROR", "", "", [traceback.format_exc()[-500:]]]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("checks", nargs="+", metavar="module:function")
    parser.add_argument("--core", type=Path, help="the game's starsector-core (default: the recorded target)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) * 2 // 3))
    parser.add_argument("--compare", type=Path, help="an earlier OUT.json: list what is gone and what is new")
    args = parser.parse_args()
    earlier = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else None  # before the sweep: OUT may be the same file
    from bridgeforge import paths
    from bridgeforge.targets import state_dir, target_core

    data = paths.data_root()
    queue, core = data / "In operation", args.core or target_core(state_dir())
    providers = [p for p in (queue / "_rig-0985a" / "mods", queue) if p.is_dir()]
    items, rows = copies(queue), []
    if not items:
        raise SystemExit(f"no workspaces under {queue}: set BRIDGEFORGE_DATA_ROOT")
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = {pool.submit(run_checks, root, args.checks, core, providers): (kind, name) for kind, name, root in items}
        for done, job in enumerate(as_completed(jobs), 1):
            kind, name = jobs[job]
            rows += [[kind, name, *finding] for finding in job.result()]
            if done % 50 == 0 or done == len(items):
                print(f"[{done}/{len(items)}]", file=sys.stderr, flush=True)
    rows.sort()
    args.out.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    for row in rows:
        print(" | ".join(str(cell) for cell in row[:5]), "|", " ; ".join(row[5])[:200])
    print(f"{len(items)} copies, {len(rows)} finding(s), {sum(row[2] == 'ERROR' for row in rows)} error(s)")
    if earlier is not None:
        old = {json.dumps(row) for row in earlier}
        new = {json.dumps(row) for row in rows}
        for label, difference in (("GONE", old - new), ("NEW", new - old)):
            for row in sorted(difference):
                print(label, row[:240])
    return 1 if any(row[2] == "ERROR" for row in rows) else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
