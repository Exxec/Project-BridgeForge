"""Build the wheel and the source package of a commit and use each from a clean environment (ROADMAP-3 115.1).

    python tools/package_smoke.py [--commit HEAD] [--keep FOLDER] [--project FOLDER]

The packages are made from the commit's own files (`git archive`), so a file that only lies in the checkout cannot hide that it is missing. The wheel must hold
every tracked file of the package. Then, for the wheel and for the source package: a new environment, the package and its dependencies installed, and from a folder
that is no checkout: every module imported, every packaged file compared with the commit's, a small invented mod scanned, its texts exported, translated and put back,
the bundled scenarios listed; then uninstalled, after which no file may be there that was not before. Needs `uv` and, for the dependencies, the network.

`--project` does the same for another project of the suite (its checkout; `PROJECTS` says what each is used for): Salvor, SPW, SpriteForge or VoidSmith. A module that needs an
extra nobody asked for (VoidSmith's window needs PySide6) is named as not imported. Salvor needs BridgeForge, which is not on a package index, so this checkout's own HEAD is packaged for it.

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
import tomllib
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
STEP_SECONDS = 600
MOD = {"mod_info.json": '{"id":"smoke","name":"Smoke","version":"1.0","description":"一艘船","gameVersion":"0.95a"}',
       "data/hulls/ship_data.csv": "name,id,designation\n旗舰,smoke_ship,Frigate\n"}
# Run by the installed Python. Its arguments: the environment's folder, a JSON file with each packaged file's SHA-256, the package, and the extras that are not installed.
INSIDE = """
import hashlib, importlib, json, pathlib, pkgutil, sys
package = importlib.import_module(sys.argv[3])
home = pathlib.Path(package.__file__).resolve().parent
if pathlib.Path(sys.argv[1]).resolve() not in home.parents:
    sys.exit(f"{sys.argv[3]} comes from {home}")
wrong = [name for name, digest in json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")).items()
         if not (home.parent / name).is_file() or hashlib.sha256((home.parent / name).read_bytes()).hexdigest() != digest]
if wrong:
    sys.exit(f"missing or different: {wrong}")
names, without = [found.name for found in pkgutil.walk_packages(package.__path__, sys.argv[3] + ".", onerror=lambda name: None) if not found.name.endswith("__main__")], []
for name in names:
    try:
        importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] not in sys.argv[4:]:
            raise
        without.append(f"{name} (needs {exc.name})")
