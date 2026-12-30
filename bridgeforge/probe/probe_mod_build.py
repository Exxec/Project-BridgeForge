from __future__ import annotations

from bridgeforge.safeio import safe_rmtree

import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

# Deterministic timestamp stamped on every jar entry (matches the ZIP epoch minimum
# representable in the DOS date format), so two builds from identical sources produce
# byte-identical jars regardless of when/where they were built.
_FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)

# Core jars needed on javac's classpath: starfarer.api.jar exposes public API types, but
# several public method signatures reach into types that live in these sibling jars
# (org.json from json.jar; org.apache.log4j.Logger from Global.getLogger(); lwjgl's
# Vector2f from SectorEntityToken.getLocation()). None of these are obfuscated/internal
# classes -- they are the concrete types the public API already exposes.
_CLASSPATH_JAR_NAMES = (
    "starfarer.api.jar",
    "json.jar",
    "log4j-1.2.9.jar",
    "lwjgl.jar",
    "lwjgl_util.jar",
)

MOD_ROOT_RELATIVE = Path("probe-mod")
SRC_RELATIVE = MOD_ROOT_RELATIVE / "src"
JAR_RELATIVE = MOD_ROOT_RELATIVE / "jars" / "bridgeforge-probe.jar"
MISSION_SOURCE_RELATIVE = MOD_ROOT_RELATIVE / "data" / "missions" / "bfprobe_combat" / "MissionDefinition.java"
RELEASE_RELATIVE = MOD_ROOT_RELATIVE / "releases" / "bridgeforge-probe"


MISSION_CLASS_NAME = "data.missions.bfprobe_combat.MissionDefinition"
# The game compiles loose scripts at runtime with Janino, which ignores generics; javac does not, so a
# javac-only check once let a Fatal-at-startup mission ship (live bug PRB-MISSION-02).
_JANINO_JAR_NAMES = ("janino.jar", "commons-compiler.jar")
_JANINO_HARNESS = (Path(__file__).parent.parent / "java") / "JaninoCheck.java"


class ProbeModBuildError(ValueError):
    """Raised for a refused or failed probe-mod build."""


def _janino_check(javac: Path, core_dir: Path, parent_classpath: str, source_root: Path, class_name: str, work_dir: Path) -> tuple[str, str | None]:
    """Compile one loose script exactly as the game does (Janino JavaSourceClassLoader). PASS / FAIL / UNAVAILABLE, or NOT_LOADED
    when it could not be loaded for a reason that is not the script's (106.3 area 8; it was a PASS before)."""
    core = Path(core_dir).expanduser().resolve()
    janino_jars = [core / name for name in _JANINO_JAR_NAMES]
    if not all(jar.is_file() for jar in janino_jars) or not _JANINO_HARNESS.is_file():
        return "UNAVAILABLE", "janino.jar / commons-compiler.jar not found under --core"
    janino_classpath = ";".join(str(jar) for jar in janino_jars)
    harness_dir = work_dir / "janino-harness"
    _run_javac(javac, janino_classpath, [_JANINO_HARNESS], harness_dir)
    java = javac.with_name("java.exe")
    # Every jar of the core, as the game has them: with the three javac needs, a script that extends BaseModPlugin could not be
    # loaded for want of XStream, and that was reported as a pass (106.3 area 8).
    given = set(parent_classpath.split(";"))
    parent_classpath = ";".join([parent_classpath, *(str(jar) for jar in sorted(core.glob("*.jar")) if str(jar) not in given)])
    completed = subprocess.run(
        [str(java), "-noverify", "-cp", f"{janino_classpath};{harness_dir}", "JaninoCheck", str(source_root), class_name, parent_classpath],
        capture_output=True, text=True, check=False,
    )
    if completed.returncode == 0:
        return "PASS", None
    return "NOT_LOADED" if completed.returncode == 4 else "FAIL", (completed.stdout + completed.stderr).strip()


def _find_javac(jdk_dir: Path) -> Path:
    javac = Path(jdk_dir).expanduser().resolve() / "bin" / "javac.exe"
    if not javac.is_file():
        raise ProbeModBuildError(f"{javac} not found; pass --jdk pointing at a JDK 17+ home containing bin/javac.exe.")
    return javac


def _core_classpath(core_dir: Path) -> str:
    core_dir = Path(core_dir).expanduser().resolve()
    jars = []
    for name in _CLASSPATH_JAR_NAMES:
        jar_path = core_dir / name
        if not jar_path.is_file():
            raise ProbeModBuildError(f"{jar_path} not found under --core; is this a starsector-core directory?")
        jars.append(str(jar_path))
    return ";".join(jars)


