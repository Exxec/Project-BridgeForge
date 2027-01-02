"""Review 106.3 area 8, the Java code: a class that was not judged is no pass, a faction that is not there is said, a lost entity is seen."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge import compile_check as check
from bridgeforge.loose_script_names import asked_by_place, is_misplaced
from tests.support import javac_path, resolved_temp_dir, write_text as _write

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "probe-mod" / "src" / "com" / "bridgeforge" / "probe"
# The probe's own classes need the game's interfaces, which no repository may hold: these tests run where the game is installed.
GAME_CORE = Path("C:/Games/Starsector-0.98.5a-RC10/starsector-core")

# As much of Janino as the harness uses: it finds a file by the name's path, refuses one that declares another class, and
# reads a static field of a game class by reflection.
JANINO = {
    "org/codehaus/janino/Refused.java": "package org.codehaus.janino; public class Refused extends RuntimeException { public Refused(String m) { super(m); } }",
    "org/codehaus/janino/JavaSourceClassLoader.java": """package org.codehaus.janino;
import java.io.File;
import java.nio.file.Files;
public class JavaSourceClassLoader extends ClassLoader {
    private final File[] roots;
    public JavaSourceClassLoader(ClassLoader parent, File[] roots, String encoding) { super(parent); this.roots = roots; }
    @Override public Class<?> loadClass(String name) throws ClassNotFoundException {
        for (File root : roots) {
            File file = new File(root, name.replace('.', '/') + ".java");
            if (!file.isFile()) continue;
            String text;
            try { text = new String(Files.readAllBytes(file.toPath()), "UTF-8"); } catch (java.io.IOException e) { throw new ClassNotFoundException(name, e); }
            if (text.contains("NEEDS_LIBRARY")) throw new NoClassDefFoundError("lib/Missing");
            if (text.contains("READS_GAME_FIELD")) {
                try { getParent().loadClass("game.Holder").getField("F").get(null); } catch (ReflectiveOperationException e) { throw new Refused(e.toString()); }
            }
            String own = name.substring(0, name.lastIndexOf('.'));
            if (!text.contains("package " + own + ";")) throw new Refused("File '" + file + "' does not declare a class with the same name");
            return String.class;
        }
        throw new ClassNotFoundException(name);
    }
}""",
}
GAME = {
    "com/fs/starfarer/api/SettingsAPI.java": "package com.fs.starfarer.api; public interface SettingsAPI { String getString(String k); int getInt(String k); }",
    "com/fs/starfarer/api/Global.java": """package com.fs.starfarer.api; public class Global { private static SettingsAPI s;
        public static SettingsAPI getSettings() { return s; } public static void setSettings(SettingsAPI v) { s = v; } }""",
    "game/Holder.java": "package game; public class Holder { static int n = com.fs.starfarer.api.Global.getSettings().getInt(\"x\"); public static final String F = \"f\" + n; }",
}


def _compile(javac: str, folder: Path, sources: dict[str, str], classpath: str = "") -> Path:
    for name, text in sources.items():
        _write(folder / "src" / name, text)
    out = folder / "classes"
    out.mkdir(parents=True, exist_ok=True)
    done = subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-nowarn", "-cp", classpath or str(out), "-d", str(out),
                           *(str(folder / "src" / name) for name in sources)], capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    return out


def _jar(classes: Path, jar: Path) -> None:
    jar.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(jar, "w") as archive:
        for path in sorted(classes.rglob("*.class")):
            archive.write(path, path.relative_to(classes).as_posix())


class LooseScriptVerdictTests(unittest.TestCase):
    """Fault 1. Each of these was JANINO_OK, "initializer not run offline"."""

    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _judge(self, files: dict[str, str]) -> dict:
        with resolved_temp_dir() as root:
            core, mod = root / "core", root / "mod"
            _jar(_compile(self.javac, root / "janino", JANINO), core / "janino.jar")
            (core / "commons-compiler.jar").write_bytes((core / "janino.jar").read_bytes())
            _jar(_compile(self.javac, root / "game", GAME), core / "starfarer.api.jar")
            _write(mod / "mod_info.json", '{"id": "m"}')
            for name, text in files.items():
                _write(mod / name, text)
            return check.janino_compile(Path(self.javac), core, mod, check.discover_loose_scripts(mod), str(core / "starfarer.api.jar"), root)

    def test_a_script_that_needs_a_library_that_was_not_given_is_neither_a_pass_nor_a_failure(self) -> None:
        found = self._judge({"data/hullmods/Good.java": "package data.hullmods; class Good {}",
                             "data/hullmods/Lib.java": "package data.hullmods; class Lib {} // NEEDS_LIBRARY"})
        self.assertEqual((found["status"], found["checked"], found["failures"]), ("NOT_LOADED", 1, {}))
        self.assertEqual(found["not_loaded"], {"data/hullmods/Lib.java": "java.lang.NoClassDefFoundError: lib/Missing"})
        self.assertIn("1 script(s) could not be loaded outside the game, so neither accepted nor rejected", found["reason"])
        self.assertEqual(check._status([], found, True), check.JAVAC_ONLY)

    def test_a_refused_script_stays_a_failure_beside_one_that_was_not_loaded(self) -> None:
        found = self._judge({"data/scripts/plugins/Bad.java": "package data.other; class Bad {}",
                             "data/hullmods/Lib.java": "package data.hullmods; class Lib {} // NEEDS_LIBRARY"})
        self.assertEqual((found["status"], sorted(found["failures"]), sorted(found["not_loaded"])),
                         ("FAIL", ["data/scripts/plugins/Bad.java"], ["data/hullmods/Lib.java"]))

    def test_a_game_class_that_reads_the_settings_when_it_starts_does_not_stop_the_verdict(self) -> None:
        found = self._judge({"data/hullmods/Good.java": "package data.hullmods; class Good {} // READS_GAME_FIELD"})
        self.assertEqual((found["status"], found["checked"], found["not_loaded"]), ("PASS", 1, {}))

    def test_a_script_in_the_wrong_folder_fails_only_when_something_asks_for_it_by_its_place(self) -> None:
        wrong = "package data.scripts.other; class Wrong {}"
        named = self._judge({"data/hullmods/Wrong.java": wrong, "data/hullmods/hull_mods.csv": "id,script\nx,data.hullmods.Wrong\n"})
        self.assertEqual(named["status"], "FAIL")
        self.assertIn("does not declare a class with the same name", named["failures"]["data/hullmods/Wrong.java"])
        left = self._judge({"data/hullmods/Wrong.java": wrong, "data/hullmods/hull_mods.csv": "id,script\n#x,data.hullmods.Wrong\n"})
        self.assertEqual((left["status"], left["never_loaded"], left["checked"]), ("UNKNOWN", ["data/hullmods/Wrong.java"], 0))
        self.assertIn("a name put together in code cannot be ruled out: data/hullmods/Wrong.java", left["reason"])
        self.assertEqual((check._status([], left, True), check._status(["e"], left, True)), (check.UNKNOWN, "FAIL"))

    def test_every_way_the_game_comes_to_a_misplaced_script_is_a_failure(self) -> None:
        wrong, hullmod = "package data.scripts.other; class Wrong {}", "data/hullmods/Wrong.java"
        asks = 'package data.scripts; class A { String u = "http://x", v = "data.hullmods.Wrong"; }'
        cases = {
            "a rules.csv command": ({"data/scripts/rulecmd/Cmd.java": wrong, "data/config/settings.json": '{"ruleCommandPackages":["data.scripts.rulecmd"]}',
                                     "data/campaign/rules.csv": "id,trigger,conditions,script\na,Open,,Cmd $x\n"}, "data/scripts/rulecmd/Cmd.java"),
            "a row with a # in a name": ({hullmod: wrong, "data/hullmods/hull_mods.csv": "name,script\nCannon #2,data.hullmods.Wrong\n"}, hullmod),
            "a # in a JSON string": ({hullmod: wrong, "data/config/settings.json": '{"color":"#ff0000", "plugins":{"x":"data.hullmods.Wrong"}}'}, hullmod),
            "a start-up folder in capitals": ({"data/scripts/Plugins/Wrong.java": wrong}, "data/scripts/Plugins/Wrong.java"),
            "a name after a URL": ({hullmod: wrong, "data/scripts/A.java": asks}, hullmod),
            "a package that lacks data": ({hullmod: "package hullmods; class Wrong {}", "data/hullmods/hull_mods.csv": "id,script\nx,data.hullmods.Wrong\n"}, hullmod),
            "a start-up script whose package lacks data": ({"data/scripts/plugins/Wrong.java": "package scripts.plugins; class Wrong {}"}, "data/scripts/plugins/Wrong.java"),
        }
        for name, (files, script) in cases.items():
            with self.subTest(name):
                found = self._judge(files)
                self.assertEqual((found["status"], list(found["failures"]), found["never_loaded"]), ("FAIL", [script], []))

    def test_a_name_put_together_in_code_leaves_the_script_unknown(self) -> None:
        found = self._judge({"data/hullmods/Wrong.java": "package data.other; class Wrong {}",
                             "data/scripts/A.java": 'package data.scripts; class A { String n = "data.hullmods." + "Wrong"; }'})
        self.assertEqual((found["status"], found["checked"], found["never_loaded"]), ("UNKNOWN", 1, ["data/hullmods/Wrong.java"]))

    def test_the_core_names_rule_command_packages_too(self) -> None:
        with resolved_temp_dir() as root:
            script = root / "mod" / "data" / "cmds" / "Cmd.java"
            _write(script, "package other; class Cmd {}")
            _write(root / "mod" / "data" / "campaign" / "rules.csv", "id,trigger,conditions,script\na,Open,!Cmd,\n")
            _write(root / "core" / "data" / "config" / "settings.json", '{"ruleCommandPackages":["data.cmds"]}')
            self.assertEqual((asked_by_place(root / "mod", [script], root / "core"), asked_by_place(root / "mod", [script])), ({script}, set()))

    def test_an_unknown_script_is_said_by_compile_check_the_scan_and_the_draft(self) -> None:
        from bridgeforge.models import ScanResult, TargetProfile
        from bridgeforge.revival_report_draft import _compile_texts
        from bridgeforge.scan import cmd_scan
        from bridgeforge.scan.scanner import _apply_janino_outcome

        with resolved_temp_dir() as root:
            core, mod = root / "core", root / "mod"
            _jar(_compile(self.javac, root / "janino", JANINO), core / "janino.jar")
            (core / "commons-compiler.jar").write_bytes((core / "janino.jar").read_bytes())
            _jar(_compile(self.javac, root / "game", GAME), core / "starfarer.api.jar")
            _jar(_compile(self.javac, root / "own", {"lib/Source.java": "package lib; public class Source {}"}), mod / "jars" / "m.jar")
            _write(mod / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
            _write(mod / "data" / "lib" / "Source.java", "package lib; public class Source {}")
            _write(mod / "data" / "hullmods" / "Wrong.java", "package data.other; class Wrong {}")
            outcome = check.compile_loose_scripts(mod, vanilla_core=core, jdk=Path(self.javac).parents[1], provider_roots=[])
        self.assertEqual((outcome["status"], outcome["error_count"]), ("UNKNOWN", 0), outcome)
        self.assertEqual(outcome["janino"]["never_loaded_in_jar"], ["data/lib/Source.java"])
        self.assertIn("1 of them look like the source of a class the mod's jar has", outcome["janino"]["reason"])
        self.assertTrue(_compile_texts(outcome, "B")[0].startswith("UNKNOWN (javac and"))
        with mock.patch("bridgeforge.compile_check.compile_loose_scripts", return_value=outcome), redirect_stdout(io.StringIO()) as out:
            code = cmd_scan._run_compile_check(mock.Mock(mod=mod, api_diff=None, json=False))
        self.assertEqual(code, 1)
        self.assertIn("UNKNOWN data/hullmods/Wrong.java: its package does not match", out.getvalue())
        result = ScanResult(input_path=Path("x"), target=TargetProfile())
        for name in ("data/hullmods/Wrong.java", "data/hullmods/Good.java"):
            result.add(id="loose-script-janino-risk", category="scripts", severity="high", classification="REVIEW", confidence="HEURISTIC", explanation="guess", file=name)
        _apply_janino_outcome(Path("."), result, {**outcome["janino"], "checked": 1})
        self.assertEqual([(f.id, f.classification, f.file) for f in result.findings], [
            ("loose-script-janino-risk", "REVIEW", "data/hullmods/Wrong.java"), ("loose-script-never-asked-for", "UNKNOWN", None)])
        self.assertEqual(result.findings[1].evidence, ["data/hullmods/Wrong.java", "data/lib/Source.java (the mod's jar has this class)"])

    def test_the_scan_says_which_scripts_were_not_judged_and_keeps_their_guess(self) -> None:
        from bridgeforge.models import ScanResult, TargetProfile
        from bridgeforge.scan.scanner import _apply_janino_outcome

        result = ScanResult(input_path=Path("x"), target=TargetProfile())
        for name in ("a", "b"):
            result.add(id="loose-script-janino-risk", category="scripts", severity="high", classification="REVIEW", confidence="HEURISTIC", explanation="guess", file=name)
        _apply_janino_outcome(Path("."), result, {"status": "NOT_LOADED", "checked": 1, "failures": {}, "not_loaded": {"b": "Error: x"}, "reason": "why"})
        self.assertEqual([(f.id, f.file) for f in result.findings], [("loose-script-janino-risk", "b"), ("loose-script-janino-not-run", None)])
        self.assertEqual(result.findings[1].classification, "UNKNOWN")
        self.assertIn("not-loaded:b: Error: x", result.findings[1].evidence)

    @unittest.skipUnless(os.name == "nt", "the probe is built on Windows only (javac.exe, java.exe)")
    def test_the_probe_build_gives_a_script_every_core_jar_and_tells_not_loaded_from_failed(self) -> None:
        from bridgeforge.probe import probe_mod_build as build

        with resolved_temp_dir() as root:
            core = root / "core"
            _jar(_compile(self.javac, root / "janino", JANINO), core / "janino.jar")
            (core / "commons-compiler.jar").write_bytes((core / "janino.jar").read_bytes())
            _jar(_compile(self.javac, root / "game", GAME), core / "other.jar")
            _write(root / "m" / "p" / "Game.java", "package p; class Game {} // READS_GAME_FIELD")
            _write(root / "m" / "p" / "Lib.java", "package p; class Lib {} // NEEDS_LIBRARY")
            with mock.patch.object(build.subprocess, "run", side_effect=subprocess.run) as ran:
                verdicts = [build._janino_check(Path(self.javac), core, "", root / "m", f"p.{name}", root / "w")[0] for name in ("Game", "Lib", "Absent")]
        self.assertIn("-noverify", ran.call_args.args[0])  # as the game runs: the verifier refuses bytecode of Janino's that the game loads
        self.assertEqual(verdicts, ["PASS", "NOT_LOADED", "NOT_LOADED"])

    @unittest.skipUnless(os.name == "nt", "the probe is built on Windows only (javac.exe, java.exe)")
    def test_the_probe_build_does_not_compile_the_sources_a_library_jar_holds(self) -> None:
        from bridgeforge.probe import probe_mod_build as build

        with resolved_temp_dir() as root:
            jar = root / "lib.jar"
            _jar(_compile(self.javac, root / "lib", {"lib/A.java": "package lib; public class A {}"}), jar)
            with zipfile.ZipFile(jar, "a") as archive:
                info = zipfile.ZipInfo("lib/A.java", date_time=(2099, 1, 1, 0, 0, 0))
                archive.writestr(info, "package lib; import not.There; public class A {}")
            _write(root / "B.java", "class B extends lib.A {}")
            build._run_javac(Path(self.javac), str(jar), [root / "B.java"], root / "out")
            self.assertTrue((root / "out" / "B.class").is_file())


class PlaceTests(unittest.TestCase):
    def test_the_whole_path_is_the_package_and_letter_case_is_no_mismatch(self) -> None:
        with resolved_temp_dir() as root:
            for path, package, misplaced in (("data/missions/arswp_tester/M.java", "data.missions.ARSWP_tester", False), ("data/hullmods/X.java", "data.hullmods", False),
                                             ("data/com/fs/X.java", "com.fs", True), ("data/hullmods/Y.java", "data.scripts", True), ("data/hullmods/Z.java", "", True)):
                _write(root / path, f"/* package not.this; */\n{f'package {package};' if package else ''}\nclass X {{}}")
                self.assertEqual(is_misplaced(root / path, root), misplaced, path)

    def test_what_the_game_loads_by_place(self) -> None:
        with resolved_temp_dir() as root:
            sources = {name: root / name for name in (
                "data/scripts/world/Gen.java", "data/scripts/world/deep/No.java", "data/missions/one/MissionDefinition.java",
                "data/missions/two/MissionDefinition.java", "data/hullmods/InJar.java", "data/hullmods/Imported.java", "data/hullmods/Readme.java")}
            for path in sources.values():
                _write(path, "package elsewhere; class X {}")
            _write(root / "data/missions/mission_list.csv", "mission\nOne\n#two\n")
            _write(root / "data/scripts/User.java", "package data.scripts; import data.hullmods.Imported; // data.hullmods.Readme\nclass User {}")
            _write(root / "data/readme.txt", "data.hullmods.Readme")
            _write(root / "mod_info.json", '{"id": "m", "jars": ["jars/m.jar"]}')
            (root / "jars").mkdir()
            with zipfile.ZipFile(root / "jars" / "m.jar", "w") as jar:
                jar.writestr("m/A.class", b"\xca\xfe\xba\xbe data.hullmods.InJar")
            asked = asked_by_place(root, list(sources.values()))
        self.assertEqual(sorted(name for name, path in sources.items() if path in asked),
                         ["data/hullmods/Imported.java", "data/hullmods/InJar.java", "data/missions/one/MissionDefinition.java", "data/scripts/world/Gen.java"])


class ReaderTests(unittest.TestCase):
    """The Python that reads the probe's lines, new and old."""

    def test_an_older_probes_tally_is_read_as_before_and_named(self) -> None:
        from bridgeforge.exercised import hollow_mods, parse_exercised, tally_note

        line = "BF-PROBE|{}|exercised|mod=m|hulls_built=0,fleets=1"
        self.assertEqual(hollow_mods(parse_exercised(line.format("0.3.19"))), [])
        self.assertIn("probe 0.3.9", tally_note(line.format("0.3.9")) or "")
        self.assertIsNone(tally_note(line.format("0.3.20")))
        self.assertIsNone(tally_note("nothing"))
        twice = f"{line}\n{line.replace('fleets=1', 'fleets=0')}"  # the fleet was built, and could not be built later
        self.assertEqual(hollow_mods(parse_exercised(twice.format("0.3.20", "0.3.20"))), ["m"])
        self.assertEqual(hollow_mods(parse_exercised(twice.format("0.3.19", "0.3.19"))), [])

    def test_record_and_report_show_the_note_and_every_mods_warnings(self) -> None:
        from argparse import Namespace

        from bridgeforge.probe import cmd_probe_group as cmd
        from bridgeforge.probe.probe_record import group_report

        head = "1 [Thread-3] INFO  com.bridgeforge.probe.ProbeLog  - BF-PROBE|0.3.20|"
        lines = ["content-ids|OK|all-content|checked=1 failed=0", "hullmod-descriptions|WARN|its_mod|mod=m java.lang.NoSuchMethodError: gone",
                 "hullmod-descriptions|WARN|all-hullmods|checked=1 failed=1", "faction-fleet-gen|WARN|its_faction|not checked", "faction-fleet-gen|WARN|its_faction|not checked",
                 "fleet-presence|WARN|pirates|0 fleets"]
        config = {"group_members": {"m": {"factions": ["its_faction"]}, "other": {}}}
        with resolved_temp_dir() as root:
            _write(root / "log", "\n".join(head + line for line in lines))
            report = group_report(root / "log", config)
            _write(root / "log", "\n".join(head + line.replace("|WARN|", "|FAIL|") for line in lines[:3]))
            alone = group_report(root / "log", {"group_members": {"m": {}}})
        self.assertEqual({mod: (row["verdict"], row.get("warnings")) for mod, row in report["members"].items()}, {
            "m": ("PASS", ["hullmod-descriptions|its_mod|mod=m java.lang.NoSuchMethodError: gone", "faction-fleet-gen|its_faction|not checked"]), "other": ("PASS", None)})
        self.assertEqual((report["unattributed_warnings"], report["unattributed"]), (["fleet-presence|pirates|0 fleets"], []))
        self.assertEqual((alone["members"]["m"]["verdict"], len(alone["members"]["m"]["failures"]), alone["unattributed"]), ("FAIL", 1, []))
        inputs = {"config": b"{}", "source": "s", "enabled": None}
        recorded = {"recorded": ["m"], "probe_version": "v", "archived": [], "skipped": [], "exercised_note": "old counts",
                    "probe_warnings": {"m": report["members"]["m"]["warnings"], "": ["w"] * 12}}
        with mock.patch("bridgeforge.run_manifest.run_inputs", return_value=inputs), redirect_stdout(io.StringIO()) as out, \
                mock.patch("bridgeforge.probe.probe_record.accepted_probe_findings", return_value={}), \
                mock.patch("bridgeforge.probe.probe_record.group_report", return_value=report), mock.patch("bridgeforge.probe.probe_record.record_group", return_value=recorded):
            cmd._probe_report(Namespace(config=None, log=Path("log"), json=False), Path("q"), Path("rig"))
            said = out.getvalue()
            cmd._probe_record(Namespace(test_id="T", archive=False, refresh=False, accept=False, note=None, observe_exit=False, json=False), Path("q"), Path("rig"))
        for text in ("      (warning, not a failure) hullmod-descriptions|its_mod", "  (group) (warning, not a failure) fleet-presence|pirates"):
            self.assertIn(text, said)
        said = out.getvalue()[len(said):]
        for text in ("Note: old counts", "  m: (warning, not a failure) faction-fleet-gen|its_faction", "  (group): and 2 more warning(s)"):
            self.assertIn(text, said)

    def test_a_faction_file_is_patched_under_the_factions_id(self) -> None:
        from bridgeforge.probe.probe_config import _mod_patched_faction_ids

        with resolved_temp_dir() as root:
            for name in ("persean_league", "remnants", "hegemony"):
                _write(root / "data" / "world" / "factions" / f"{name}.faction", "{}")
            self.assertEqual(_mod_patched_faction_ids(root), ["hegemony", "persean", "remnant"])

    def test_freezes_reach_the_performance_summary(self) -> None:
        from bridgeforge.campaign_perf import campaign_perf_summary

        def summary(*days: str) -> dict:
            with resolved_temp_dir() as root:
                _write(root / "log", "\n".join(f"BF-PROBE|v|campaign-perf|INFO|{day},fleets_here=0,fleets_busiest=0,busiest=" for day in days))
                return campaign_perf_summary(root / "log") or {}

        smooth = "day=1|frames=100,mean_ms=16.00,p95_ms=17.00,max_ms=20.00,gaps=0,longest_gap_ms=0.00"
        frozen = "day=2|frames=0,mean_ms=0.00,p95_ms=0.00,max_ms=0.00,gaps=3,longest_gap_ms=5004.25"
        new = summary(smooth, frozen)
        self.assertEqual((new["gaps"], new["gap_days"], new["longest_gap_ms"], new["mean_ms"], new["days"]), (3, [2], 5004.25, 16.0, 2))
        old = summary("day=1|frames=1,mean_ms=1.00,p95_ms=1.00,max_ms=1.00,gaps=2")
        self.assertEqual((old["gaps"], old["longest_gap_ms"]), (2, None))  # there were gaps, and nobody measured them
        self.assertEqual(summary(smooth)["longest_gap_ms"], 0.0)

    def test_the_hint_names_what_a_reload_lost(self) -> None:
        from bridgeforge.probe.cmd_probe_group import reload_next_step
        from bridgeforge.save.save_fingerprint import parse_fingerprint

        log = "\n".join(["BF-PROBE|0.3.20|fingerprint|WARN|diff|section=systems;system=Alpha;only_before=Alpha,x;only_after=Alpha,y;custom_lost=wreck;custom_added=none",
                         "BF-PROBE|0.3.20|fingerprint|WARN|diff|section=systems;system=Beta;only_before=none;only_after=Beta;custom_lost=none;custom_added=none",
                         "BF-PROBE|0.3.20|fingerprint|FAIL|compare|equal=false;diff=systems;sections=8"])
        block = parse_fingerprint(log)
        hint = reload_next_step(Path("rig"), "T", block)
        self.assertEqual([row["system"] for row in block["systems_differing"]], ["Alpha", "Beta"])
        self.assertIn("Alpha lost wreck, gained none; Beta lost none", hint)
        self.assertNotIn("RC8-41", hint)

    def test_a_cut_reload_text_is_never_harmless(self) -> None:
        from bridgeforge.save.save_fingerprint import SECTIONS, parse_fingerprint, reload_next_step

        def log(version: str, *lines: str, equal: bool = False) -> dict:
            digests = [f"INFO|phase={p}|section={s};fnv={p if s == 'systems' and not equal else 0}" for p in ("before", "after") for s in SECTIONS]
            end = "INFO|compare|equal=true;diff=;sections=8" if equal else "FAIL|compare|equal=false;diff=systems;sections=8"
            return parse_fingerprint("\n".join(f"BF-PROBE|{version}|fingerprint|{line}" for line in (*digests, *lines, end)))

        note = "WARN|diff|section=systems;note=the stored text was cut"
        cut = log("0.3.20", note)
        self.assertEqual((cut["cut"], cut["probe_version"], cut["equal"]), (["systems"], "0.3.20", False))
        self.assertFalse(log("0.3.20", note, equal=True)["equal"])
        self.assertTrue(log("0.3.20", equal=True)["equal"])
        self.assertIn("The stored text of systems was cut", reload_next_step(Path("r"), "T", cut))
        for version, old in (("0.3.20", False), ("0.4", False), ("dev", False), ("0.3.19", True)):
            self.assertEqual("RC8-41" in reload_next_step(Path("r"), "T", log(version)), old, version)
        rows = [f"WARN|diff|section=systems;system=S{i};only_before=a;only_after=b;custom_lost=x;custom_added=none" for i in range(6)]
        many = log("0.3.20", *rows, "WARN|diff|section=systems;more_systems=10;ids=T1,T2", "WARN|not-compared|kind=junk;before=30;after=3")
        self.assertEqual(many["more_systems"], 10)
        hint = reload_next_step(Path("r"), "T", many)
        self.assertIn("; and 11 more", hint)
        self.assertIn("WARN fewer after the reload, of what is only counted: kind=junk;before=30;after=3", hint)

    def test_the_duels_last_line_counts_every_frame(self) -> None:
        from bridgeforge.duel_run import parse_duel_log, summarise

        row = summarise(parse_duel_log("BF-DUEL|a|SECOND|t=1.0 avgMs=16.0 maxMs=20.0 hulks=1 ships=2\n"
                                       "BF-DUEL|a|END|t=9.0 worstAfterKillMs=900.5 peakHulks=40 peakShips=8 reason=time-cap"))["a"]
        self.assertEqual((row["worst_after_destruction_ms"], row["peak_hulks"], row["peak_ships"]), (900.5, 40, 8))

    def test_a_probestop_duel_leaves_the_next_run_at_round_one(self) -> None:
        from contextlib import nullcontext

        from bridgeforge import duel_run

        with resolved_temp_dir() as rig:
            counter = rig / "saves" / "common" / "bf_probe_combat_round.data"
            left = []
            for only in (("probestop",), ("seeker",)):
                _write(counter, "1")
                _write(rig / "log", "")
                with mock.patch.object(duel_run, "install_duel_mod"), mock.patch.object(duel_run.dataclasses, "replace", side_effect=lambda hands, **_k: hands), \
                        mock.patch.object(duel_run.lr, "running_game", return_value=nullcontext((rig / "log", mock.Mock(), 0))), \
                        mock.patch.object(duel_run.lr, "wait_for", return_value=False):
                    duel_run.run_duel(rig, "T", only=only)
                left.append(counter.exists())
        self.assertEqual(left, [False, True])

    def test_a_half_parsed_source_is_marked(self) -> None:
        from bridgeforge.bytecode.java_ast import analyze_sources

        if javac_path() is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            _write(root / "Good.java", "class Good { void a() { b(); } }")
            _write(root / "Half.java", "import x.Y;\nclass Half { void a() { b( } }")
            facts = analyze_sources(root)
        self.assertEqual({(fact["file"], fact["line"]) for fact in facts if fact["kind"] == "syntax_error"}, {("Half.java", 2)})
        self.assertIn("x.Y", [fact["value"] for fact in facts])

    def test_the_scan_names_a_half_parsed_source(self) -> None:
        from bridgeforge.models import TargetProfile
        from bridgeforge.scan.scanner import scan_mod

        if javac_path() is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            _write(root / "mod_info.json", '{"id": "m"}')
            _write(root / "src" / "Half.java", "class Half { void a() { b( } }")
            _write(root / "disabled_files" / "Off.java", "class Off { void a() { b( } }")
            found = [f for f in scan_mod(root, TargetProfile()).findings if f.id == "source-ast-unavailable"]
        self.assertEqual([(f.classification, f.evidence) for f in found], [("UNKNOWN", ["src/Half.java"])])

    def test_the_build_says_when_the_mission_was_not_judged(self) -> None:
        from bridgeforge.rig import cmd_rig

        result = {"jar": "j", "class_count": 1, "mission_compiles": True, "mission_janino": "NOT_LOADED", "mission_janino_error": "JANINO_LOAD x :: y"}
        with mock.patch.object(cmd_rig, "build_probe_mod", return_value=result), redirect_stdout(io.StringIO()) as out:
            cmd_rig._run_build_probe_mod(mock.Mock(install_release=False, json=False))
        self.assertIn("Mission not judged by Janino: JANINO_LOAD x :: y", out.getvalue())