print(len(names) - len(without), "modules" + ("; not imported: " + ", ".join(without) if without else ""))
"""


Logs = Callable[[str], Path]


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


def hashes_of(source: Path, package: str = "bridgeforge", left_out: tuple[str, ...] = ()) -> dict[str, str]:
    """Every file of the package in the commit, by its place in the installed copy, but those left out on purpose."""
    held = {path.relative_to(source).as_posix(): path for path in sorted((source / package).rglob("*")) if path.is_file()}
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in held.items() if not name.startswith(left_out)}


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


def put_back(away: Path, bridgeforge: list[str], logs: Logs) -> None:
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


def must_make(away: Path, *names: str) -> None:
    missing = [name for name in names if not (away / name).is_file()]
    if missing:
        raise SmokeError(f"it wrote no {', '.join(missing)}")


def use_bridgeforge(away: Path, command: list[str], _python: list[str], logs: Logs, _source: Path) -> None:
    for name, text in MOD.items():
        (away / "mod" / name).parent.mkdir(parents=True, exist_ok=True)
        (away / "mod" / name).write_text(text, encoding="utf-8")
    run([*command, "scan", "mod", "--output", "report"], away, logs("scan"))
    must_make(away, "report/bridgeforge.compat.json")
    put_back(away, command, logs)
    if not run([*command, "scenario", "list"], away, logs("scenarios")).strip():
        raise SmokeError("no bundled scenario is listed")


def use_salvor(away: Path, command: list[str], python: list[str], logs: Logs, _source: Path) -> None:
    (away / "save").mkdir(parents=True)
    head = '<?xml version="1.0" ?>\n'
    (away / "save/descriptor.xml").write_text(f'{head}<SaveGameData z="1">\n<characterName>T</characterName>\n</SaveGameData>\n', encoding="utf-8")
    (away / "save/campaign.xml").write_text(f'{head}<CampaignEngine z="1">\n<economy z="10">\n<econ z="11">\n<markets z="12">\n<Market z="20">\n<id>m1</id>\n<size>3</size>\n'
                                            '<factionId>pirates</factionId>\n</Market>\n</markets>\n</econ>\n</economy>\n</CampaignEngine>\n', encoding="utf-8")
    found = json.loads(run([*command, "fingerprint", "save", "--json"], away, logs("fingerprint")))["original"]["markets"]
    if found.get("count") != 1:
        raise SmokeError(f"the one market of the save is not in its fingerprint: {found}")


def use_spw(away: Path, command: list[str], python: list[str], logs: Logs, _source: Path) -> None:
    (away / "game/mods").mkdir(parents=True)
    run([*command, "inventory", "game", "--no-execute-java", "--output", "inventory"], away, logs("inventory"))
    if not any((away / "inventory").rglob("*.json")):
        raise SmokeError("inventory wrote no result")


def use_spriteforge(away: Path, command: list[str], python: list[str], logs: Logs, _source: Path) -> None:
    away.mkdir(parents=True, exist_ok=True)
    paint = "from PIL import Image; i = Image.new('RGB', (80, 120), 'white'); i.paste((90, 100, 110), (20, 10, 60, 110)); i.save('mock.png')"
    run([*python, "-c", paint], away, logs("paint"))
    run([*command, "init", "--mockup", "mock.png", "--out", "work", "--hull-id", "smoke"], away, logs("init"))
    run([*command, "slot", "add-weapon", "work", "WS 001", "40,30"], away, logs("slot"))
    run([*command, "extract", "work"], away, logs("extract"))
    run([*command, "preview", "work"], away, logs("preview"))
    must_make(away, "work/masks/silhouette.png", "work/previews/compare.png")


def use_voidsmith(away: Path, command: list[str], python: list[str], logs: Logs, source: Path) -> None:
    away.mkdir(parents=True, exist_ok=True)
    run([*command, "scan", "--starsector-path", str(source / "tests/fixtures/game_install"), "--output-dir", "found"], away, logs("scan"))
    must_make(away, "found/reports/scan_summary.json")
    run([*command, "list-profiles"], away, logs("profiles"))


@dataclass(frozen=True)
class Project:
    """What one project's package is and what a person would first do with it."""
    package: str
    command: str
    use: Callable[[Path, list[str], list[str], Logs, Path], None]
    folder: str = "."  # where the package lies in the checkout
    extras: tuple[str, ...] = ()  # modules of an extra that is not installed here
    needs_bridgeforge: bool = False
    left_out: tuple[str, ...] = ()  # files, or folders ending in /, the package does without on purpose


PROJECTS = {
    "bridgeforge": Project("bridgeforge", "bridgeforge", use_bridgeforge),
    "salvor": Project("salvor", "salvor", use_salvor, needs_bridgeforge=True),
    "spriteforge": Project("spriteforge", "spriteforge", use_spriteforge),
    "starsector-performance-workbench": Project("spw", "spw", use_spw, left_out=("spw/agent-mod/",)),  # a mod for the game: its README and `releases/` hand it out apart from the package
    # A picture beside the window's code that nothing reads.
    "voidsmith": Project("starsector_variant_generator", "voidsmith", use_voidsmith, "src", ("PySide6",), left_out=(
        "starsector_variant_generator/gui/i-edited-xiv-ships-weapons-slots-v0-4q4on1nt6hzf1.webp",)),
}


def use(package: Path, work: Path, digests: Path, name: str = "bridgeforge", needs: tuple[Path, ...] = ()) -> list[str]:
    """Install one package in a new environment, use it and take it out again; the steps that were done."""
    kind, project = "wheel" if package.suffix == ".whl" else "source", PROJECTS[name]
    home, away, done = work / f"env-{kind}", work / f"away-{kind}", []
    scripts, end = (home / "Scripts", ".exe") if os.name == "nt" else (home / "bin", "")
    python, command = scripts / f"python{end}", scripts / f"{project.command}{end}"

    def logs(step: str) -> Path:
        done.append(step)
        return work / f"{kind}-{step}.log"

    away.mkdir(parents=True, exist_ok=True)
    run(["uv", "venv", "--python", sys.executable, str(home)], work, logs("environment"))
    before = files_of(home)
    run(["uv", "pip", "install", "--python", str(python), *map(str, needs), str(package)], work, logs("install"))
    done.append(run([str(python), "-c", INSIDE, str(home), str(digests), project.package, *project.extras], away, logs("modules")).strip())
    run([str(command), "--help"], away, logs("help"))
    project.use(away, [str(command)], [str(python)], logs, work / "src")
    # Its dependencies go with it, so that every file still there is its own.
    names = [line.partition("==")[0].partition(" @ ")[0].strip() for line in run(["uv", "pip", "freeze", "--python", str(python)], work, logs("installed")).splitlines() if line.strip()]
    if name not in names:
        raise SmokeError(f"it is not among what is installed: {names}")
    run(["uv", "pip", "uninstall", "--python", str(python), *names], work, logs("uninstall"))
    refuse_leftovers(before, home)
    return done


