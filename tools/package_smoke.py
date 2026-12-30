"""Build the wheel and the source package of a commit and use each from a clean environment (ROADMAP-3 115.1).

    python tools/package_smoke.py [--commit HEAD] [--keep FOLDER]

The packages are made from the commit's own files (`git archive`), so a file that only lies in the checkout cannot hide that it is missing. The wheel must hold
every tracked file of the package. Then, for the wheel and for the source package: a new environment, the package and its dependencies installed, and from a folder
that is no checkout: every module imported, every packaged file compared with the commit's, a small invented mod scanned, its texts exported, translated and put back,
the bundled scenarios listed; then uninstalled, after which no file may be there that was not before. Needs `uv` and, for the dependencies, the network.

`--keep` holds the packages, one log per step and `report.json` with the packages' SHA-256. Exit 1 when a step failed, and later steps of that package are not run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

PACKAGE = "bridgeforge"
STEP_SECONDS = 600
MOD = {"mod_info.json": '{"id":"smoke","name":"Smoke","version":"1.0","description":"一艘船","gameVersion":"0.95a"}',
       "data/hulls/ship_data.csv": "name,id,designation\n旗舰,smoke_ship,Frigate\n"}
# Run by the installed Python. Its arguments: the environment's folder and a JSON file with each packaged file's SHA-256.
INSIDE = """
import hashlib, importlib, json, pathlib, pkgutil, sys
import bridgeforge
home = pathlib.Path(bridgeforge.__file__).resolve().parent
if pathlib.Path(sys.argv[1]).resolve() not in home.parents:
    sys.exit(f"bridgeforge comes from {home}")
wrong = [name for name, digest in json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")).items()
         if not (home.parent / name).is_file() or hashlib.sha256((home.parent / name).read_bytes()).hexdigest() != digest]
if wrong:
    sys.exit(f"missing or different: {wrong}")
names = [found.name for found in pkgutil.walk_packages(bridgeforge.__path__, "bridgeforge.") if not found.name.endswith("__main__")]
for name in names:
    importlib.import_module(name)
print(len(names), "modules")
"""


class SmokeError(Exception):
    """A step that failed; the text says what."""


def run(command: list[str], folder: Path, log: Path) -> str:
    """The output of a command that must end well. No setting of this machine or checkout reaches it."""
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV" and not name.upper().startswith(("PYTHON", "BRIDGEFORGE_"))}
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=STEP_SECONDS, check=False, env={**env, "PYTHONUTF8": "1"})
    log.write_text(f"$ {' '.join(command)}\n{done.stdout}{done.stderr}\nexit code {done.returncode}\n", encoding="utf-8")
    if done.returncode:
        raise SmokeError(f"{log.stem}: exit code {done.returncode}: {(done.stderr or done.stdout).strip()[-400:]}")
    return done.stdout


def hashes_of(source: Path) -> dict[str, str]:
    """Every file of the package in the commit."""
    return {path.relative_to(source).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((source / PACKAGE).rglob("*")) if path.is_file()}


def missing_from(wheel: Path, names: list[str]) -> list[str]:
    with zipfile.ZipFile(wheel) as packed:
        held = set(packed.namelist())
    return [name for name in names if name not in held]


def files_of(home: Path) -> set[str]:
    """What lies in an environment, without the bytecode Python writes while it runs; an empty folder counts."""
    return {path.relative_to(home).as_posix() for path in home.rglob("*") if path.suffix != ".pyc" and path.name != "__pycache__" and (path.is_file() or not any(path.iterdir()))}


def refuse_leftovers(before: set[str], home: Path) -> None:
    left = sorted(files_of(home) - before - {".lock"})  # uv's own, written while it installs
    if left:
        raise SmokeError(f"left after the uninstall: {left[:3]}")


def put_back(away: Path, bridgeforge: list[str], logs: Callable[[str], Path]) -> None:
    """A mod's texts leave as a file another tool fills in, and come back."""
    run([*bridgeforge, "translate-export", "mod", "texts.json"], away, logs("export"))
    texts = json.loads((away / "texts.json").read_text(encoding="utf-8"))
    for entry in texts["entries"]:
        entry["translation"] = "Flagship"
    (away / "texts.json").write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
    run([*bridgeforge, "translate-apply", "mod", "texts.json", "--out", "translated"], away, logs("apply"))
    table = (away / "translated" / "data/hulls/ship_data.csv").read_text(encoding="utf-8")
    if "Flagship,smoke_ship" not in table:
        raise SmokeError(f"the text did not come back: {table!r}")