TEXT_DRIVER = """package com.bridgeforge.probe;
public class TextDriver {
    public static void main(String[] a) {
        System.out.println(ProbeText.clean("a\\r\\nb\\rc\\nd|e\\u0085f\\u2028g\\u000bh"));
        System.out.println(ProbeText.differences("a\\nb\\nc", "a\\nd"));
        for (String s : ProbeText.systemDifferences("A;planets=1;custom=x,x,y\\nB;planets=1;custom=\\nC;planets=1;custom=", "A;planets=1;custom=x,y\\nC;planets=2;custom=z", false)) System.out.println(s);
        for (String s : ProbeText.systemDifferences("A;custom=x\\nB;cus", "A;custom=\\nB;custom=q\\nC;custom=r", true)) System.out.println("cut " + s);
        StringBuilder many = new StringBuilder();
        for (int i = 0; i < 60; i++) many.append("S").append(i).append(";custom=e\\n");
        java.util.List<String> all = ProbeText.systemDifferences(many.toString(), "", false);
        java.util.Map<String, Integer> was = new java.util.TreeMap<String, Integer>(), is = new java.util.TreeMap<String, Integer>();
        was.put("asteroids", 100); is.put("asteroids", 90); was.put("junk", 100); is.put("junk", 89); was.put("Odd", 9); is.put("Odd", 8); was.put("fleets", 9); was.put("expired", 9);
        System.out.println(ProbeText.fallenCounts(was, is));
        System.out.println(ProbeText.differences(new String(new char[301]).replace('\\0', 'x'), "").contains("x... (cut)"));
        System.out.println(all.size() + " " + all.get(all.size() - 1).substring(0, 20));
    }
}"""