def project_of(source: Path) -> str:
    """The name a project's own pyproject gives, which must be one this knows how to use."""
    name = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8")).get("project", {}).get("name")
    if name not in PROJECTS:
        raise SmokeError(f"{name} is not one of {', '.join(PROJECTS)}")
    return name


def pack(repo: Path, commit: str, work: Path) -> tuple[Path, Path, str]:
    """The commit's own files, the packages built from them, and the commit's full name."""
    work.mkdir(parents=True, exist_ok=True)
    source, dist = work / "src", work / "dist"
    full = run(["git", "rev-parse", f"{commit}^{{commit}}"], repo, work / "commit.log").strip()
    run(["git", "archive", "--format=tar", "-o", str(work / "src.tar"), full], repo, work / "archive.log")
    with tarfile.open(work / "src.tar") as packed:
        packed.extractall(source, filter="data")
    run(["uv", "build", "--python", sys.executable, "-o", str(dist), str(source)], work, work / "build.log")
    return source, dist, full


def smoke(repo: Path, commit: str, work: Path) -> dict:
    started = time.monotonic()
    source, dist, full = pack(repo, commit, work)
    name = project_of(source)
    project = PROJECTS[name]
    report: dict = {"schema_version": 1, "mode": "PACKAGE_SMOKE", "project": name, "commit": full, "python": sys.version.split()[0], "packages": []}
    needs: tuple[Path, ...] = ()
    if project.needs_bridgeforge:
        _, other, report["bridgeforge_commit"] = pack(HERE, "HEAD", work / "needs")
        needs = tuple(other.glob("*.whl"))
    digests = hashes_of(source / project.folder, project.package, project.left_out)
    (work / "digests.json").write_text(json.dumps(digests), encoding="utf-8")
    for package in sorted([*dist.glob("*.whl"), *dist.glob("*.tar.gz")]):
        row = {"name": package.name, "sha256": hashlib.sha256(package.read_bytes()).hexdigest(), "steps": [], "problem": None}
        report["packages"].append(row)
        try:
            missing = missing_from(package, list(digests)) if package.suffix == ".whl" else []
            if missing:
                raise SmokeError(f"{len(missing)} file(s) are not in it: {', '.join(missing[:5])}")
            row["steps"] = use(package, work, work / "digests.json", name, needs)
        except (SmokeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            row["problem"] = f"{type(exc).__name__}: {exc}"
    report["seconds"] = round(time.monotonic() - started)
    report["passed"] = len(report["packages"]) == 2 and not any(row["problem"] for row in report["packages"])
    (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--project", type=Path, default=HERE, metavar="FOLDER", help="the checkout of the project to pack (default: this one)")
    parser.add_argument("--keep", type=Path, metavar="FOLDER", help="a new folder for the packages, the logs and report.json")
    args = parser.parse_args()
    if args.keep and args.keep.exists():
        parser.error(f"{args.keep} is there already")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as held:
        try:
            report = smoke(args.project, args.commit, (args.keep or Path(held) / "work").resolve())
        except (SmokeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"package_smoke: {exc}", file=sys.stderr)
            return 1
    for row in report["packages"]:
        print(f"{'FAILED' if row['problem'] else 'OK'} {row['name']} {row['sha256']}{': ' + row['problem'] if row['problem'] else ''}")
    print(f"{'PASSED' if report['passed'] else 'FAILED'}: {report['project']} {report['commit'][:12]} on Python {report['python']} ({report['seconds']} s)")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
