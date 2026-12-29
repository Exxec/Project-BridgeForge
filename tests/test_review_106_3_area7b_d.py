"""Review area 7, second part (ROADMAP-3 106.3): rigs, launchers and the run tools."""
from __future__ import annotations

import contextlib
import io
import json
import re
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import launch
from bridgeforge.bootstrap import bootstrap_mods
from bridgeforge.capacity_run import CAPACITY_SOURCE, FLEETS, STATES_PER_FLEET, check_capacity_log, check_rules, install_capacity_mod, parse_capacity_log
from bridgeforge.cli import main
from bridgeforge.env_check import env_check, render, verify_rig_launchers
from bridgeforge.game_version import core_game_version
from bridgeforge.launcher_text import argfile_words
from bridgeforge.exit_observation import NATURAL, UNKNOWN, read_exit_observation, write_exit_observation
from bridgeforge.live.prepatcher_log import launch_agents
from bridgeforge.prepare_test import PrepareTestError, prepare_test
from bridgeforge.raid_run import check_raid_log, install_raid_mod, nexerelin_jar, parse_raid_log
from bridgeforge.reference_rigs import (
    ReferenceRigError, reference_core_for_game_version, verify_reference_rig_manifest, write_reference_rig_manifest,
)
from bridgeforge.run_manifest import OWNER_FILE
from tests.support import link_dir, resolved_temp_dir, stub_core
from tests.support import write_text as _write

AGENT = "StarsectorPrepatcherAgent.jar"
SAMPLE = Path(__file__).with_name("capacity_sample_log.txt")


def _rig(base: Path, *, linked: bool = True, enabled: tuple[str, ...] = ("nexerelin",), name: str = "rig") -> Path:
    rig = base / name
    (rig / "mods").mkdir(parents=True)
    if linked:
        (base / "core").mkdir(exist_ok=True)
        link_dir(base / "core", rig / "starsector-core")
    else:
        (rig / "starsector-core").mkdir()
    _write(rig / "mods" / "enabled_mods.json", json.dumps({"enabledMods": list(enabled)}))
    return rig


def _mod(folder: Path, mod_id: str = "m", text: str = "one") -> Path:
    _write(folder / "mod_info.json", json.dumps({"id": mod_id, "name": mod_id, "version": "1"}))
    _write(folder / "data" / "a.txt", text)
    return folder