class ProbeTextTests(unittest.TestCase):
    def test_log_text_and_the_reload_comparison(self) -> None:
        javac = javac_path()
        if javac is None:
            self.skipTest("no JDK found")
        with resolved_temp_dir() as root:
            classes = _compile(javac, root, {"ProbeText.java": (PROBE / "ProbeText.java").read_text(encoding="utf-8"), "TextDriver.java": TEXT_DRIVER})
            java = Path(javac).with_name("java.exe" if javac.lower().endswith(".exe") else "java")
            lines = subprocess.run([str(java), "-cp", str(classes), "com.bridgeforge.probe.TextDriver"], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(lines, [
            "a b c d/e f g h",
            "only_before=b;only_after=d;lines_only_before=2;lines_only_after=1",
            "system=A;only_before=A,planets=1,custom=x,x,y;only_after=A,planets=1,custom=x,y;custom_lost=x;custom_added=none",
            "system=B;only_before=B,planets=1,custom=;only_after=none;custom_lost=none;custom_added=none",
            "system=C;only_before=C,planets=1,custom=;only_after=C,planets=2,custom=z;custom_lost=none;custom_added=z",
            "cut system=A;only_before=A,custom=x;only_after=A,custom=;custom_lost=x;custom_added=none",
            "cut note=the stored text was cut, systems after its end were not compared one by one",
            "[kind=Odd;before=9;after=8, kind=junk;before=100;after=89]",
            "true",
            "51 more_systems=10;ids="])


# The members of MagicLib that MagicBountyCheck uses, and its cases: (flagship the fleet has, ships in the preset list).
BOUNTY = {
    "org/magiclib/bounty/MagicBountySpec.java": """package org.magiclib.bounty; public class MagicBountySpec {
        public String fleet_faction = "f"; public String fleet_flagship_variant = "boss"; public java.util.Map fleet_preset_ships = new java.util.HashMap(); public int fleet_min_FP; }""",
    "org/magiclib/bounty/MagicBountyLoader.java": "package org.magiclib.bounty; public class MagicBountyLoader { public static MagicBountySpec spec; public static MagicBountySpec getBountyData(String id) { return spec; } }",
    "org/magiclib/bounty/ActiveBounty.java": """package org.magiclib.bounty; public class ActiveBounty { public com.fs.starfarer.api.campaign.CampaignFleetAPI fleet; public java.util.List presets;
        public com.fs.starfarer.api.campaign.CampaignFleetAPI getFleet() { return fleet; } public java.util.List getPresetShipsInFleet() { return presets; } }""",
    "org/magiclib/bounty/MagicBountyCoordinator.java": """package org.magiclib.bounty; public class MagicBountyCoordinator { public static ActiveBounty next;
        public static MagicBountyCoordinator getInstance() { return new MagicBountyCoordinator(); } public ActiveBounty createActiveBounty(String id, MagicBountySpec s) { return next; } public void resetBounty(String id) { } }""",
    "com/bridgeforge/probe/BountyWorld.java": """package com.bridgeforge.probe;
import com.fs.starfarer.api.campaign.*; import com.fs.starfarer.api.combat.*; import com.fs.starfarer.api.fleet.FleetMemberAPI; import org.magiclib.bounty.*;
public class BountyWorld {
    static void play(String name, String named, String flagship, int presets) {
        MagicBountySpec spec = new MagicBountySpec(); spec.fleet_flagship_variant = named; spec.fleet_preset_ships.put("escort", 2);
        FleetMemberAPI ship = ProbeWorld.fake(FleetMemberAPI.class, "getHullId", flagship + "_hull", "getVariant", ProbeWorld.fake(ShipVariantAPI.class, "getHullVariantId", flagship));
        ActiveBounty active = new ActiveBounty(); active.presets = java.util.Collections.nCopies(presets, ship);
        active.fleet = ProbeWorld.fake(CampaignFleetAPI.class, "getFlagship", ship, "getFaction", ProbeWorld.fake(FactionAPI.class, "getId", "f"), "getFleetData", ProbeWorld.fake(FleetDataAPI.class));
        MagicBountyLoader.spec = spec; MagicBountyCoordinator.next = active;
        new data.scripts.bfprobe.MagicBountyCheck().check("m", name);
    }
    public static void main(String[] a) {
        ProbeWorld.begin();
        play("healthy", "boss", "boss", 3); play("other-flagship", "boss", "escort", 3); play("one-lost", "boss", "boss", 2);
        play("unnamed", null, "escort", 2); play("unnamed-lost", null, "escort", 1);
    }
}""",
}


@unittest.skipUnless((GAME_CORE / "starfarer.api.jar").is_file(), f"needs the game's API at {GAME_CORE}")
class ProbeInAMadeUpCampaignTests(unittest.TestCase):
    """The probe's own classes in the campaign of tests/java/ProbeWorld.java."""

    @classmethod
    def setUpClass(cls) -> None:
        import tempfile

        javac = javac_path()
        if javac is None:
            raise unittest.SkipTest("no JDK found")
        cls._folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._folder.cleanup)
        cls.classes = Path(cls._folder.name)
        cls.classpath = os.pathsep.join([str(cls.classes), *(str(jar) for jar in sorted(GAME_CORE.glob("*.jar")))])
        done = subprocess.run([javac, "-encoding", "UTF-8", "-proc:none", "-nowarn", "--release", "17", "-sourcepath", "", "-cp", cls.classpath,
                               "-d", str(cls.classes), *map(str, sorted(PROBE.glob("*.java"))), str(ROOT / "tests" / "java" / "ProbeWorld.java")],
                              capture_output=True, text=True)
        if done.returncode:
            raise AssertionError(done.stderr)
        cls.java = str(Path(javac).with_name("java.exe"))

    def _play(self, scenario: str, first: Path | None = None) -> list[str]:
        done = subprocess.run([self.java, "-cp", os.pathsep.join([*([str(first)] if first else []), self.classpath]), "com.bridgeforge.probe.ProbeWorld", scenario], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return [m[0] for m in re.finditer(r"(?:SAY |BF-PROBE\|).*", done.stdout)]

    def test_a_healthy_reload_is_equal_and_every_lost_entity_is_named(self) -> None:
        from bridgeforge.save.save_fingerprint import parse_fingerprint

        text = "\n".join(self._play("reload"))
        first, rest = text.split("SAY healthy")
        healthy, rest = rest.split("SAY lost")
        lost, old = rest.split("SAY old")
        self.assertIn("|not-compared|phase=before;asteroids=2;expired=1;junk=1;hyperspace=not_covered", first)
        self.assertTrue(parse_fingerprint(healthy)["equal"], healthy)
        self.assertEqual(parse_fingerprint(healthy)["not_compared_fell"], ["kind=asteroids;before=2;after=1", "kind=junk;before=1;after=0"])
        block = parse_fingerprint(lost)
        self.assertEqual((block["equal"], block["diff_sections"]), (False, ["mod", "systems"]))  # Beta is the mod's, by its display name
        self.assertEqual([(row["system"], row["custom_lost"]) for row in block["systems_differing"]], [("Alpha", "wreck"), ("Beta", "gate")])
        self.assertIn("|skip|stored fingerprint has format 1", old)
        self.assertFalse(parse_fingerprint(old)["compare_observed"])

    def test_a_scenario_goes_on_after_a_reload_and_says_what_it_did_not_change(self) -> None:
        first, rest = "\n".join(self._play("scenario")).split("SAY reloaded")
        again, old = rest.split("SAY old-save")
        self.assertIn("scenario|INFO|step=damage_player_module|result=ok", first)
        self.assertIn("scenario|WARN|step=damage_player_module|result=out-of-range", first)
        self.assertEqual(again.count("skipped-after-reload"), 2)
        self.assertIn("SAY set module 2", again)
        self.assertNotIn("SAY set", old)  # a save of an older probe: nothing is repeated
        self.assertEqual(old.count("skipped-after-reload"), 3)

    def test_a_config_that_cannot_be_read_does_not_end_the_run_early(self) -> None:
        lines = self._play("done")
        self.assertIn("SAY first round, marker false", lines)
        self.assertIn("SAY second round, marker true", lines)
        self.assertTrue(any("|done|manifest_id=M X|" in line for line in lines), lines)
        self.assertIn("SAY marker false", self._play("doneUnknown"))

    def test_the_probe_names_the_version_its_mod_info_states(self) -> None:
        # 0.3.21 was built and played with the logs still saying 0.3.20 (104.74).
        probe = Path(__file__).resolve().parents[1] / "probe-mod"
        declared = json.loads((probe / "mod_info.json").read_text(encoding="utf-8"))["version"]
        self.assertIn(f'VERSION = "{declared}"', (probe / "src/com/bridgeforge/probe/ProbeLog.java").read_text(encoding="utf-8"))

    def test_only_what_was_answered_is_counted_and_a_missing_faction_is_said(self) -> None:
        text = "\n".join(self._play("tally"))
        self.assertIn("faction-fleet-gen|WARN|gone|not checked", text)
        self.assertIn("faction-fleet-gen|INFO|elsewhere|not checked", text)
        self.assertIn("faction-fleet-gen|INFO|hegemony|not checked: the mod has its own file for this vanilla faction", text)
        self.assertIn("hullmod-descriptions|FAIL|bad|mod=m1 java.lang.NoSuchMethodError", text)  # one mod, though the config is a group's
        self.assertIn("hullmod-descriptions|WARN|percent|mod=m1 its description cannot be formatted (java.util.", text)
        for hullmod, section in (("page", "addPostDescriptionSection"), ("smod", "addSModSection")):  # RC8-110: the Codex has no ship to give
            self.assertIn(f"hullmod-descriptions|FAIL|{hullmod}|mod=m1 its Codex page is an error line: {section} without a ship threw java.lang.NullPointerException", text)
        self.assertNotIn("|hidden|", text)  # the two the Codex does not show are not asked for a page
        self.assertNotIn("|untold|", text)
        self.assertIn("all-hullmods|checked=7 failed=3", text)
        self.assertRegex(text, r"exercised\|mod=m1\|.*fleets=0,classes=0,hullmods=4,")
        self.assertIn("hullmod-descriptions|WARN|bad|mod=m1", "\n".join(self._play("tallyOfTwo")))

    def test_every_stage_counts_what_worked_and_takes_it_out_when_it_no_longer_does(self) -> None:
        from bridgeforge.exercised import parse_exercised

        factory = "com/fs/starfarer/api/impl/campaign/fleets/FleetFactoryV3.java"
        stub = """package com.fs.starfarer.api.impl.campaign.fleets; import com.fs.starfarer.api.campaign.*; import com.bridgeforge.probe.ProbeFleet;
public class FleetFactoryV3 { public static CampaignFleetAPI createFleet(FleetParamsV3 p) { return ProbeFleet.make(); } }"""
        maker = """package com.bridgeforge.probe; import com.fs.starfarer.api.campaign.*;
public class ProbeFleet { public static CampaignFleetAPI make() { return ProbeWorld.fake(CampaignFleetAPI.class, "getFleetData", ProbeWorld.fake(FleetDataAPI.class, "getNumMembers", ProbeWorld.FLEET_SHIPS)); } }"""
        stubs = _compile(str(javac_path()), self.classes / "fleets", {factory: stub, "com/bridgeforge/probe/ProbeFleet.java": maker}, self.classpath)
        first, later = "\n".join(self._play("stages", stubs)).split("SAY later")
        kinds = ("classes", "variants_resolved", "wings_resolved", "missions", "fleets", "submarkets")
        self.assertEqual([parse_exercised(first)["m1"][kind] for kind in kinds], [2, 3, 2, 1, 1, 1], first)
        self.assertEqual([parse_exercised(first + later)["m1"][kind] for kind in kinds], [1, 2, 0, 1, 0, 0], later)
        self.assertIn("faction-known-lists|WARN|fine|knows none of m1's own ships", first)
        self.assertIn("market-supply|WARN|grain|not checked: an expectation is commodity@industry", first)

    def test_a_kind_of_content_the_probe_does_not_know_is_a_warning(self) -> None:
        self.assertTrue(any("content-parity|WARN|mod=m1|kind=frobs" in line for line in self._play("parity")))

    def test_a_text_too_long_for_the_file_is_cut_and_said(self) -> None:
        from bridgeforge.save.save_fingerprint import parse_fingerprint

        lines = self._play("cut")
        size = next(int(line.split()[2]) for line in lines if line.startswith("SAY stored"))
        self.assertTrue(0 < size <= 900000, size)
        block = parse_fingerprint("\n".join(lines[lines.index(f"SAY stored {size}"):]))
        self.assertEqual((block["equal"], block["cut"], block["systems_differing"]), (False, ["systems"], []))

    def test_a_day_of_nothing_but_a_freeze_has_its_line(self) -> None:
        lines = self._play("perf")
        self.assertRegex(lines[0], r"day=1\|frames=0,.*gaps=1,longest_gap_ms=5\d\d\d\.")
        self.assertIn("gaps=0,longest_gap_ms=0.00", lines[1])

    def test_a_reload_gives_the_gene_checks_no_second_ship_or_cargo(self) -> None:
        self.assertEqual(self._play("gene"), ["SAY load 1 ships 1 food 100.0", "SAY load 2 ships 1 food 100.0"])

    def test_a_bounty_without_its_flagship_or_an_escort_fails(self) -> None:
        sources = {**BOUNTY, "data/scripts/bfprobe/MagicBountyCheck.java":
                   (ROOT / "probe-mod/data/scripts/bfprobe/MagicBountyCheck.java").read_text(encoding="utf-8")}
        classes = _compile(str(javac_path()), self.classes / "bounty", sources, self.classpath)
        done = subprocess.run([self.java, "-cp", os.pathsep.join([str(classes), self.classpath]), "com.bridgeforge.probe.BountyWorld"], capture_output=True, text=True)
        verdicts = {m[2]: m[1] for m in re.finditer(r"\|bounty\|(\w+)\|m/([\w-]+)\|", done.stdout)}
        self.assertEqual(verdicts, {"healthy": "OK", "other-flagship": "FAIL", "one-lost": "FAIL", "unnamed": "OK", "unnamed-lost": "FAIL"}, done.stderr)
        self.assertIn("flagship boss missing", done.stdout)
        self.assertIn("1 preset ship(s) missing", done.stdout)

    def test_a_line_break_does_not_split_a_log_line(self) -> None:
        self.assertEqual([line.split("|", 2)[2] for line in self._play("lines")], ["x|INFO|a b c|d e f/g h"])


class LooseProbeScriptTests(unittest.TestCase):
    def test_the_capacity_walk_is_marked_done_before_it_saves(self) -> None:
        text = (ROOT / "probe-mod/capacity-mod/bf_capacity/data/scripts/bfcap/BfCapScript.java").read_text(encoding="utf-8")
        self.assertLess(text.index("BfCapPlugin.DONE_KEY, true"), text.index("saveTest(fleet);"))
        self.assertEqual(text.count("DONE_KEY, true"), 1)