def use(package: Path, work: Path, digests: Path) -> list[str]:
    """Install one package in a new environment, use it and take it out again; the steps that were done."""
    kind = "wheel" if package.suffix == ".whl" else "source"
    home, away, done = work / f"env-{kind}", work / f"away-{kind}", []
    scripts, end = (home / "Scripts", ".exe") if os.name == "nt" else (home / "bin", "")
    python, command = scripts / f"python{end}", scripts / f"{PACKAGE}{end}"

    def logs(step: str) -> Path:
        done.append(step)
        return work / f"{kind}-{step}.log"

    for name, text in MOD.items():
        (away / "mod" / name).parent.mkdir(parents=True, exist_ok=True)
        (away / "mod" / name).write_text(text, encoding="utf-8")
    run(["uv", "venv", "--python", sys.executable, str(home)], work, logs("environment"))
    before = files_of(home)
    run(["uv", "pip", "install", "--python", str(python), str(package)], work, logs("install"))
    run([str(python), "-c", INSIDE, str(home), str(digests)], away, logs("modules"))
    run([str(command), "--help"], away, logs("help"))
    run([str(command), "scan", "mod", "--output", "report"], away, logs("scan"))
    if not (away / "report" / "bridgeforge.compat.json").is_file():
        raise SmokeError("scan wrote no report")
    put_back(away, [str(command)], logs)
    if not run([str(command), "scenario", "list"], away, logs("scenarios")).strip():
        raise SmokeError("no bundled scenario is listed")
    # Its dependencies go with it, so that every file still there is its own.
    names = [line.partition("==")[0].partition(" @ ")[0].strip() for line in run(["uv", "pip", "freeze", "--python", str(python)], work, logs("installed")).splitlines() if line.strip()]
    if PACKAGE not in names:
        raise SmokeError(f"it is not among what is installed: {names}")
    run(["uv", "pip", "uninstall", "--python", str(python), *names], work, logs("uninstall"))
    refuse_leftovers(before, home)
    return done


def smoke(repo: Path, commit: str, work: Path) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    source, dist, started = work / "src", work / "dist", time.monotonic()
    report: dict = {"schema_version": 1, "mode": "PACKAGE_SMOKE", "commit": run(["git", "rev-parse", f"{commit}^{{commit}}"], repo, work / "commit.log").strip(), "python": sys.version.split()[0], "packages": []}
    run(["git", "archive", "--format=tar", "-o", str(work / "src.tar"), report["commit"]], repo, work / "archive.log")
    with tarfile.open(work / "src.tar") as packed:
        packed.extractall(source, filter="data")
    run(["uv", "build", "--python", sys.executable, "-o", str(dist), str(source)], work, work / "build.log")
    digests = hashes_of(source)
    (work / "digests.json").write_text(json.dumps(digests), encoding="utf-8")
    for package in sorted([*dist.glob("*.whl"), *dist.glob("*.tar.gz")]):
        row = {"name": package.name, "sha256": hashlib.sha256(package.read_bytes()).hexdigest(), "steps": [], "problem": None}
        report["packages"].append(row)
        try:
            missing = missing_from(package, list(digests)) if package.suffix == ".whl" else []
            if missing:
                raise SmokeError(f"{len(missing)} file(s) are not in it: {', '.join(missing[:5])}")
            row["steps"] = use(package, work, work / "digests.json")
        except (SmokeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            row["problem"] = f"{type(exc).__name__}: {exc}"
    report["seconds"] = round(time.monotonic() - started)
    report["passed"] = len(report["packages"]) == 2 and not any(row["problem"] for row in report["packages"])
    (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--keep", type=Path, metavar="FOLDER", help="a new folder for the packages, the logs and report.json")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    if args.keep and args.keep.exists():
        parser.error(f"{args.keep} is there already")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held:
        try:
            report = smoke(repo, args.commit, (args.keep or Path(held) / "work").resolve())
        except (SmokeError, OSError, subprocess.TimeoutExpired) as exc:
            print(f"package_smoke: {exc}", file=sys.stderr)
            return 1
    for row in report["packages"]:
        print(f"{'FAILED' if row['problem'] else 'OK'} {row['name']} {row['sha256']}{': ' + row['problem'] if row['problem'] else ''}")
    print(f"{'PASSED' if report['passed'] else 'FAILED'}: {report['commit'][:12]} on Python {report['python']} ({report['seconds']} s)")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