def _tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class RigWritesTests(unittest.TestCase):
    """D2: nothing is written before the folder is known to be a rig no run owns."""

    def _refused(self, rig: Path, action) -> str:
        before = _tree(rig)
        with self.assertRaises(ValueError) as caught:
            action()
        self.assertEqual(_tree(rig), before)
        return str(caught.exception)

    def test_an_install_with_its_own_core_is_never_written_to(self) -> None:
        with resolved_temp_dir() as base:
            install = _rig(base, linked=False)
            _mod(install / "mods" / "m")
            working = _mod(base / "working", text="two")
            for action in (lambda: install_capacity_mod(install), lambda: install_raid_mod(install, "mk", attacker_faction="hegemony"),
                           lambda: prepare_test(working, install / "mods" / "m", sync=True, bump=True)):
                self.assertIn("not a junction/symlink", self._refused(install, action))
            self.assertIn('"name": "m"', (working / "mod_info.json").read_text(encoding="utf-8"))  # refused before --bump too

    def test_a_rig_a_run_owns_is_left_alone(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            _mod(rig / "mods" / "m")
            _write(rig / "logs" / OWNER_FILE, json.dumps({"run_id": "R1", "manifest_id": "x"}))
            working = _mod(base / "working", text="two")
            for action in (lambda: install_capacity_mod(rig), lambda: install_raid_mod(rig, "mk", attacker_faction="hegemony"),
                           lambda: prepare_test(working, rig / "mods" / "m", sync=True)):
                self.assertIn("R1 owns the rig", self._refused(rig, action))
            link_dir(working, rig / "mods" / "linked")  # the tag would land in the rig's own copy
            self.assertIn("R1 owns the rig", self._refused(rig, lambda: prepare_test(working, rig / "mods" / "linked", bump=True)))

    def test_a_mods_folder_that_leads_into_another_install_is_refused(self) -> None:
        with resolved_temp_dir() as base:
            install, rig = _rig(base, linked=False, name="install"), base / "rig"
            rig.mkdir()
            (base / "core").mkdir()
            link_dir(base / "core", rig / "starsector-core")
            link_dir(install / "mods", rig / "mods")
            self.assertIn("is a link to", self._refused(install, lambda: install_capacity_mod(rig)))

    def test_a_sync_onto_another_mod_is_refused_and_onto_its_own_works(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            _mod(rig / "mods" / "other", "other")
            _mod(rig / "mods" / "m")
            working = _mod(base / "working", text="two")
            self.assertIn("is the mod m and", self._refused(rig, lambda: prepare_test(working, rig / "mods" / "other", sync=True)))
            self.assertEqual(prepare_test(working, rig / "mods" / "m", sync=True)["status"], "PASS")
            self.assertEqual((rig / "mods" / "m" / "data" / "a.txt").read_text(encoding="utf-8"), "two")

    def test_a_rig_copy_without_a_readable_id_is_synced_and_said(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            _write(rig / "mods" / "m" / "mod_info.json", "{ broken")
            result = prepare_test(_mod(base / "working"), rig / "mods" / "m", sync=True)
            self.assertEqual((result["status"], result["mod_ids"]), ("PASS", "not compared: the rig copy gives no mod id"))

    def test_the_raid_mod_leaves_nothing_behind_without_nexerelin_or_with_a_damaged_list(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base, enabled=("other",))
            self.assertIn("Nexerelin is not enabled", self._refused(rig, lambda: install_raid_mod(rig, "mk", attacker_faction="hegemony")))
            _write(rig / "mods" / "enabled_mods.json", "{ broken")
            self.assertIn("cannot read", self._refused(rig, lambda: install_capacity_mod(rig)))


    def test_a_missing_source_or_a_list_that_is_none_leaves_the_rig_as_it_was(self) -> None:
        with resolved_temp_dir() as base:
            rig = _rig(base)
            install_capacity_mod(rig)
            self.assertIn("holds no mod_info.json", self._refused(rig, lambda: install_capacity_mod(rig, source=base / "gone")))
            _write(rig / "mods" / "enabled_mods.json", '{"enabledMods": "abc"}')
            self.assertIn("is not a list", self._refused(rig, lambda: install_capacity_mod(rig)))

    def test_a_workspace_and_a_junction_to_its_working_copy_are_one_copy(self) -> None:
        with resolved_temp_dir() as base:
            rig, working = _rig(base), _mod(base / "ws" / "working")
            link_dir(working, rig / "mods" / "m")
            self.assertEqual(prepare_test(base / "ws", rig / "mods" / "m", sync=True)["status"], "SAME_FOLDER")
            _write(rig / "logs" / OWNER_FILE, json.dumps({"run_id": "R1", "manifest_id": "x"}))
            self.assertIn("R1 owns the rig", self._refused(working, lambda: prepare_test(base / "ws", rig / "mods" / "m", bump=True)))

    def test_a_rig_folder_that_holds_no_mod_is_refused_before_the_bump(self) -> None:
        with resolved_temp_dir() as base:
            rig, working = _rig(base), _mod(base / "working")
            (rig / "mods" / "empty").mkdir()
            self.assertIn("No mod_info.json", self._refused(working, lambda: prepare_test(working, rig / "mods" / "empty", bump=True)))


class PrepareTestBootTests(unittest.TestCase):
    """D3: the exit code answers for the boot that was asked for."""

    def _run(self, working: Path, folder: Path, boot: Path, status: str) -> tuple[int, mock.Mock]:
        with mock.patch("bridgeforge.boot_test.run_boot_test", return_value={"status": status, "reason": "r"}) as booted, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(["prepare-test", str(working), str(folder), "--boot", str(boot)]), booted

    def test_only_a_boot_that_passed_exits_0(self) -> None:
        with resolved_temp_dir() as base:
            rig, working = _rig(base), _mod(base / "working")
            _mod(rig / "mods" / "m")
            for status, code in (("PASS", 0), ("REFUSED", 1), ("FAIL", 1), ("SUSPECT_FATAL_DIALOG", 1)):
                with self.subTest(status):
                    self.assertEqual(self._run(working, rig / "mods" / "m", rig, status)[0], code)

    def test_a_junctioned_rig_folder_is_bumped_and_booted(self) -> None:
        with resolved_temp_dir() as base:
            rig, working = _rig(base), _mod(base / "working")
            link_dir(working, rig / "mods" / "m")
            code, booted = self._run(working, rig / "mods" / "m", rig, "FAIL")
            self.assertEqual((code, booted.call_count), (1, 1))
            result = prepare_test(working, rig / "mods" / "m", bump=True)
            self.assertEqual((result["status"], result["bump"]["new_name"]), ("SAME_FOLDER", "m [BF r1]"))

    def test_the_mod_under_test_is_always_booted(self) -> None:
        with resolved_temp_dir() as base:
            rig, working = _rig(base), _mod(base / "working")
            _mod(rig / "mods" / "m")
            for given, booted_with, added in (([], ["m"], True), (["lib"], ["lib", "m"], True), (["m", "lib"], ["m", "lib"], False)):
                with self.subTest(given), mock.patch("bridgeforge.boot_test.run_boot_test", return_value={"status": "PASS"}) as booted, \
                        contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertEqual(main(["prepare-test", str(working), str(rig / "mods" / "m"), "--boot", str(rig), *(["--mods", *given] if given else [])]), 0)
                    self.assertEqual(booted.call_args.args[1], booted_with)
                    self.assertEqual("added m, the mod under test" in said.getvalue(), added)
            for folder in (working, rig / "mods" / "m"):
                _write(folder / "mod_info.json", "{ broken")
            code, booted = self._run(working, rig / "mods" / "m", rig, "PASS")
            self.assertEqual((code, booted.call_count), (1, 0))

    def test_another_rig_is_not_booted(self) -> None:
        with resolved_temp_dir() as base:
            rig, other, working = _rig(base), _rig(base, name="other"), _mod(base / "working")
            _mod(rig / "mods" / "m")
            code, booted = self._run(working, rig / "mods" / "m", other, "PASS")
            self.assertEqual((code, booted.call_count), (2, 0))
            with self.assertRaisesRegex(PrepareTestError, "another rig's copy"):
                prepare_test(working, rig / "mods" / "m", boot=other)


class EnvCheckTests(unittest.TestCase):
    """D4: what the launcher reader could not read is said, and quoted words are read as cmd and the JVM read them."""

    def _check(self, base: Path, line: str, **kwargs) -> dict:
        _write(base / "run.bat", f"@ECHO OFF\n{line}\n")
        return env_check(base / "run.bat", **kwargs)

    def _ids(self, result: dict) -> list[str]:
        return [f["id"] for f in result["findings"]]

    def test_a_missing_argument_file_is_a_finding(self) -> None:
        with resolved_temp_dir() as base:
            result = self._check(base, 'java.exe "@%~dp0gone.vmparams"')
            self.assertEqual(self._ids(result), ["argfile-missing"])
            self.assertIn("Prepatcher: not known", render(result))
            self.assertIsNone(launch_agents(base / "run.bat"))  # not [], which reads as "loads no agent"
            variable = self._check(base, "java.exe @%JDKARGS% Main")
            self.assertEqual([(f["id"], f["classification"]) for f in variable["findings"]], [("argfile-missing", "UNKNOWN")])
            self.assertEqual(self._ids(self._check(base, "java.exe -Xmx4g Main @theirs")), [])  # the program's own argument

    def test_a_quoted_value_with_a_space_is_one_word(self) -> None:
        with resolved_temp_dir() as base:
            result = self._check(base, f'java.exe -Dx="a b" -javaagent:"C:\\Program Files (x86)\\S\\{AGENT}" -Xmx4g Main')
            self.assertEqual((result["javaagents"], result["prepatcher_last"]), ([f"C:\\Program Files (x86)\\S\\{AGENT}"], True))
            self.assertEqual(self._ids(result), [])

    def test_an_argument_file_is_read_as_the_jvm_reads_it(self) -> None:
        with resolved_temp_dir() as base:
            _write(base / "a.txt", f'-Dy=\'p "q\' # -javaagent:no.jar\n"-javaagent:C:\\\\Program Files\\\\{AGENT}"\n-Dz=native\\windows Main\n')
            self.assertEqual(self._check(base, "java.exe @a.txt")["javaagents"], [f"C:\\Program Files\\{AGENT}"])

    def test_a_line_that_starts_no_java_is_not_the_command(self) -> None:
        with resolved_temp_dir() as base:
            for line in ("@REM ", "ECHO ", "@SET X="):
                with self.subTest(line):
                    self.assertFalse(self._check(base, f"{line} java -javaagent:{AGENT} Main\njava.exe -Xmx4g Main")["prepatcher_present"])
            self.assertTrue(self._check(base, f"@java.exe -javaagent:{AGENT} Main")["prepatcher_last"])

    def test_options_in_a_plain_variable_are_read(self) -> None:
        agent = f"-javaagent:..\\mods\\P\\agent\\{AGENT}"
        with resolved_temp_dir() as base:
            for lines in (f"SET OPTS={agent}\njava.exe %opts% Main", f'@set "OPTS={agent}"\njava.exe %OPTS% Main', f"SET A={agent}\nSET B=-Xmx2g %A%\njava.exe %B% Main",
                          f"SET JDK_JAVA_OPTIONS={agent}\njava.exe Main", f"SET _JAVA_OPTIONS={agent}\njava.exe -javaagent:x.jar Main", f"SET JAVA_TOOL_OPTIONS={agent}\njava.exe Main"):
                with self.subTest(lines):
                    result = self._check(base, lines)
                    self.assertEqual((result["prepatcher_last"], self._ids(result)), (True, []))
                    self.assertEqual(launch_agents(base / "run.bat"), [agent.split(":", 1)[1]])
            old = self._check(base, f"SET JDK_JAVA_OPTIONS={agent}\njdk-8\\bin\\java.exe Main")
            self.assertFalse(old["prepatcher_present"])  # Java 8 does not read it

    def test_a_variable_whose_value_is_not_known_is_said(self) -> None:
        with resolved_temp_dir() as base:
            for lines in ("java.exe -Xmx2g %OPTS% Main", "IF EXIST x SET OPTS=-Xmx1g\njava.exe %OPTS% Main", "SET OPTS=-Xmx1g\nIF EXIST x SET OPTS=-Xmx2g\njava.exe %OPTS% Main", "SET OPTS=-Xmx1g\nIF EXIST x (\nSET OPTS=-Xmx3g\n)\njava.exe %OPTS% Main",
                          "SET OPTS=-Xmx1g\nCALL other.bat\njava.exe %OPTS% Main", "SET OPTS=-Xmx1g\n:again\njava.exe %OPTS% Main", "SET /P OPTS=which?\njava.exe %OPTS% Main",
                          "IF EXIST x SET JDK_JAVA_OPTIONS=-Xmx1g\njava.exe Main", "java.exe -javaagent:%AGENT% Main"):
                with self.subTest(lines):
                    result = self._check(base, lines)
                    self.assertEqual(self._ids(result), ["launcher-variable-unread"])
                    self.assertIn("Prepatcher: not known", render(result))
                    self.assertIsNone(launch_agents(base / "run.bat"))
            late = self._check(base, f"java.exe -Xmx2g %OPTS% -javaagent:{AGENT} Main")
            self.assertEqual((late["prepatcher_last"], self._ids(late)), (True, ["launcher-variable-unread"]))
            self.assertEqual(self._ids(self._check(base, "java.exe %* -Xmx2g Main %OTHER%")), [])
            self.assertTrue(self._check(base, f"java.exe %* -javaagent:{AGENT} Main")["prepatcher_last"])
            _write(base / "run-j25-prep.bat", "java.exe %OPTS% Main\n")
            self.assertEqual([p["id"] for p in verify_rig_launchers(base)], ["launcher-variable-unread"])

    def test_a_file_beside_the_launcher_that_is_missing_is_known_to_be(self) -> None:
        with resolved_temp_dir() as base:
            for lines in ('SET RT=%~dp0\njava.exe "@%RT%gone.txt"', "java.exe @%~DP0gone.txt"):
                with self.subTest(lines):
                    self.assertEqual([(f["id"], f["classification"]) for f in self._check(base, lines)["findings"]], [("argfile-missing", "REVIEW")])
            _write(base / "a.txt", f"-javaagent:{AGENT}\n")
            self.assertTrue(self._check(base, "java.exe @%~DP0a.txt Main")["prepatcher_last"])

    def test_a_continued_quote_and_a_nested_file_are_read_as_the_jvm_reads_them(self) -> None:
        with resolved_temp_dir() as base:
            _write(base / "a.txt", f'"-Dx=a \\\n  b" "-Dy=c\n--add-opens java.base/java.lang=ALL-UNNAMED\n-javaagent:{AGENT}\nMain\n')
            result = self._check(base, "java.exe @a.txt")
            self.assertEqual((result["prepatcher_last"], self._ids(result)), (True, []))
            self.assertEqual(argfile_words('"-Dx=a \\\r\n  b" c'), ["-Dx=a b", "c"])
            _write(base / "outer.txt", "@a.txt\n")
            result = self._check(base, "java.exe @outer.txt")
            self.assertEqual((result["prepatcher_present"], self._ids(result)), (False, ["argfile-missing"]))
            self.assertIn("does not expand it", result["findings"][0]["message"])

    def _mods(self, base: Path, enabled: str, info: str) -> Path:
        _write(base / "mods" / "enabled_mods.json", enabled)
        _write(base / "mods" / "box" / "mod_info.json", info)
        return base / "mods"

    def test_mod_files_are_read_as_leniently_as_the_game_reads_them(self) -> None:
        with resolved_temp_dir() as base:
            mods = self._mods(base, '\ufeff{"enabledMods": ["aotd_theory_of_toolbox"]}', '{"id":"aotd_theory_of_toolbox", # the fork\n}')
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), ["prepatcher-needed-but-missing"])

    def test_a_list_or_mod_that_cannot_be_read_is_said(self) -> None:
        with resolved_temp_dir() as base:
            mods = self._mods(base, "{ broken", '{"id":"box"}')
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), ["mod-list-unread"])
            mods = self._mods(base, '{"enabledMods":["box"]}', "{ broken")
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), ["mod-list-unread"])
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=base / "none")), ["mod-list-unread"])
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=base)), ["mod-list-unread"])  # the rig, not its mods folder
            mods = self._mods(base, "{}", '{"id":"box"}')
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), ["mod-list-unread"])
            mods = self._mods(base, '{"enabledMods":["box"]}', '{"id":"box","dependencies":5}')
            _write(mods / "odd" / "mod_info.json", '{"id":["box"]}')
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), [])
            mods = self._mods(base, '{"enabledMods":[]}', "{ broken")  # nothing enabled went unread
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), [])


