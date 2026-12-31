"""`bridgeforge compile-check`: compile a mod's loose scripts against RC8 with javac and report every error.

Loose `data\\**.java` scripts are what Starsector actually compiles at startup -- with Janino, not
javac (see docs/BUG_CLASSES.md; live bug PRB-MISSION-02: Janino ignores generics and predates
lambdas). A javac PASS here is real evidence the sources are syntactically and API-wise sound
against RC8, but it does not prove Janino will accept them; `janino_gap_warnings` flags cheap,
purely textual signs of syntax Janino is known to reject, and `janino_note` restates the limit.

Read-only: everything compiles into a temporary directory that is removed afterward. Never
writes into a mod's working copy.
"""
from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .safeio import atomic_write_bytes
from bridgeforge.bytecode.java_toolchain import assemble_classpath, find_jdk, run_javac
from bridgeforge.loose_script_names import asked_by_place, declared_name, is_misplaced, place_name
from bridgeforge.scan.scan_javatext import _blank_java_comments

SCHEMA_VERSION = 1
JAVAC_ONLY = "JAVAC_ONLY"
UNKNOWN = "UNKNOWN"

# Cheap (regex, not a parser), comment-blanked signs of Java 8+ syntax Janino predates/rejects:
# a lambda, a method reference, the diamond operator, try-with-resources, multi-catch, `var`.
# False positives/negatives are expected; this is a warning, not a verdict.
#
# Version evidence (2026-09-15): RC8's starsector-core/janino.jar manifest
# (META-INF/MANIFEST.MF) reads `Implementation-Version: 2.7.8` (and `Bundle-Version: 2.7.8`) -- so
# RC8 runs Janino 2.7.8, not a later 3.x line. Janino's own changelog
# (https://janino-compiler.github.io/janino/changelog.html) dates every one of these constructs to
# releases well after 2.7.8: a diamond-operator test was added in 3.0.7 (2017-03-22), the
# try-with-resources statement was implemented in 3.0.9 (2018-08-23), and multi-catch parsing plus
# lambda/method-reference parsing were added in 3.0.13 (2019-06-23; lambda COMPILATION was still
# "NYI" there). `var` (a Java 10 feature) has no earlier claim at all. None of that is in 2.7.8, so
# every pattern below stays exactly as flagged -- there is no construct here Janino 2.7.8 is
# documented to accept; keep flagging all of them.
_JANINO_GAP_PATTERNS = (
    ("lambda", re.compile(r"(?:\)|\b[A-Za-z_$][\w$]*)\s*->\s*")),
    ("method-reference", re.compile(r"\b[A-Za-z_$][\w.$]*::\w+")),
    ("diamond-operator", re.compile(r"\bnew\s+[A-Za-z_$][\w.$]*<>\s*\(")),
    ("try-with-resources", re.compile(r"\btry\s*\(\s*(?:final\s+)?[A-Za-z_$][\w.$<>\[\]]*\s+\w+\s*=")),
    ("multi-catch", re.compile(r"\bcatch\s*\([^)]*\|[^)]*\)")),
    ("var-keyword", re.compile(r"(?:^|[;{}])\s*var\s+\w+\s*=")),
)


def discover_loose_scripts(root: Path) -> list[Path]:
    """Loose data/**.java scripts the game compiles at startup; skips disabled_files/.

    Sources under src/ or jars/src/ belong to a jar (compiled ahead of time, not by the game) and
    are deliberately excluded.
    """
    data_dir = root / "data"
    if not data_dir.is_dir():
        return []
    return sorted(path for path in data_dir.rglob("*.java") if "disabled_files" not in path.relative_to(root).parts)


