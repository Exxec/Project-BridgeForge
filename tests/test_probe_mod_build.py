"""The probe's Java: checked without the game by any JDK (CI has no game jar and never may), built for real where the target core is."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from bridgeforge.bytecode.jar_audit import _resolve_jar_classes, parse_constant_pool, referenced_class_names
from bridgeforge.probe.probe_mod_build import ProbeModBuildError, build_probe_mod, install_release
from bridgeforge.scan.scan_javatext import _blank_java_comments
from bridgeforge.scan.scan_sandbox import sandbox_forbidden
from tests.support import javac_path, resolved_temp_dir, target_core_or_why

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE_MOD = REPO_ROOT / "probe-mod"
TARGET_CORE, NO_CORE = target_core_or_why()
JAVAC = javac_path()


def java_sources(root: Path) -> list[Path]:
    return [p for p in sorted(root.rglob("*.java")) if not {"releases", "build"} & set(p.relative_to(root).parts)]


def misnamed(sources: list[Path]) -> list[str]:
    """Sources whose file name is not their top class's, or whose folder is not their package's: the game loads a class by both."""
    bad = []
    for source in sources:
        code = _blank_java_comments(source.read_text(encoding="utf-8"), True)
        top = re.search(r"\b(?:class|interface|enum|record)\s+(\w+)", code)
        package = re.search(r"^\s*package\s+([\w.]+)\s*;", code, re.MULTILINE)
        folders = package.group(1).split(".") if package else []
        if top is None or top.group(1) != source.stem or list(source.parent.parts[-len(folders):]) != folders:
            bad.append(source.name)
    return bad


def errors_without_the_game(sources: list[Path], out: Path) -> list[str]:
    """javac's errors with no game jar on the classpath, less those the missing jars explain: a package or an imported class that is
    not there, and `@Override` in a class whose parent is not there. What stays is the probe's own: syntax, a call to a probe method that is
    gone, a wrong type between the probe's classes and the JDK's. A wrong call into the game's API is not seen here."""
    done = subprocess.run([str(JAVAC), "-encoding", "UTF-8", "-proc:none", "-XDrawDiagnostics", "-XDshould-stop.ifError=ATTR",
                           "-Xmaxerrs", "100000", "-nowarn", "-cp", str(out), "-d", str(out), *map(str, sources)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    texts = {source.name: "" for source in sources}
    for source in sources:
        texts[source.name] += source.read_text(encoding="utf-8")
    own = {match for text in texts.values() for match in re.findall(r"^\s*package\s+([\w.]+)\s*;", text, re.MULTILINE)}
    imported = {name: {leaf for package, leaf in re.findall(r"^\s*import\s+(?:static\s+)?([\w.]+)\.(\w+)\s*;", text, re.MULTILINE)
                       if package not in own} for name, text in texts.items()}
    found = []
    for line in done.stderr.splitlines():
        match = re.match(r"(?P<file>\w+\.java):\d+:\d+: (?P<code>compiler\.err\.[\w.]+)(?:: (?P<rest>.*))?", line)
        if match is None:
            if "compiler.err" in line:
                found.append(line)
            continue
        code, rest = match["code"], match["rest"] or ""
        missing = re.match(r"kindname\.(?:class|variable), (\w+)", rest)
        if (code == "compiler.err.doesnt.exist" and rest not in own) or code == "compiler.err.method.does.not.override.superclass":
            continue
        if code.startswith("compiler.err.cant.resolve") and missing and missing[1] in imported[match["file"]]:
            continue
        found.append(line)
    if done.returncode not in (0, 1):  # javac itself failed: its own words, not an empty list
        found.append(f"javac exit {done.returncode}: {done.stderr[-500:]}")
    return found


class ProbeSourcesTests(unittest.TestCase):
    """106.3 area 9: the build below needs the game, so on CI and in every worktree a probe that did not parse passed all the tests."""

    def test_every_probe_source_is_named_as_its_class(self) -> None:
        self.assertGreater(len(java_sources(PROBE_MOD)), 30)
        self.assertEqual(misnamed(java_sources(PROBE_MOD)), [])

    @unittest.skipUnless(JAVAC, "needs a JDK")
    def test_the_probe_compiles_as_far_as_it_can_without_the_game(self) -> None:
        with resolved_temp_dir() as out:
            self.assertEqual(errors_without_the_game(java_sources(PROBE_MOD), out), [])

    @unittest.skipUnless(JAVAC, "needs a JDK")
    def test_a_broken_probe_is_noticed(self) -> None:
        breaks = {"syntax": ("ProbeLog.java", "class ProbeLog {", "class ProbeLog { int broken = ;"),
                  "renamed class": ("ProbeFiles.java", "class ProbeFiles", "class ProbeFilesX"),
                  "lost method": ("ProbeLog.java", "void start(", "void startX(")}
        for name, (file, old, new) in breaks.items():
            with self.subTest(name), resolved_temp_dir() as root:
                shutil.copytree(PROBE_MOD / "src", root / "src")
                source = next((root / "src").rglob(file))
                text = source.read_text(encoding="utf-8")
                self.assertIn(old, text)
                source.write_text(text.replace(old, new), encoding="utf-8")
                (root / "out").mkdir()
                self.assertNotEqual(errors_without_the_game(java_sources(root / "src"), root / "out"), [])
                self.assertEqual(misnamed(java_sources(root / "src")), ["ProbeFiles.java"] if name == "renamed class" else [])


@unittest.skipUnless(JAVAC and TARGET_CORE, f"needs a JDK and the target core: {NO_CORE or 'no JDK found'}")
class ProbeModBuildTests(unittest.TestCase):
    """The real build, in a copy: it writes the jar, and `install_release` the release that `probe-config --install` ships into rigs."""

    def setUp(self) -> None:
        folder = resolved_temp_dir()
        self.repo = folder.__enter__()
        self.addCleanup(folder.__exit__, None, None, None)
        shutil.copytree(PROBE_MOD, self.repo / "probe-mod", ignore=shutil.ignore_patterns("releases", "build", "*.jar"))
        self.jdk = Path(JAVAC).parent.parent

    def test_build_compiles_and_produces_a_sandbox_clean_deterministic_jar(self) -> None:
        result = build_probe_mod(self.repo, self.jdk, TARGET_CORE)
        self.assertTrue(result["mission_compiles"], result.get("mission_error"))
        # The game compiles the loose mission with Janino, not javac (PRB-MISSION-02).
        self.assertEqual(result["mission_janino"], "PASS", result.get("mission_error"))
        self.assertGreater(result["class_count"], 0)

        jar_path = Path(result["jar"])
        self.assertEqual(jar_path.parents[2], self.repo)

        # Deterministic: building twice from identical sources must produce byte-identical jars.
        first_hash = hashlib.sha256(jar_path.read_bytes()).hexdigest()
        build_probe_mod(self.repo, self.jdk, TARGET_CORE)
        self.assertEqual(first_hash, hashlib.sha256(jar_path.read_bytes()).hexdigest())

        # Sandbox-clean: the game's script classloader forbids java.lang.reflect.*, java.io.File* and java.nio.file.* at class load; the
        # scanner's own class-file parser (as in `jar-audit`) shows that none of the compiled classes reference them.
        classes = _resolve_jar_classes(jar_path, None, "probe jar")
        self.assertGreater(len(classes), 0)
        flagged = [(name, bad) for name, data in classes.items()
                   if (bad := sandbox_forbidden(referenced_class_names(parse_constant_pool(data)), data))]
        self.assertEqual(flagged, [])

    def test_install_release_assembles_runtime_only_copy(self) -> None:
        build_probe_mod(self.repo, self.jdk, TARGET_CORE)
        release_dir = Path(install_release(self.repo, TARGET_CORE)["release_dir"])
        self.assertTrue(release_dir.is_relative_to(self.repo))
        # Every vanilla mission ships mission_text.txt and icon.jpg; a missing one is a Fatal dialog at startup (PRB-MISSION-01).
        for name in ("mod_info.json", "jars/bridgeforge-probe.jar", "data/missions/mission_list.csv",
                     *(f"data/missions/bfprobe_combat/{file}" for file in ("MissionDefinition.java", "mission_text.txt", "icon.jpg"))):
            self.assertTrue((release_dir / name).is_file(), name)
        # Runtime-only: no source tree, no build scratch dir.
        self.assertFalse((release_dir / "src").exists())
        self.assertFalse((release_dir / "build").exists())


class ProbeModBuildErrorTests(unittest.TestCase):
    def test_missing_javac_raises(self) -> None:
        with resolved_temp_dir() as directory, self.assertRaises(ProbeModBuildError):
            build_probe_mod(REPO_ROOT, directory / "not-a-jdk", directory)


if __name__ == "__main__":
    unittest.main()