class RunLogTests(unittest.TestCase):
    """D7 and the raid verdicts."""

    def _state(self, fleet: str, state: str, over: float = 0.0) -> str:
        cost, speed = 0.1 * over, 20 * (8 if over == 0 else int(8 * (2 - (100 + over) / 100) + 0.5))
        return (f"BF-CAP|{fleet}|{state}|maxCargo=100|spaceUsed={100 + over if over else 50}|fuel=1|maxFuel=2|crew=1|maxPersonnel=2|travelSpeed={speed}.0"
                f"|suppliesPerDay={0.5 + cost}|excessCargoCost={cost}|excessFuelCost=0|excessPersonnelCost=0|maintenance=0.5|paused=true")

    def _run(self, fleets: tuple[str, ...] = FLEETS) -> list[str]:
        """A complete run of the mod: START, each fleet's built line and its states, END."""
        lines = ["BF-CAP|START|paused=false"]
        for fleet in fleets:
            lines += [self._state(fleet, "built=0.0"), *(self._state(fleet, f"cargo={n}", 25.0 * (n % 4)) for n in range(STATES_PER_FLEET))]
        return [*lines, "BF-CAP|SAVE|a=1|b=2", "BF-CAP|END|frames=9"]

    def _verdict(self, lines: list[str]) -> str:
        return check_capacity_log("\n".join(lines))[0]

    def test_the_states_of_a_run_are_the_ones_the_mod_walks(self) -> None:
        source = (CAPACITY_SOURCE / "data" / "scripts" / "bfcap" / "BfCapScript.java").read_text(encoding="utf-8")
        listed = {name: re.search(name + r" = \{(.*?)\};", source, re.DOTALL)[1] for name in ("FLEETS", "RESOURCES", "LEVELS", "COMBOS")}
        self.assertEqual(tuple(re.findall(r'\{"([^"]+)"', listed["FLEETS"])), FLEETS)
        count = len(listed["RESOURCES"].split(",")) * len(listed["LEVELS"].split(",")) + listed["COMBOS"].count("{")
        self.assertEqual(count, STATES_PER_FLEET)

    def test_only_a_complete_walk_of_every_fleet_holds_the_rules(self) -> None:
        run = self._run()
        self.assertEqual(check_capacity_log("\n".join(run)), ("RULES_HOLD", "84 state(s) checked in the last complete run, all hold"))
        fleet_b = [line for line in run if "B-warships" in line]
        for name, lines in {"nothing": [], "no END": run[:-1], "no START": run[1:], "a fleet absent": [x for x in run if x not in fleet_b],
                            "a fleet only built": [x for x in run if x not in fleet_b[1:]], "one state gone": [x for x in run if x != fleet_b[5]],
                            "no built line": [x for x in run if x != fleet_b[0]], "a value gone": [x.replace("|maxFuel=2", "") for x in run],
                            "a built line cut short": [x.replace("travelSpeed=160.0", "travelSpeed=", 1) if "|built" in x else x for x in run]}.items():
            with self.subTest(name):
                self.assertEqual(self._verdict(lines), "NOT_OBSERVED")

    def test_two_runs_in_one_log_are_judged_apart(self) -> None:
        run, partial = self._run(), self._run(FLEETS[:1])
        verdict, reason = check_capacity_log("\n".join([*run, *run[:4]]))
        self.assertEqual((verdict, reason.endswith("a later run in this log was cut short")), ("RULES_HOLD", True))
        self.assertEqual(self._verdict([*run, *partial]), "NOT_OBSERVED")  # the last complete run is the one that lacks fleets
        self.assertEqual(self._verdict([*run, *(x.replace("excessFuelCost=0", "excessFuelCost=7") for x in run[:4])]), "RULES_BROKEN")

    def test_the_supplies_per_day_are_compared(self) -> None:
        self.assertEqual(self._verdict([re.sub("suppliesPerDay=[^|]*", "suppliesPerDay=999", x) for x in self._run()]), "RULES_BROKEN")
        sample = SAMPLE.read_text(encoding="utf-8")
        self.assertEqual(check_rules(parse_capacity_log(sample)), [])
        self.assertTrue(check_rules([]))
        no_base = "\n".join(line for line in sample.splitlines() if "C-mixed|built" not in line)
        self.assertEqual(len(check_rules(parse_capacity_log(no_base))), 7)

    def test_a_cancelled_raid_is_not_an_observed_one(self) -> None:
        start = "BF-RAID|raid-start|target=x\n"
        for tail, verdict in (("raid-end|outcome=MARKET_NO_LONGER_EXISTS|days=0.1", "RAID_CALLED_OFF"), ("raid-end|outcome=null|days=1", "RAID_CALLED_OFF"),
                              ("raid-end|outcome=TASK_FORCE_DEFEATED|days=9", "RAID_OBSERVED"), ("error|creating the raid threw: x", "RAID_STARTED")):
            with self.subTest(tail):
                self.assertEqual(check_raid_log(parse_raid_log(f"{start}BF-RAID|{tail}"))[0], verdict)

    def test_the_newest_nexerelin_is_newest_by_version(self) -> None:
        with resolved_temp_dir() as base:
            for name in ("Nexerelin-0.9.6", "Nexerelin-0.12.2d", "Nexerelin"):
                _write(base / name / "jars" / "ExerelinCore.jar", "")
            self.assertEqual(nexerelin_jar(base).parent.parent.name, "Nexerelin-0.12.2d")
            _write(base / "Nexerelin" / "mod_info.json", '{"id":"nexerelin","version":{"major":0,"minor":12,"patch":"3"}}')
            self.assertEqual(nexerelin_jar(base).parent.parent.name, "Nexerelin")


