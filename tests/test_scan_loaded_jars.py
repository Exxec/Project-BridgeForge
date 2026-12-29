"""What the game loads (mod_info.json's "jars" array only, RC8-94), damaged jars, and the core a scan compares with (ROADMAP-3 106.3)."""
from __future__ import annotations

import io
import json
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.linkage import jar_classes
from bridgeforge.models import TargetProfile
from bridgeforge.report import render_markdown
from bridgeforge.scan.scan_core import reference_cores
from bridgeforge.scan.scanner import scan_mod
from bridgeforge.verify_shadow import verify_shadow
from tests.support import resolved_temp_dir, stub_core
from tests.support import write_text as _write
from tests.test_rc8_bytecode_checks import build_class_file, write_jar

LAMBDA = "package data.scripts;\npublic class P { Runnable r = () -> { }; }"


def _mod(root: Path, jars: object = None, **more: object) -> Path:
    info = {"id": "m", "name": "M", "version": "1", "gameVersion": "0.98a", **({} if jars is None else {"jars": jars}), **more}
    _write(root / "mod_info.json", json.dumps(info))
    return root


def _ids(result, *wanted: str) -> list[str]:
    return sorted(f.id for f in result.findings if f.id in wanted)


class UnlistedJarTests(unittest.TestCase):
    SHADOW = ("loose-script-shadowed-by-jar", "loose-script-janino-risk", "jar-not-listed")

    def _scan(self, root: Path, jars: object):
        mod = _mod(root / "mod", jars)
        _write(mod / "data" / "scripts" / "P.java", LAMBDA)
        write_jar(mod / "jars" / "m.jar", {"data/scripts/P.class": build_class_file("data/scripts/P", extra_class_refs=("java/io/File",))})
        return scan_mod(mod)

    def test_an_unlisted_jar_shadows_nothing_and_is_named(self) -> None:
        for jars in (None, [], ["jars/gone.jar"], "jars/m.jar"):
            with self.subTest(jars=jars), resolved_temp_dir() as root:
                result = self._scan(root, jars)
                self.assertEqual(_ids(result, *self.SHADOW), ["jar-not-listed", "loose-script-janino-risk"])
                self.assertEqual([f.evidence for f in result.findings if f.id == "jar-not-listed"], [["jars/m.jar"]])
                self.assertNotIn("data.scripts.P", result.compiled_class_names)
                # The findings about the jar's classes are kept.
                self.assertEqual(_ids(result, "script-sandbox-forbidden-api"), ["script-sandbox-forbidden-api"])

    def test_a_listed_jar_shadows_the_script(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(_ids(self._scan(root, ["jars/m.jar"]), *self.SHADOW), ["loose-script-shadowed-by-jar"])

    def test_a_spare_jar_beside_a_listed_one_is_not_reported(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, ["jars/m.jar"])
            write_jar(mod / "jars" / "m.jar", {"m/A.class": build_class_file("m/A")})
            write_jar(mod / "jars" / "old.jar", {"m/A.class": build_class_file("m/A")})
            self.assertEqual(_ids(scan_mod(mod), "jar-not-listed"), [])

    def test_a_class_only_in_a_dependencys_unlisted_jar_shadows_nothing(self) -> None:
        for listed, expected in ((None, ["loose-script-janino-risk"]), (["jars/dep.jar"], ["loose-script-janino-risk"]),
                                 (["jars/dep.jar", "old/backup.jar"], ["loose-script-shadowed-by-dependency-jar"])):
            with self.subTest(listed=listed), resolved_temp_dir() as root:
                dep = _mod(root / "mods" / "dep", listed, id="dep")
                write_jar(dep / "jars" / "dep.jar", {"d/A.class": build_class_file("d/A")})
                write_jar(dep / "old" / "backup.jar", {"data/scripts/P.class": build_class_file("data/scripts/P")})
                mod = _mod(root / "mod", dependencies=[{"id": "dep"}])
                _write(mod / "data" / "scripts" / "P.java", LAMBDA)
                result = scan_mod(mod, provider_roots=[root / "mods"])
                self.assertEqual(_ids(result, "loose-script-janino-risk", "loose-script-shadowed-by-dependency-jar"), expected)

    def test_compile_checks_classpath_holds_only_jars_the_game_loads(self) -> None:
        from bridgeforge.bytecode.java_toolchain import assemble_classpath

        with resolved_temp_dir() as root:
            mod = _mod(root / "mod")
            write_jar(mod / "jars" / "m.jar", {"m/A.class": build_class_file("m/A")})
            self.assertEqual(assemble_classpath(mod, None, [root / "none"], loaded_only=True).mod_jars, [])
            self.assertEqual(len(assemble_classpath(mod, None, [root / "none"]).mod_jars), 1)  # a rebuild may still use it

    def test_compile_check_asks_for_the_jars_the_game_loads(self) -> None:
        from bridgeforge import compile_check

        with resolved_temp_dir() as root:
            mod = _mod(root / "mod")
            _write(mod / "data" / "scripts" / "P.java", "package data.scripts;\npublic class P { m.A a; }")
            write_jar(mod / "jars" / "m.jar", {"m/A.class": build_class_file("m/A")})
            with mock.patch.object(compile_check, "assemble_classpath", side_effect=RuntimeError("stop here")) as asked, self.assertRaises(RuntimeError):
                compile_check.compile_loose_scripts(mod, stub_core(root / "core"))
        self.assertTrue(asked.call_args.kwargs.get("loaded_only"))

    def test_verify_shadow_answers_as_the_game_does(self) -> None:
        for jars, expected in (([], "NOT_SHADOWED"), (["jars/m.jar"], "SHADOWED")):
            with self.subTest(jars=jars), resolved_temp_dir() as root:
                mod = _mod(root, jars)
                _write(mod / "data" / "scripts" / "P.java", LAMBDA)
                write_jar(mod / "jars" / "m.jar", {"data/scripts/P.class": build_class_file("data/scripts/P")})
                self.assertEqual(verify_shadow([mod / "data/scripts/P.java"], [mod])["results"][0]["status"], expected)


def _corrupt(jar: Path, entry: str) -> None:
    """Break the compressed bytes of one entry, leaving the directory as it is."""
    with zipfile.ZipFile(jar) as archive:
        info = archive.getinfo(entry)
    data = bytearray(jar.read_bytes())
    start = info.header_offset + 30 + len(entry)
    data[start:start + 12] = b"\xff" * 12
    jar.write_bytes(bytes(data))


class DamagedJarTests(unittest.TestCase):
    def _jar(self, mod: Path) -> Path:
        jar = mod / "jars" / "m.jar"
        jar.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("m/A.class", build_class_file("m/A"))
            archive.writestr("m/Z.class", build_class_file("m/Z", extra_class_refs=("java/io/File",)))
        return jar

    def test_a_corrupt_deflate_stream_ends_only_its_entry(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, ["jars/m.jar"])
            jar = self._jar(mod)
            _corrupt(jar, "m/A.class")
            self.assertEqual(sorted(jar_classes(jar)), ["m/Z"])
            result = scan_mod(mod)
        self.assertEqual(_ids(result, "jar-entry-unreadable", "script-sandbox-forbidden-api"), ["jar-entry-unreadable", "script-sandbox-forbidden-api"])

    def test_a_bad_crc_does_not_hide_the_classes_after_it_from_linkage(self) -> None:
        with resolved_temp_dir() as root:
            jar = root / "m.jar"
            with zipfile.ZipFile(jar, "w", zipfile.ZIP_STORED) as archive:
                archive.writestr("m/A.class", build_class_file("m/A", extra_class_refs=("m/MARKER",)))
                archive.writestr("m/Z.class", build_class_file("m/Z"))
            jar.write_bytes(jar.read_bytes().replace(b"m/MARKER", b"m/MARKEX"))
            self.assertEqual(sorted(jar_classes(jar)), ["m/Z"])

    def test_a_class_the_checks_cannot_read_is_said(self) -> None:
        broken = build_class_file("m/Odd")
        broken = broken[:10] + b"\x63" + broken[11:]  # a constant tag no class file has
        with resolved_temp_dir() as root:
            mod = _mod(root, ["jars/m.jar"])
            write_jar(mod / "jars" / "m.jar", {"m/Odd.class": broken, "m/Fine.class": build_class_file("m/Fine"), "m/._Fine.class": b"\x00\x05\x16\x07macOS file"})
            found = [f for f in scan_mod(mod).findings if f.id == "jar-class-not-parsed"]
        self.assertEqual([(f.classification, f.evidence) for f in found], [("UNKNOWN", ["m.Odd"])])

    def test_a_multi_release_copy_for_a_newer_java_is_not_the_mods_bytecode_level(self) -> None:
        def at(major: int) -> bytes:
            data = build_class_file("m/A")
            return data[:6] + major.to_bytes(2, "big") + data[8:]

        with resolved_temp_dir() as root:
            mod = _mod(root, ["jars/m.jar"])
            write_jar(mod / "jars" / "m.jar", {"m/A.class": at(52), "META-INF/versions/21/m/A.class": at(65), "META-INF/versions/11/m/A.class": at(55)})
            result = scan_mod(mod, TargetProfile("0.98.x", 17))
            self.assertEqual(result.jars[0]["class_file_majors"], [52, 55])
            self.assertEqual(_ids(result, "target-bytecode-exceeds-profile"), [])
            self.assertEqual(result.compiled_class_names, {"m.A"})
            write_jar(mod / "jars" / "m.jar", {"m/A.class": at(65)})
            self.assertEqual(_ids(scan_mod(mod, TargetProfile("0.98.x", 17)), "target-bytecode-exceeds-profile"), ["target-bytecode-exceeds-profile"])


class GivenCoreTests(unittest.TestCase):
    def test_a_folder_that_is_no_core_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root / "mod")
            _write(mod / "data" / "x.csv", "id\n")
            stub_core(root / "game" / "starsector-core")
            for core, reason in ((root / "typo", "does not exist"), (root / "game", "is an install folder"), (mod, "not a starsector-core")):
                with self.subTest(core=core.name), self.assertRaisesRegex(ValueError, reason):
                    scan_mod(mod, vanilla_core=core)

    def test_the_command_line_refuses_a_core_without_the_api_jar(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root / "mod")
            _write(root / "core" / "data" / "x.csv", "id\n")
            for command in (["scan", str(mod), "--output", str(root / "out")], ["finding-stats", str(root)]):
                err = io.StringIO()
                with redirect_stderr(err), redirect_stdout(io.StringIO()):
                    code = main([*command, "--vanilla-core", str(root / "core")])
                self.assertEqual(code, 2, command)
                self.assertIn("no starfarer.api.jar", err.getvalue())
            stub_core(root / "core")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["scan", str(mod), "--output", str(root / "out"), "--vanilla-core", str(root / "core")]), 0)

    def test_the_report_says_when_no_core_was_used(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root / "mod")
            without, with_core = scan_mod(mod), scan_mod(mod, vanilla_core=stub_core(root / "core"))
        self.assertIn("- Not checked: No game core was given", render_markdown(without))
        self.assertNotIn("Not checked", render_markdown(with_core))
        self.assertIn(str(root / "core"), render_markdown(with_core))
        self.assertEqual(with_core.manifest()["notes"], [])