def dependency_shadowed_scripts(root: Path, sources: list[Path], dependency_jars: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Loose scripts whose class a declared dependency's jar already compiles (ROADMAP P14 item 12).

    All mod jars share one classloader, so the game loads the dependency's class and skips the loose
    file ("already loaded (perhaps from jar file) ... skipping compilation"): the mod's edit does
    nothing. Found on Maelstrom Interstellar Imperium Unofficial Expansion (E8, 2026-09-20), whose two
    Titan scripts base Interstellar Imperium's II.jar shadows. Uses the same class-file walk and
    class-name rule as `verify-shadow`; the mod's own jars are `loose-script-shadowed-by-jar`'s job.
    """
    from bridgeforge.scan.scanner import _parse_class_file, iter_class_files_in_jars
    from .verify_shadow import script_class_name

    owners: dict[str, tuple[str, str]] = {}
    for dependency, jars in sorted(dependency_jars.items()):
        for jar, member, data in iter_class_files_in_jars([Path(jar) for jar in jars]):
            info = _parse_class_file(data)
            if info is not None and info.this_class:
                owners.setdefault(info.this_class.replace("/", "."), (dependency, f"{jar}!{member}"))
    shadowed = []
    for source in sources:
        class_name, _derived = script_class_name(source)
        if class_name in owners:
            dependency, supplied_by = owners[class_name]
            shadowed.append({"file": source.relative_to(root).as_posix(), "class": class_name, "dependency": dependency, "supplied_by": supplied_by})
    return shadowed


def vanilla_loose_scripts(vanilla_core: Path) -> list[Path]:
    """RC8's own loose data/**.java scripts (e.g. BaseSpawnPoint, hullmods -- ~116 in RC8).

    These are never in a jar: the game compiles them itself at startup, the same way it compiles a
    mod's loose scripts, and mod loose scripts routinely extend/reference them (a spawn point
    extending BaseSpawnPoint, say). Putting only the core JARs on the classpath is not enough to
    validate that; these sources have to be compiled alongside the mod's own for symbols to resolve,
    exactly like the real game's Janino classloader sees both.
    """
    data_dir = Path(vanilla_core).expanduser().resolve() / "data"
    if not data_dir.is_dir():
        return []
    return sorted(data_dir.rglob("*.java"))


# Per-process caches (ROADMAP-3 96.5 P3). Every compile-check compiled the core's loose scripts with the mod's (1.4 s of javac
# for RC7's 116, 2026-11-17) and the Janino harness (0.4 s), so revive's several scans paid both each time. They are compiled
# once per process into a folder this process made and removes at exit, keyed by javac and every input's size and time. Nothing
# is shared between processes, so a planted class in a shared temp folder (93.51) cannot be picked up.
_COMPANIONS: dict[tuple, tuple[Path, list, int]] = {}
_HARNESS: dict[tuple, Path] = {}
_CACHE_ROOT: list[Path] = []


def _cache_dir(name: str) -> Path:
    if not _CACHE_ROOT:
        import atexit
        import shutil

        root = Path(tempfile.mkdtemp(prefix="bf-compile-cache-"))
        atexit.register(shutil.rmtree, root, True)
        _CACHE_ROOT.append(root)
    return Path(tempfile.mkdtemp(prefix=name, dir=_CACHE_ROOT[0]))


def _stamp(paths: Sequence[Path | str]) -> tuple:
    stamps: list[tuple] = []
    for path in paths:
        try:
            info = Path(path).stat()
            stamps.append((str(path), info.st_size, info.st_mtime_ns))
        except OSError:
            stamps.append((str(path), None, None))
    return tuple(stamps)


def _compiled_companions(javac: Path, vanilla_core: Path, companions: list[Path]) -> tuple[Path, list, int]:
    """The core's loose scripts compiled against the core alone: (class folder, javac errors, javac return code). The game
    compiles them from the core, never with a mod's jars, and the folder goes last on the mod's classpath, so a jar class
    still beats a same-named loose script as in the game."""
    with tempfile.TemporaryDirectory(prefix="bf-core-only-") as empty:
        classpath = assemble_classpath(Path(empty), vanilla_core, None)
        key = (str(javac), str(Path(vanilla_core).resolve()), _stamp(companions), _stamp(classpath.core_jars))
        cached = _COMPANIONS.get(key)
        if cached is not None and cached[0].is_dir():
            return cached
        out = _cache_dir("companions-")
        run = run_javac(javac, classpath.classpath(), companions, out)
    _COMPANIONS[key] = (out, list(run.errors), run.returncode)
    return _COMPANIONS[key]


def _compiled_harness(javac: Path, janino_cp: str, jars: list[Path]) -> Path | None:
    key = (str(javac), _stamp([*jars, _JANINO_HARNESS]))
    cached = _HARNESS.get(key)
    if cached is not None and cached.is_dir():
        return cached
    out = _cache_dir("janino-harness-")
    if run_javac(javac, janino_cp, [_JANINO_HARNESS], out).returncode != 0:
        return None
    _HARNESS[key] = out
    return out


def _janino_gap_warnings(sources: list[Path], root: Path) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for source in sources:
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        hits = sorted({kind for kind, pattern in _JANINO_GAP_PATTERNS if pattern.search(text)})
        if hits:
            warnings.append({"file": str(source.relative_to(root)).replace("\\", "/"), "java8plus_syntax": hits})
    return warnings


_JANINO_JARS = ("janino.jar", "commons-compiler.jar")
_JANINO_HARNESS = Path(__file__).with_name("java") / "JaninoCheck.java"


def _names_to_ask(root: Path, sources: list[Path], vanilla_core: Path | None, provider_roots: list[Path] | None) -> tuple[dict[str, str], list[str]]:
    """({class name: relative file}, files nothing seems to ask for). A script whose package does not match its folder is asked for by
    the name of its place when something in the mod does so, and Janino refuses it as the game would; asked for by its declared name it
    was never found, and that was a pass until 106.3. When nothing seems to ask for it, it is listed and has no verdict."""
    misplaced = [source for source in sources if is_misplaced(source, root)]
    asked = asked_by_place(root, misplaced, vanilla_core, provider_roots) if misplaced else set()
    names = {place_name(source, root) if source in misplaced else declared_name(source): source.relative_to(root).as_posix()
             for source in sources if source not in misplaced or source in asked}
    return names, [source.relative_to(root).as_posix() for source in misplaced if source not in asked]


def _never_loaded_reason(files: list[str], in_jar: list[str]) -> str:
    """Why a file nothing seems to ask for is no pass."""
    if not files:
        return ""
    more = f" and {len(files) - 5} more" if len(files) > 5 else ""
    return (f"{len(files)} script(s) declare another package than their folder's, and nothing found in the mod asks for them by their place; the "
            "game would refuse them if something did, and a name put together in code cannot be ruled out: "
            f"{', '.join(files[:5])}{more}" + (f" ({len(in_jar)} of them look like the source of a class the mod's jar has)" if in_jar else ""))


def _not_loaded_reason(not_loaded: dict[str, str]) -> str:
    """Why some scripts have no verdict, for the reader. A library that was not given is no fault of the script."""
    if not not_loaded:
        return ""
    shown = "; ".join(f"{rel} ({why})" for rel, why in sorted(not_loaded.items())[:5])
    more = f" and {len(not_loaded) - 5} more" if len(not_loaded) > 5 else ""
    return (f"{len(not_loaded)} script(s) could not be loaded outside the game, so neither accepted nor rejected (usually a library "
            f"that was not given): {shown}{more}")


def janino_compile(jdk_javac: Path, vanilla_core: Path | None, root: Path, sources: list[Path], classpath: str, work_dir: Path,
                   timeout: int = 600, skipped: set[str] | None = None, provider_roots: list[Path] | None = None) -> dict[str, Any]:
    """Compile loose scripts with RC8's own Janino (ROADMAP P15 item 22.1): the ground truth the
    `loose-script-janino-risk` pattern only guesses at. Source roots are the mod and the vanilla core
    (vanilla loose scripts resolve as the game's do); the parent classpath is javac's. Returns
    {"status": PASS|FAIL|NOT_LOADED|UNKNOWN|UNAVAILABLE, "failures": {relative file: message}, "checked": n, "not_loaded": {relative file:
    exception}, "never_loaded": [files whose package does not match their folder and that nothing seems to ask for]}. `checked` counts
    the scripts with a verdict. UNKNOWN: every script that is asked for compiles, and there are `never_loaded` ones."""
    import subprocess

    skipped = skipped or set()
    if vanilla_core is None:
        return {"status": "UNAVAILABLE", "reason": "no --vanilla-core, so no janino.jar", "failures": {}, "checked": 0}
    jars = [Path(vanilla_core) / name for name in _JANINO_JARS]
    if not all(jar.is_file() for jar in jars) or not _JANINO_HARNESS.is_file():
        return {"status": "UNAVAILABLE", "reason": "janino.jar / commons-compiler.jar not found in the vanilla core", "failures": {}, "checked": 0}
    if not sources:
        return {"status": "PASS", "failures": {}, "checked": 0}
    janino_cp = os.pathsep.join(str(jar) for jar in jars)
    harness_dir = _compiled_harness(jdk_javac, janino_cp, jars)
    if harness_dir is None:
        return {"status": "UNAVAILABLE", "reason": "could not compile the Janino harness", "failures": {}, "checked": 0}
    by_class, never_loaded = _names_to_ask(root, sources, vanilla_core, provider_roots)
    if not by_class:
        return _janino_verdict({"failures": {}, "checked": 0, "never_loaded": never_loaded})
    java = jdk_javac.with_name("java.exe" if jdk_javac.suffix.lower() == ".exe" else "java")
    command = [
        # -noverify as the game runs (RC8 vmparams and the rig's run-java25.bat, read 2026-09-27): without it
        # the JVM verifier rejects Janino bytecode the game loads fine (DNEEP, Osiris-Alliance VerifyError).
        str(java), "-noverify", "-cp", os.pathsep.join([janino_cp, str(harness_dir)]), "JaninoCheck",
    ]
    try:
        # In a file: a mod with a few hundred scripts passed the 32,767 characters of a Windows command line, and was never checked (106.3).
        with tempfile.TemporaryDirectory(prefix="bf-janino-") as folder:
            words = Path(folder) / "arguments.txt"
            atomic_write_bytes(words, "\n".join([os.pathsep.join([str(root), str(vanilla_core)]), ",".join(by_class), classpath]).encode("utf-8"))
            completed = subprocess.run([*command, f"@{words}"], capture_output=True, text=True, check=False, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError) as exc:  # the check did not happen; it is no fault of the mod (106.3 area 7)
        why = f"Janino did not finish within {timeout} s" if isinstance(exc, subprocess.TimeoutExpired) else f"Janino could not be started: {exc}"
        return {"status": "UNAVAILABLE", "reason": why, "failures": {}, "checked": 0}
    failures: dict[str, str] = {}
    not_loaded: dict[str, str] = {}
    seen = 0
    for line in completed.stdout.splitlines():
        if line.startswith("JANINO_OK"):
            seen += 1
        elif line.startswith("JANINO_LOAD "):
            seen += 1
            name, _, why = line[len("JANINO_LOAD "):].partition(" :: ")
            not_loaded[by_class.get(name, name)] = why.strip()
        elif line.startswith("JANINO_FAIL "):
            seen += 1
            name, _, message = line[len("JANINO_FAIL "):].partition(" :: ")
            own = by_class.get(name, name)
            # Janino compiles referenced loose classes on demand, so a failure can sit in another file
            # (Hiver-Swarm, 2026-09-27: HIVER_gen failed inside a sibling that needs undeclared LazyLib).
            # Blame the file the message names; drop it when javac already rejected that file.
            named = re.search(r"File '([^']+)'", message)
            if named:
                try:
                    other = Path(named.group(1)).resolve().relative_to(root).as_posix()
                except ValueError:
                    other = own
                if other != own:
                    if other in skipped:
                        continue
                    own = other
            failures[own] = message.strip()
    if seen < len(by_class):
        return {"status": "UNAVAILABLE", "reason": ("Janino harness stopped early: " + completed.stderr.strip())[:400], "failures": failures, "checked": seen - len(not_loaded),
                "not_loaded": not_loaded, "never_loaded": never_loaded}
    return _janino_verdict({"failures": failures, "checked": seen - len(not_loaded), "not_loaded": not_loaded, "never_loaded": never_loaded})


def _janino_verdict(found: dict) -> dict[str, Any]:
    """`found` with its status; a script that was not loaded, or that nothing seems to ask for, is neither a pass nor a failure of the
    mod (106.3 area 8)."""
    not_loaded, never_loaded = found.get("not_loaded") or {}, found.get("never_loaded") or []
    status = "FAIL" if found["failures"] else "NOT_LOADED" if not_loaded else UNKNOWN if never_loaded else "PASS"
    reasons = [_not_loaded_reason(not_loaded), _never_loaded_reason(never_loaded, found.get("never_loaded_in_jar") or [])]
    kept = {key: value for key, value in found.items() if key != "reason"}
    return {**kept, "status": status, **({"reason": "; ".join(filter(None, reasons))} if any(reasons) else {})}


def _status(mod_errors: list, janino: dict, game_compiles: bool) -> str:
    """PASS only when the game's own compiler had its say, or has none of these scripts to compile (a jar holds the class). A
    lambda is FAIL with Janino and was PASS without it (106.3 area 7)."""
    if mod_errors or janino["status"] == "FAIL" or janino.get("failures"):
        return "FAIL"
    if janino["status"] == "PASS" or not game_compiles:
        return "PASS"
    return UNKNOWN if janino["status"] == UNKNOWN else JAVAC_ONLY


def compile_loose_scripts(root: Path, vanilla_core: Path | None = None, jdk: Path | None = None, provider_roots: list[Path] | None = None) -> dict:
    """Compile a mod's loose scripts against RC8 with javac and the game's Janino; return a JSON-serialisable result. `status`:
    PASS, FAIL, JAVAC_ONLY (javac accepts them, Janino did not judge them all: see `janino.reason`), UNKNOWN (a script lies where the game
    would refuse it, and whether anything asks for it cannot be told: `janino.never_loaded`) or UNAVAILABLE (nothing was compiled).

    Written so the scanner (or anything else) can call this one function directly to get
    findings-ready data, without duplicating classpath/compile logic; it does not itself touch
    scanner.py or emit ScanResult findings.
    """
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"{root} is not an existing directory.")
    base = {"schema_version": SCHEMA_VERSION, "mode": "COMPILE_CHECK", "mod": str(root), "vanilla_core": str(vanilla_core) if vanilla_core else None}

    jdk_info = find_jdk(jdk)
    if jdk_info is None:
        return {
            **base, "status": "UNAVAILABLE",
            "reason": "No JDK found (checked --jdk, In operation/_rig/jdk-*, JAVA_HOME, PATH).",
            "files": [], "errors": [], "error_count": 0, "error_counts_by_kind": {}, "classpath": {}, "janino_gap_warnings": [],
        }

    sources = discover_loose_scripts(root)
    classpath_result = assemble_classpath(root, vanilla_core, provider_roots, loaded_only=True)
    base["jdk"] = {"home": str(jdk_info.home), "source": jdk_info.source}
    base["classpath"] = classpath_result.summary()

    if not sources:
        return {**base, "status": "PASS", "reason": "No loose scripts (data/**.java) found.", "files": [], "errors": [], "error_count": 0, "error_counts_by_kind": {}, "janino_gap_warnings": []}

    companions = vanilla_loose_scripts(vanilla_core) if vanilla_core is not None else []
    base["vanilla_loose_script_companions"] = len(companions)
    companion_dir, companion_errors, companion_rc = (_compiled_companions(jdk_info.javac, vanilla_core, companions)
                                                     if companions and vanilla_core is not None else (None, [], 0))
    mod_classpath = classpath_result.classpath() + (os.pathsep + str(companion_dir) if companion_dir else "")
    with tempfile.TemporaryDirectory(prefix="bf-compile-check-") as tmp:
        run = run_javac(jdk_info.javac, mod_classpath, sources, Path(tmp) / "classes")
        # Janino only for scripts javac accepted and the game actually compiles (not shadowed by a jar);
        # the rest already carry a javac error or never load.
        javac_failed = {str(error["file"]) for error in run.errors}
        from bridgeforge.scan.scanner import mod_jar_class_names as _jar_names

        _shadow = _jar_names(root)
        janino_sources = [source for source in sources if str(source) not in javac_failed
                          and ".".join(source.relative_to(root).with_suffix("").parts) not in _shadow]
        rejected = {Path(p).resolve().relative_to(root).as_posix() for p in javac_failed if Path(p).resolve().is_relative_to(root)}
        janino = janino_compile(jdk_info.javac, vanilla_core, root, janino_sources, classpath_result.classpath(), Path(tmp),
                                skipped=rejected, provider_roots=provider_roots)
        if janino.get("never_loaded"):
            in_jar = [rel for rel in janino["never_loaded"] if declared_name(root / rel) in _shadow]
            janino = _janino_verdict({**janino, "never_loaded_in_jar": in_jar}) if janino["status"] != "UNAVAILABLE" else janino

    # A loose script with the same class name as one already compiled into the mod's own jar never
    # actually gets Janino-compiled by the game (it loads the jar's class and skips the loose copy --
    # see scanner.mod_jar_class_names / the loose-script-shadowed-by-jar finding), so an
    # error in it here is not a real launch blocker. Real case (Thule-Legacy, 2026-09-22): its
    # TLPlugin.java references Nexerelin's package, an intentionally undeclared soft dependency (an
    # isModEnabled guard gates the only call), so it never compiles clean without declaring Nexerelin
    # hard-required -- but the shipped jar's own, unrelated TLPlugin.class is what the game actually
    # loads, so this was reporting a compile-check FAIL for a script that can't block the game.
    from bridgeforge.scan.scanner import mod_jar_class_names

    mod_source_paths = {str(source) for source in sources}
    # mod_jar_class_names re-reads every jar; call it once for the whole mod, not once per source
    # (a per-source call here made compile-check quadratic in loose-script count on a big mod).
    jar_classes = mod_jar_class_names(root)
    shadowed_source_paths = {
        str(source) for source in sources
        if ".".join(source.relative_to(root).with_suffix("").parts) in jar_classes
    }
    all_mod_errors = [error for error in run.errors if error["file"] in mod_source_paths]
    if not run.success and not all_mod_errors:
        # javac failed and no script can be blamed: nothing was compiled, so neither PASS nor a mod's error (2026-12-23).
        return {**base, "status": "UNAVAILABLE", "reason": f"javac failed without naming a script of this mod: {run.why}",
                "files": [source.relative_to(root).as_posix() for source in sources], "errors": [], "error_count": 0,
                "error_counts_by_kind": {}, "javac_returncode": run.returncode, "vanilla_companion_errors": run.errors,
                "janino_gap_warnings": []}
    mod_errors = [error for error in all_mod_errors if error["file"] not in shadowed_source_paths]
    shadowed_errors = [error for error in all_mod_errors if error["file"] in shadowed_source_paths]
    shadowed = dependency_shadowed_scripts(root, sources, classpath_result.dependency_jars)
    shadowed_files = {entry["file"] for entry in shadowed}
    shadowed_paths = {str(source) for source in sources if source.relative_to(root).as_posix() in shadowed_files}
    # The game never compiles a dependency-shadowed script, so its javac errors cannot fail a load.
    dependency_shadowed_errors = [error for error in run.errors if error["file"] in shadowed_paths]
    mod_errors = [error for error in mod_errors if error not in dependency_shadowed_errors]
    vanilla_errors = list(companion_errors) + [error for error in run.errors if error["file"] not in mod_source_paths]
    error_counts = Counter(str(error["kind"]) for error in mod_errors)
    shadowed_rel = {Path(p).relative_to(root).as_posix() for p in shadowed_paths}
    janino["failures"] = {rel: msg for rel, msg in janino["failures"].items() if rel not in shadowed_rel}
    janino["not_loaded"] = {rel: why for rel, why in (janino.get("not_loaded") or {}).items() if rel not in shadowed_rel}
    if janino["status"] in ("FAIL", "NOT_LOADED"):
        janino = _janino_verdict(janino)
    return {
        **base,
        "status": _status(mod_errors, janino, any(str(s) not in shadowed_source_paths | shadowed_paths for s in sources)),
        "janino": janino,
        "files": [str(source.relative_to(root)).replace("\\", "/") for source in sources],
        "errors": mod_errors,
        "error_count": len(mod_errors),
        "error_counts_by_kind": dict(error_counts),
        "javac_returncode": run.returncode or companion_rc,
        # Errors in a jar-shadowed loose script: real evidence the source is stale/RC8-incompatible,
        # but never a launch blocker (see the comment above) - not counted in status/error_count.
        "jar_shadowed_errors": shadowed_errors,
        "shadowed_by_dependency": shadowed,
        "shadowed_file_errors": dependency_shadowed_errors,
        # Should normally be empty: these are RC8's own loose scripts, compiled only so the mod's
        # scripts can resolve symbols from them (see vanilla_loose_scripts()). A non-empty list here
        # is a red flag about the reference --vanilla-core/classpath, not about the mod.
        "vanilla_companion_errors": vanilla_errors,
        "janino_gap_warnings": _janino_gap_warnings(sources, root),
        "janino_note": (
            "PASS reflects javac, not the game's runtime compiler (Janino): javac accepts Java syntax Janino "
            "predates and rejects at load time (generics, lambdas, diamond, try-with-resources, multi-catch, "
            "var). A javac PASS with janino_gap_warnings entries is not proof the flagged file loads cleanly."
        ),
    }