class ExitRecordTests(unittest.TestCase):
    def test_a_rerun_never_keeps_the_earlier_runs_exit(self) -> None:
        process = mock.Mock(pid=1)
        process.poll.return_value = 0
        with resolved_temp_dir() as rig, mock.patch("bridgeforge.boot_test._running_java_under", return_value=[]):
            for kwargs in ({"graceful": True, "await_exit": False, "manifest_id": "x"}, {"await_exit": True}):
                write_exit_observation(rig, "T", NATURAL, 0)
                launch.stop_game(rig, "T", process, **kwargs)
                self.assertEqual(read_exit_observation(rig, "T"), (UNKNOWN, None))


    def test_a_record_that_cannot_be_deleted_does_not_replace_the_runs_result(self) -> None:
        process = mock.Mock(pid=1)
        process.poll.return_value = 0
        with resolved_temp_dir() as rig, mock.patch("bridgeforge.boot_test._running_java_under", return_value=[]), \
                mock.patch("bridgeforge.safeio.safe_unlink", side_effect=PermissionError("locked")), contextlib.redirect_stderr(io.StringIO()) as said:
            launch.stop_game(rig, "T", process)
        self.assertIn("could not be deleted", said.getvalue())


class ReferenceRigTests(unittest.TestCase):
    """D9: a reference rig is the version its core reports."""

    def _install(self, base: Path, build: str | None) -> Path:
        core = base / "install" / "starsector-core"
        _write(core / "starfarer.api.jar", "api")
        _write(base / "install" / "starsector.bat", "")
        if build:
            self._core(core, build)
        return base / "install"

    def _core(self, core: Path, build: str) -> None:
        with zipfile.ZipFile(core / "starfarer_obf.jar", "w") as jar:
            jar.writestr("V.class", f"\0{build}\0" + "x" * len(build))

    def _game_check(self, manifest: Path) -> str:
        return next(c["status"] for c in verify_reference_rig_manifest(manifest)["checks"] if c["name"] == "reference_game_version")

    def test_another_version_is_neither_registered_nor_returned(self) -> None:
        with resolved_temp_dir() as base:
            install = self._install(base, "0.95.1a-RC6")
            with self.assertRaisesRegex(ReferenceRigError, "reports 0.95.1a-RC6, not 0.9a"):
                write_reference_rig_manifest(install, game_version="0.9a", repo_root=base)
            manifest = write_reference_rig_manifest(install, game_version="0.95.1a", repo_root=base)
            self.assertEqual(reference_core_for_game_version("0.95.1a-RC6", repo_root=base), install / "starsector-core")
            self.assertEqual(self._game_check(manifest), "PASS")
            self._core(install / "starsector-core", "0.98.5a-RC10")
            with contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertIsNone(reference_core_for_game_version("0.95.1a", repo_root=base))
            self.assertIn("reports 0.98.5a-RC10", said.getvalue())
            self.assertEqual(self._game_check(manifest), "FAIL")

    def test_two_spellings_of_one_version_agree(self) -> None:
        with resolved_temp_dir() as base:
            write_reference_rig_manifest(self._install(base, "0.9.1a-RC8"), game_version="0.91a", repo_root=base)
            self.assertIsNotNone(reference_core_for_game_version("0.91a", repo_root=base))
            self.assertIsNotNone(reference_core_for_game_version("0.9.1a-RC8", repo_root=base))

    def test_the_release_candidate_counts(self) -> None:
        with resolved_temp_dir() as base:
            install = self._install(base, "0.98.5a-RC9")
            with self.assertRaises(ReferenceRigError):
                write_reference_rig_manifest(install, game_version="0.98.5a-RC10", repo_root=base)
            manifest = write_reference_rig_manifest(install, game_version="0.98.5a", repo_root=base)
            write_reference_rig_manifest(install, game_version="0.98.5a-rc9", output=base / "typed.json")
            self._core(install / "starsector-core", "0.98.5a-RC10")
            with contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertIsNone(reference_core_for_game_version("0.98.5a", repo_root=base))
            self.assertIn("--replace", said.getvalue())
            self.assertEqual(self._game_check(manifest), "FAIL")

    def test_a_damaged_core_jar_names_no_build(self) -> None:
        with resolved_temp_dir() as base:
            install = self._install(base, None)
            write_reference_rig_manifest(install, game_version="0.62a", repo_root=base)
            jar = install / "starsector-core" / "starfarer_obf.jar"
            with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("V.class", b"0.62a-RC1 " * 500)
            data = bytearray(jar.read_bytes())
            data[37:41] = b"\xff\xff\xff\xff"  # the first bytes of the compressed entry
            jar.write_bytes(bytes(data))
            self.assertIsNone(core_game_version(install / "starsector-core"))
            self.assertIsNotNone(reference_core_for_game_version("0.62a", repo_root=base))
            (install / "starsector-core" / "starfarer.api.jar").unlink()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertIsNone(reference_core_for_game_version("0.62a", repo_root=base))

    def test_a_core_that_names_no_build_is_said_and_still_used_until_it_changes(self) -> None:
        with resolved_temp_dir() as base:
            install = self._install(base, None)
            manifest = write_reference_rig_manifest(install, game_version="0.62a", repo_root=base)
            self.assertEqual(self._game_check(manifest), "SKIPPED")
            self.assertIsNotNone(reference_core_for_game_version("0.62a", repo_root=base))
            _write(install / "starsector-core" / "starfarer.api.jar", "another")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertIsNone(reference_core_for_game_version("0.62a", repo_root=base))