class ReferenceInstallTests(unittest.TestCase):
    API = "com/fs/starfarer/api/impl/campaign/events/OldEvent.class"

    def _scan(self, root: Path, state: Path):
        mod = _mod(root / "mod", ["jars/m.jar"])
        write_jar(mod / "jars" / "m.jar", {self.API: build_class_file(self.API[:-6])})
        with mock.patch("bridgeforge.paths.state_dir", return_value=state):
            return scan_mod(mod, vanilla_core=stub_core(root / "Games" / "RC10" / "starsector-core"))

    def test_the_configured_folder_is_used(self) -> None:
        with resolved_temp_dir() as root:
            old = stub_core(root / "elsewhere" / "Starsector7.2" / "starsector-core")
            write_jar(old / "starfarer.api.jar", {self.API: b""})
            _write(root / "state" / "reference-installs.json", json.dumps({"folder": str(root / "elsewhere")}))
            result = self._scan(root, root / "state")
        self.assertEqual(_ids(result, "retired-vanilla-class-copy"), ["retired-vanilla-class-copy"])
        self.assertEqual(result.notes, [])

    def test_no_reference_install_is_said_for_a_mod_it_matters_to(self) -> None:
        with resolved_temp_dir() as root:
            result = self._scan(root, root / "state")
            self.assertEqual(_ids(result, "retired-vanilla-class-copy"), [])
            self.assertEqual(len(result.notes), 1)
            self.assertIn("OldEvent", result.notes[0])
            plain = scan_mod(_mod(root / "plain"), vanilla_core=root / "Games" / "RC10" / "starsector-core")
            self.assertEqual(plain.notes, [])

    def test_a_malformed_configuration_is_an_error(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "reference-installs.json", "[]")
            with mock.patch("bridgeforge.paths.state_dir", return_value=root), self.assertRaisesRegex(ValueError, "reference-installs.json"):
                reference_cores(root / "game" / "starsector-core")


class SecurityManagerTests(unittest.TestCase):
    def test_the_calls_are_found(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root)
            _write(mod / "src" / "A.java", "class A { Object s = System.getSecurityManager(); }")
            _write(mod / "src" / "B.java", "class B { Object s; }")
            self.assertEqual([f.file for f in scan_mod(mod).findings if f.id == "security-manager"], ["src/A.java"])


if __name__ == "__main__":
    unittest.main()