def _run_javac(javac: Path, classpath: str, sources: list[Path], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    # -proc:none: the classpath holds other mods' jars (MagicLib, Nexerelin), and a JDK 17 or 21 javac runs any annotation
    # processor a classpath jar declares unless told not to (ROADMAP-3 93.46).
    # -sourcepath "": MagicLib 1.6.3's jar holds its .java files, and javac compiled those too, against libraries that are not given
    # (the build with the rig's core failed on it, 2026-12-29; java_toolchain's DEFAULT_JAVAC_ARGS says the same).
    command = [str(javac), "--release", "17", "-proc:none", "-nowarn", "-sourcepath", "", "-cp", classpath, "-d", str(out_dir)]
    command.extend(str(source) for source in sources)
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise ProbeModBuildError(f"javac failed (exit {completed.returncode}):\n{completed.stdout}\n{completed.stderr}")


def _write_deterministic_jar(class_dir: Path, jar_path: Path) -> list[str]:
    class_files = sorted(p.relative_to(class_dir).as_posix() for p in class_dir.rglob("*.class"))
    jar_path.parent.mkdir(parents=True, exist_ok=True)
    if jar_path.exists():
        jar_path.unlink()
    with zipfile.ZipFile(jar_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative_name in class_files:
            info = zipfile.ZipInfo(relative_name, date_time=_FIXED_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            data = (class_dir / relative_name).read_bytes()
            archive.writestr(info, data)
    return class_files


def build_probe_mod(repo_root: Path, jdk_dir: Path, core_dir: Path, keep_build_dir: bool = False) -> dict[str, Any]:
    """Compile probe-mod/src, jar it deterministically, and test-compile the loose mission source.

    Never touches In operation/, Done/, or any real Starsector install: everything is
    read from/written to the repo's own probe-mod/ tree and a scratch build directory.
    """
    repo_root = Path(repo_root).expanduser().resolve()
    mod_root = repo_root / MOD_ROOT_RELATIVE
    src_dir = repo_root / SRC_RELATIVE
    if not src_dir.is_dir():
        raise ProbeModBuildError(f"{src_dir} not found.")

    javac = _find_javac(jdk_dir)
    classpath = _core_classpath(core_dir)

    build_dir = mod_root / "build"
    classes_dir = build_dir / "classes"
    if build_dir.exists():
        safe_rmtree(build_dir, [mod_root])

    sources = sorted(src_dir.rglob("*.java"))
    if not sources:
        raise ProbeModBuildError(f"No .java sources found under {src_dir}.")
    _run_javac(javac, classpath, sources, classes_dir)

    jar_path = repo_root / JAR_RELATIVE
    class_files = _write_deterministic_jar(classes_dir, jar_path)

    mission_check_dir = build_dir / "mission-check"
    mission_source = repo_root / MISSION_SOURCE_RELATIVE
    mission_ok = True
    mission_error = None
    if mission_source.is_file():
        try:
            _run_javac(javac, f"{classpath};{classes_dir}", [mission_source], mission_check_dir)
        except ProbeModBuildError as exc:
            mission_ok = False
            mission_error = str(exc)

    janino_status, janino_error = "SKIPPED", None
    if mission_source.is_file() and mission_ok:
        janino_status, janino_error = _janino_check(javac, core_dir, f"{classpath};{jar_path}", mod_root, MISSION_CLASS_NAME, build_dir)
        if janino_status == "FAIL":
            mission_ok = False
            mission_error = f"Janino (the game's runtime compiler) rejected the loose mission: {janino_error}"

    bounty_status, bounty_error = _bounty_check(javac, core_dir, classpath, classes_dir, jar_path, mod_root, build_dir, repo_root)
    if bounty_status == "FAIL":
        raise ProbeModBuildError(f"the loose bounty check {BOUNTY_CHECK_SOURCE_RELATIVE} does not compile: {bounty_error}")

    if not keep_build_dir:
        safe_rmtree(build_dir, [mod_root])

    return {
        "jar": str(jar_path),
        "class_count": len(class_files),
        "classes": class_files,
        "mission_source": str(mission_source),
        "mission_compiles": mission_ok,
        "mission_error": mission_error,
        "mission_janino": janino_status,
        "mission_janino_error": janino_error,
        "bounty_check": bounty_status,
    }


# Probe 0.3.2: the loose MagicLib bounty check (data/scripts/bfprobe/MagicBountyCheck.java) is compiled by the game only when
# MagicLib is enabled, so it is checked here with javac and Janino against the MagicLib jar beside --core's install
# (<core>/../mods/MagicLib/jars). SKIPPED when that jar is absent; a FAIL stops the build.
BOUNTY_CHECK_SOURCE_RELATIVE = Path("probe-mod") / "data" / "scripts" / "bfprobe" / "MagicBountyCheck.java"
BOUNTY_CHECK_CLASS_NAME = "data.scripts.bfprobe.MagicBountyCheck"


def _bounty_check(javac: Path, core_dir: Path, classpath: str, classes_dir: Path, jar_path: Path, mod_root: Path,
                  build_dir: Path, repo_root: Path) -> tuple[str, str | None]:
    source = repo_root / BOUNTY_CHECK_SOURCE_RELATIVE
    if not source.is_file():
        return "SKIPPED", None
    # A rig's starsector-core is a junction: look beside the path as given before following it to the real install.
    core = Path(core_dir).expanduser()
    mods_dirs = list(dict.fromkeys([core.absolute().parent / "mods", core.resolve().parent / "mods"]))
    magiclib = next((jar for mods in mods_dirs for jar in sorted(mods.glob("*/jars/MagicLib.jar"))), None)
    if magiclib is None:
        return "SKIPPED", f"no */jars/MagicLib.jar under {', '.join(map(str, mods_dirs))}"
    try:
        _run_javac(javac, f"{classpath};{classes_dir};{magiclib}", [source], build_dir / "bounty-check")
    except ProbeModBuildError as exc:
        return "FAIL", str(exc)
    status, error = _janino_check(javac, core_dir, f"{classpath};{jar_path};{magiclib}", mod_root, BOUNTY_CHECK_CLASS_NAME, build_dir)
    return ("PASS", None) if status == "PASS" else (status, error)


# The probe mission's icon is vanilla art (Fractal Softworks), so the public repo never carries it
# (.gitignore): the release copies it from the local starsector-core. A mission without its declared
# icon is a Fatal dialog at startup (PRB-MISSION-01).
VANILLA_MISSION_ICON = Path("data") / "missions" / "afistfulofcredits" / "icon.jpg"
PROBE_MISSION_ICON = Path("data") / "missions" / "bfprobe_combat" / "icon.jpg"


def install_release(repo_root: Path, core_dir: Path | None = None) -> dict[str, Any]:
    """Assemble the runtime-only release copy (mod_info + jar + data), no source/build files.

    `core_dir` (starsector-core) supplies the vanilla mission icon; required when the source tree lacks it.
    """
    repo_root = Path(repo_root).expanduser().resolve()
    mod_root = repo_root / MOD_ROOT_RELATIVE
    release_dir = repo_root / RELEASE_RELATIVE
    if release_dir.exists():
        safe_rmtree(release_dir, [repo_root])
    release_dir.mkdir(parents=True)

    shutil.copy2(mod_root / "mod_info.json", release_dir / "mod_info.json")

    jar_src = mod_root / "jars" / "bridgeforge-probe.jar"
    if not jar_src.is_file():
        raise ProbeModBuildError(f"{jar_src} not found; run build_probe_mod() first.")
    (release_dir / "jars").mkdir(parents=True, exist_ok=True)
    shutil.copy2(jar_src, release_dir / "jars" / "bridgeforge-probe.jar")

    # data/ is copied whole, MissionDefinition.java included: unlike src/, that loose
    # .java is a runtime artifact the game itself compiles (via Janino) when the mission
    # loads, exactly like a vanilla mission -- it is not a dev-only source file.
    data_src = mod_root / "data"
    data_dst = release_dir / "data"
    shutil.copytree(data_src, data_dst)

    icon_dst = release_dir / PROBE_MISSION_ICON
    icon_src = Path(core_dir).expanduser().resolve() / VANILLA_MISSION_ICON if core_dir else None
    if icon_src is not None and icon_src.is_file():
        shutil.copy2(icon_src, icon_dst)
    elif not icon_dst.is_file():
        safe_rmtree(release_dir, [repo_root])
        raise ProbeModBuildError(
            f"the probe mission needs {PROBE_MISSION_ICON.as_posix()} (vanilla art, not in the repo); "
            f"pass --core so it can be copied from {VANILLA_MISSION_ICON.as_posix()}"
        )

    return {"release_dir": str(release_dir)}