class BootstrapTests(unittest.TestCase):
    def test_two_folders_with_one_id_are_refused_before_anything_is_written(self) -> None:
        with resolved_temp_dir() as base:
            mods = [_mod(base / "a"), _mod(base / "b")]
            with self.assertRaisesRegex(ValueError, "both have the mod id m"):
                bootstrap_mods(mods, vanilla_core=base, baselines_dir=base / "baselines", manifests_dir=base / "manifests")
            self.assertFalse((base / "baselines").exists() or (base / "manifests").exists())

    def test_a_second_call_for_another_folder_keeps_the_first_ones_manifest(self) -> None:
        with resolved_temp_dir() as base:
            core = stub_core(base / "core")
            first, second = _mod(base / "a"), _mod(base / "b")
            where = {"vanilla_core": core, "baselines_dir": base / "baselines", "manifests_dir": base / "manifests"}
            bootstrap_mods([first], **where)
            before = _tree(base / "manifests")
            with self.assertRaisesRegex(ValueError, "was bootstrapped from"):
                bootstrap_mods([second], **where)
            self.assertEqual(_tree(base / "manifests"), before)
            bootstrap_mods([first], **where)
            self.assertTrue(bootstrap_mods([second], overwrite=True, **where)["m"]["baseline_written"])


if __name__ == "__main__":
    unittest.main()
