"""Review area 7, second part (ROADMAP-3 106.3): rigs, launchers and the run tools."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import launch
from bridgeforge.bootstrap import bootstrap_mods
from bridgeforge.capacity_run import check_capacity_log, check_rules, install_capacity_mod, parse_capacity_log
from bridgeforge.cli import main
from bridgeforge.env_check import env_check, render
from bridgeforge.exit_observation import NATURAL, UNKNOWN, read_exit_observation, write_exit_observation
from bridgeforge.live.prepatcher_log import launch_agents
from bridgeforge.prepare_test import PrepareTestError, prepare_test
from bridgeforge.raid_run import check_raid_log, install_raid_mod, nexerelin_jar, parse_raid_log
from bridgeforge.reference_rigs import (
    ReferenceRigError, reference_core_for_game_version, verify_reference_rig_manifest, write_reference_rig_manifest,
)
from bridgeforge.run_manifest import OWNER_FILE
from tests.support import link_dir, resolved_temp_dir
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
            mods = self._mods(base, '{"enabledMods":[]}', "{ broken")  # nothing enabled went unread
            self.assertEqual(self._ids(self._check(base, "java.exe Main", mods_dir=mods)), [])


class RunLogTests(unittest.TestCase):
    """D7 and the raid verdicts."""

    def test_a_log_that_shows_nothing_never_holds_the_rules(self) -> None:
        text = SAMPLE.read_text(encoding="utf-8") + "\nBF-CAP|END|frames=9\n"
        verdict, reason = check_capacity_log(text)
        self.assertEqual((verdict, reason), ("RULES_HOLD", "14 state(s) checked, all hold"))
        self.assertEqual(check_capacity_log("nothing")[0], "NOT_OBSERVED")
        self.assertEqual(check_capacity_log(SAMPLE.read_text(encoding="utf-8"))[0], "NOT_OBSERVED")  # no END
        no_base = "\n".join(line for line in text.splitlines() if "C-mixed|built" not in line)
        verdict, reason = check_capacity_log(no_base)
        self.assertEqual((verdict, 'C-mixed cargo=1.0: not checked, the log has no "built" line' in reason), ("NOT_OBSERVED", True))
        self.assertEqual(check_capacity_log(text.replace("travelSpeed=140.0", "travelSpeed=160.0"))[0], "RULES_BROKEN")
        self.assertEqual(check_capacity_log(text.replace("|maxFuel=80.0", "", 2))[0], "NOT_OBSERVED")  # a state without its values
        self.assertTrue(check_rules([]))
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


if __name__ == "__main__":
    unittest.main()
