"""ROADMAP-3 item 93.3 (and 93.5's library resolution): `rig-create-test` makes a test rig in one command and never touches an
existing rig or the real install."""
from __future__ import annotations

import io
import json
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge.boot_test import _is_link
from bridgeforge.bytecode import java_matrix
from bridgeforge.env_check import verify_rig_launchers
from bridgeforge.rig import rig_create
from bridgeforge.rig.rig_create import RigCreateError, create_test_rig, remove_rig
from tests.support import link_dir, resolved_temp_dir
from tests.support import write_text as _write

BUILD = "0.98.5a-RC10"


def _core(root: Path, build: str = BUILD) -> Path:
    core = root / "install" / "starsector-core"
    core.mkdir(parents=True)
    with zipfile.ZipFile(core / "starfarer_obf.jar", "w") as jar:
        jar.writestr("com/fs/starfarer/StarfarerLauncher.class", b"\xca\xfe\xba\xbe..." + build.encode() + b"...")
    with zipfile.ZipFile(core / "starfarer.api.jar", "w") as jar:
        jar.writestr("com/fs/starfarer/api/Global.class", b"\xca\xfe\xba\xbe")
    _write(core / "data" / "config" / "settings.json", "{}")
    return core


def _mod(libs: Path, folder: str, mod_id: str, version, game_version: str = "0.98.5a-RC10", deps: tuple[str, ...] = ()) -> Path:
    info = {"id": mod_id, "name": folder, "version": version, "gameVersion": game_version,
            "dependencies": [{"id": dep, "name": dep} for dep in deps]}
    _write(libs / folder / "mod_info.json", json.dumps(info))
    _write(libs / folder / "jars" / f"{mod_id}.jar", f"jar of {folder}")
    return libs / folder


def _libs(root: Path) -> Path:
    libs = root / "libs"
    _mod(libs, "LazyLib-3.0.0", "lw_lazylib", {"major": 3, "minor": 0, "patch": 0}, game_version="0.98a-RC5")
    _mod(libs, "MagicLib-1.5.6", "MagicLib", "1.5.6", deps=("lw_lazylib",))
    _mod(libs, "MagicLib-1.6.1", "MagicLib", "1.6.1", deps=("lw_lazylib",))
    _mod(libs, "Exotica", "exotica", "2.1.1", deps=("MagicLib",))
    _mod(libs, "OldLib", "oldlib", "1.0", game_version="0.97a-RC11")
    _mod(libs, "StarsectorPrepatcher", "starsector_prepatcher", "0.23.0")
    _write(libs / "StarsectorPrepatcher" / "agent" / "StarsectorPrepatcherAgent.jar", "agent")
    _write(libs / "enabled_mods.json", '{"enabledMods": []}')
    return libs


def _jdk(root: Path) -> Path:
    home = root / "jdks" / "jdk-25.0.4.1+1"
    _write(home / "bin" / "java.exe", "")
    _write(home / "release", 'JAVA_VERSION="25.0.4.1"\n')
    _write(home / "lib" / "modules", "modules")
    return home


FR_VMPARAMS = "\n".join([
    "-Xmx4g", "-XX:+ShowMessageBoxOnError", "--enable-preview", "-Dcom.fs.starfarer.settings.paths.mods=../mods",
    "-Dcom.fs.starfarer.settings.paths.logs=.", "-javaagent:fr.jar", "-classpath",
    "fr.jar;janino.jar;starfarer.api.jar;starfarer_obf.jar", "com.fs.starfarer.StarfarerLauncher", ""])


def _fast_rendering(root: Path) -> Path:
    fr = root / "fast_rendering_v1.0.10"
    _write(fr / "fr.jar", "fr")
    _write(fr / "fr.vmparams", FR_VMPARAMS)
    _write(fr / "fr.version.txt", "v1.0.10\n")
    _write(fr / "fr.rig.vmparams", "a rig's own file, not Fast Rendering's")
    return fr


def _fake_doctor(status: str = "FAIL"):
    calls: list[dict] = []

    def doctor(rig, **kwargs):
        calls.append({"rig": rig, **kwargs})
        return {"status": status, "checks": [{"name": "probe_installed", "status": "FAIL", "detail": "no probe"},
                                             {"name": "isolation", "status": "PASS", "detail": "ok"}]}
    doctor.calls = calls
    return doctor


class CreateTestRigTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(java_matrix, "_java_rejects", lambda exe, flags: False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_makes_the_folders_the_junction_a_launcher_and_records_the_core_build(self) -> None:
        with resolved_temp_dir() as root:
            core, jdk = _core(root), _jdk(root)
            doctor = _fake_doctor()
            result = create_test_rig("_rig-0985a", core, into=root / "ops", jdk=jdk, doctor=doctor, today="2026-12-19")
            rig = root / "ops" / "_rig-0985a"
            folders = sorted(p.name for p in rig.iterdir() if p.is_dir())
            linked = _is_link(rig / "starsector-core") and (rig / "starsector-core").resolve() == core.resolve()
            enabled = json.loads((rig / "mods" / "enabled_mods.json").read_text(encoding="utf-8"))
            state = json.loads((rig / "rig_up_state.json").read_text(encoding="utf-8"))
            bat = (rig / "run-j25-direct.bat").read_text(encoding="utf-8")
            problems = verify_rig_launchers(rig)
        self.assertEqual(folders, ["logs", "mods", "saves", "screenshots", "starsector-core"])
        self.assertTrue(linked)
        self.assertEqual(enabled, {"enabledMods": []})
        self.assertEqual(state["mode"], "RIG_UP_STATE")
        self.assertEqual(state["core_build"], BUILD)
        self.assertEqual(state["created"]["core_build"], BUILD)
        self.assertEqual(state["enabled"], [])
        self.assertIn(str(jdk.resolve()) + "\\bin\\java.exe", bat)
        self.assertEqual(problems, [])
        self.assertEqual(result["launchers"], ["run-j25-direct.bat"])
        self.assertEqual(doctor.calls[0]["real_install"], core.resolve().parent)
        self.assertFalse(doctor.calls[0]["write_core_baseline"])
        self.assertFalse(doctor.calls[0]["write_saves_baseline"])
        self.assertEqual(result["doctor"]["status"], "FAIL")
        self.assertEqual([c["name"] for c in result["doctor"]["checks"]], ["probe_installed"])

    def test_never_touches_an_existing_rig(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            rig = root / "ops" / "_rig-0985a"
            _write(rig / "mods" / "keep.txt", "the owner's")
            with self.assertRaisesRegex(RigCreateError, "already exists"):
                create_test_rig("_rig-0985a", core, into=root / "ops", doctor=_fake_doctor())
            left = sorted(p.relative_to(rig).as_posix() for p in rig.rglob("*"))
        self.assertEqual(left, ["mods", "mods/keep.txt"])

    def test_an_empty_folder_or_a_dangling_link_counts_as_an_existing_rig(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            (root / "ops" / "empty").mkdir(parents=True)
            gone = root / "gone"
            gone.mkdir()
            link_dir(gone, root / "ops" / "dangling")
            gone.rmdir()
            for name in ("empty", "dangling"):
                with self.subTest(name=name), self.assertRaisesRegex(RigCreateError, "already exists"):
                    create_test_rig(name, core, into=root / "ops", doctor=_fake_doctor())

    def test_refuses_a_folder_that_reports_no_build_and_creates_nothing(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root, build="unknown")
            with self.assertRaisesRegex(RigCreateError, "no game build"):
                create_test_rig("_rig-x", core, into=root / "ops", doctor=_fake_doctor())
            not_core = root / "empty-core"
            not_core.mkdir()
            with self.assertRaisesRegex(RigCreateError, "not a starsector-core"):
                create_test_rig("_rig-x", not_core, into=root / "ops", doctor=_fake_doctor())
            made = (root / "ops" / "_rig-x").exists()
        self.assertFalse(made)

    def test_refuses_a_rig_inside_the_real_install_and_an_unsafe_name(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            with self.assertRaisesRegex(RigCreateError, "inside the game install"):
                create_test_rig("_rig-x", core, into=core.parent / "rigs", doctor=_fake_doctor())
            for name in ("..", "a/b", "a\\b", "", "C:x"):
                with self.subTest(name=name), self.assertRaisesRegex(RigCreateError, "plain folder name"):
                    create_test_rig(name, core, into=root / "ops", doctor=_fake_doctor())
            made = (core.parent / "rigs").exists()
        self.assertFalse(made)

    def test_libraries_follow_dependencies_pick_the_newest_version_and_flag_an_older_game_version(self) -> None:
        with resolved_temp_dir() as root:
            core, libs = _core(root), _libs(root)
            result = create_test_rig("_rig-l", core, into=root / "ops", libs_from=libs, libs=["exotica", "oldlib"], doctor=_fake_doctor())
            rig = root / "ops" / "_rig-l"
            folders = sorted(p.name for p in (rig / "mods").iterdir() if p.is_dir())
            copied_jar = (rig / "mods" / "MagicLib-1.6.1" / "jars" / "MagicLib.jar").read_text(encoding="utf-8")
            state = json.loads((rig / "rig_up_state.json").read_text(encoding="utf-8"))
        self.assertEqual(folders, ["Exotica", "LazyLib-3.0.0", "MagicLib-1.6.1", "OldLib"])
        self.assertEqual(copied_jar, "jar of MagicLib-1.6.1")
        by_id = {lib["id"]: lib for lib in result["libraries"]}
        self.assertEqual(by_id["MagicLib"]["version"], "1.6.1")
        self.assertEqual(by_id["MagicLib"]["not_chosen"], ["MagicLib-1.5.6"])
        self.assertEqual(by_id["lw_lazylib"]["version"], "3.0.0")
        self.assertIn("predates", by_id["lw_lazylib"]["game_version_note"])
        self.assertIn("different major", by_id["oldlib"]["game_version_note"])
        self.assertIsNone(by_id["exotica"]["game_version_note"])
        self.assertEqual(len(by_id["exotica"]["sha256"]), 64)
        self.assertEqual(state["created"]["libraries"], result["libraries"])

    def test_dependencies_of_a_workspace_are_resolved_from_the_libraries_folder(self) -> None:
        with resolved_temp_dir() as root:
            core, libs = _core(root), _libs(root)
            workspace = root / "In operation" / "Eridani"
            _mod(workspace, "working", "eridani", "1.0", deps=("MagicLib",))
            result = create_test_rig("_rig-d", core, into=root / "ops", libs_from=libs, deps_of=[workspace], doctor=_fake_doctor())
        self.assertEqual(sorted(lib["id"] for lib in result["libraries"]), ["MagicLib", "lw_lazylib"])

    def test_a_missing_library_refuses_before_anything_is_made(self) -> None:
        with resolved_temp_dir() as root:
            core, libs = _core(root), _libs(root)
            with self.assertRaisesRegex(RigCreateError, "BoxUtil"):
                create_test_rig("_rig-m", core, into=root / "ops", libs_from=libs, libs=["exotica", "BoxUtil"], doctor=_fake_doctor())
            with self.assertRaisesRegex(RigCreateError, "--libs-from"):
                create_test_rig("_rig-m", core, into=root / "ops", libs=["exotica"], doctor=_fake_doctor())
            with self.assertRaisesRegex(RigCreateError, "--lib or --deps-of"):
                create_test_rig("_rig-m", core, into=root / "ops", libs_from=libs, doctor=_fake_doctor())
            made = (root / "ops" / "_rig-m").exists()
        self.assertFalse(made)

    def test_two_folders_with_one_id_and_the_same_version_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            core, libs = _core(root), _libs(root)
            _mod(libs, "MagicLib-copy", "MagicLib", "1.6.1", deps=("lw_lazylib",))
            with self.assertRaisesRegex(RigCreateError, "MagicLib-1.6.1, MagicLib-copy"):
                create_test_rig("_rig-t", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], doctor=_fake_doctor())

    def test_copy_jdk_puts_the_jdk_in_the_rig_with_a_manifest_and_the_launcher_uses_the_copy(self) -> None:
        with resolved_temp_dir() as root:
            core, jdk = _core(root), _jdk(root)
            result = create_test_rig("_rig-j", core, into=root / "ops", jdk=jdk, copy_jdk=True, doctor=_fake_doctor())
            rig = root / "ops" / "_rig-j"
            copy = rig / "jdk" / jdk.name
            manifest = json.loads((rig / "jdk" / (jdk.name + ".sha256.json")).read_text(encoding="utf-8"))
            bat = (rig / "run-j25-direct.bat").read_text(encoding="utf-8")
            copied = (copy / "lib" / "modules").read_text(encoding="utf-8")
        self.assertEqual(copied, "modules")
        self.assertEqual(sorted(manifest["files"]), ["bin/java.exe", "lib/modules", "release"])
        self.assertIn(f'"%RT%jdk\\{jdk.name}\\bin\\java.exe"', bat)
        self.assertNotIn(str(root), bat)
        self.assertEqual(result["jdk"]["home"], str(copy))

    def test_fast_rendering_with_prepatcher_gets_its_own_launcher_with_the_agent_last(self) -> None:
        with resolved_temp_dir() as root:
            core, libs, jdk, fr = _core(root), _libs(root), _jdk(root), _fast_rendering(root)
            result = create_test_rig("_rig-f", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], jdk=jdk, fast_rendering=fr,
                                     doctor=_fake_doctor())
            rig = root / "ops" / "_rig-f"
            argfile = (rig / "fast_rendering" / "fr.rig.vmparams").read_text(encoding="utf-8").splitlines()
            bat = (rig / "run-j25-frpp.bat").read_bytes()
            fr_files = sorted(p.name for p in (rig / "fast_rendering").iterdir())
            problems = verify_rig_launchers(rig)
            prep_copied = (rig / "mods" / "StarsectorPrepatcher" / "agent" / "StarsectorPrepatcherAgent.jar").is_file()
        fr_jar = "../fast_rendering/fr.jar"  # from starsector-core, so a moved rig still starts (93.9)
        self.assertTrue(prep_copied)
        self.assertEqual(fr_files, ["fr.jar", "fr.rig.vmparams", "fr.version.txt", "fr.vmparams"])
        self.assertNotIn("-XX:+ShowMessageBoxOnError", argfile)
        self.assertIn("-Dcom.fs.starfarer.settings.paths.logs=../logs", argfile)
        agents = [line for line in argfile if "-javaagent:" in line]
        self.assertEqual(agents, [f'"-javaagent:{fr_jar}"', '"-javaagent:../mods/StarsectorPrepatcher/agent/StarsectorPrepatcherAgent.jar"'])
        self.assertEqual(argfile[argfile.index("-classpath") + 1], f'"{fr_jar};janino.jar;starfarer.api.jar;starfarer_obf.jar"')
        self.assertIn(b'\r\n"', bat)
        self.assertIn(b"fast_rendering\\fr.rig.vmparams", bat)
        self.assertEqual(problems, [])
        self.assertEqual(result["launchers"], ["run-j25-direct.bat", "run-j25-frpp.bat"])
        self.assertEqual(result["fast_rendering"]["version"], "v1.0.10")

    def test_fast_rendering_needs_a_jdk_and_its_own_files(self) -> None:
        with resolved_temp_dir() as root:
            core, libs, fr = _core(root), _libs(root), _fast_rendering(root)
            with self.assertRaisesRegex(RigCreateError, "--jdk"):
                create_test_rig("_rig-f", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], fast_rendering=fr, doctor=_fake_doctor())
            (fr / "fr.vmparams").unlink()
            with self.assertRaisesRegex(RigCreateError, "fr.vmparams"):
                create_test_rig("_rig-f", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], jdk=_jdk(root), fast_rendering=fr,
                                doctor=_fake_doctor())

    def test_a_failure_part_way_removes_the_half_made_rig_and_never_the_core(self) -> None:
        with resolved_temp_dir() as root:
            core, libs = _core(root), _libs(root)
            with mock.patch.object(rig_create, "_copy_library", side_effect=OSError("disk full")), self.assertRaisesRegex(OSError, "disk full"):
                create_test_rig("_rig-x", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], doctor=_fake_doctor())
            made = (root / "ops" / "_rig-x").exists()
            core_files = sorted(p.name for p in core.iterdir())
        self.assertFalse(made)
        self.assertEqual(core_files, ["data", "starfarer.api.jar", "starfarer_obf.jar"])

    def test_remove_rig_removes_the_junction_and_leaves_the_core(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            rig = root / "ops" / "_rig-x"
            (rig / "mods").mkdir(parents=True)
            link_dir(core, rig / "starsector-core")
            remove_rig(rig, root / "ops")
            gone = rig.exists()
            core_files = sorted(p.relative_to(core).as_posix() for p in core.rglob("*"))
        self.assertFalse(gone)
        self.assertEqual(core_files, ["data", "data/config", "data/config/settings.json", "starfarer.api.jar", "starfarer_obf.jar"])

    def test_write_baselines_is_passed_to_the_doctor_only_when_asked(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            doctor = _fake_doctor()
            create_test_rig("_rig-b", core, into=root / "ops", write_baselines=True, doctor=doctor)
        self.assertTrue(doctor.calls[0]["write_core_baseline"])
        self.assertTrue(doctor.calls[0]["write_saves_baseline"])


    def test_the_fast_rendering_launcher_names_a_copied_jdk_relative_to_itself(self) -> None:
        with resolved_temp_dir() as root:
            core, libs, jdk, fr = _core(root), _libs(root), _jdk(root), _fast_rendering(root)
            create_test_rig("_rig-p", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], jdk=jdk, copy_jdk=True, fast_rendering=fr,
                            doctor=_fake_doctor())
            bat = (root / "ops" / "_rig-p" / "run-j25-frpp.bat").read_text(encoding="utf-8")
        self.assertIn(f'"%RT%jdk\\{jdk.name}\\bin\\java.exe"', bat)
        self.assertNotIn(str(root), bat)

    def test_a_version_from_a_mod_never_reaches_the_launcher_or_the_argument_file_as_a_command(self) -> None:
        with resolved_temp_dir() as root:
            core, libs, jdk, fr = _core(root), _libs(root), _jdk(root), _fast_rendering(root)
            _write(fr / "fr.version.txt", "v1\r\n-javaagent:evil.jar %PATH%")
            info = json.loads((libs / "StarsectorPrepatcher" / "mod_info.json").read_text(encoding="utf-8"))
            _write(libs / "StarsectorPrepatcher" / "mod_info.json", json.dumps({**info, "version": "0.23\r\ncalc.exe & %x%"}))
            create_test_rig("_rig-v", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], jdk=jdk, fast_rendering=fr, doctor=_fake_doctor())
            rig = root / "ops" / "_rig-v"
            bat = (rig / "run-j25-frpp.bat").read_bytes().decode("ascii").split("\r\n")
            argfile = (rig / "fast_rendering" / "fr.rig.vmparams").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(bat), 6)
        self.assertNotIn("%PATH%", bat[1])
        self.assertNotIn("%x%", bat[1])
        self.assertEqual(sum("-javaagent:" in line for line in argfile), 2)

    def test_a_link_inside_a_library_or_the_jdk_is_refused_before_anything_is_made(self) -> None:
        with resolved_temp_dir() as root:
            core, libs, jdk = _core(root), _libs(root), _jdk(root)
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            link_dir(elsewhere, libs / "MagicLib-1.6.1" / "linked")
            with self.assertRaisesRegex(RigCreateError, "junction/symlink"):
                create_test_rig("_rig-k", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], doctor=_fake_doctor())
            link_dir(elsewhere, jdk / "linked")
            with self.assertRaisesRegex(RigCreateError, "junction/symlink"):
                create_test_rig("_rig-k", core, into=root / "ops", jdk=jdk, doctor=_fake_doctor())
            made = (root / "ops" / "_rig-k").exists()
        self.assertFalse(made)

    def test_a_path_cmd_would_expand_and_a_heap_below_one_are_refused(self) -> None:
        with resolved_temp_dir() as root:
            core = _core(root)
            with self.assertRaisesRegex(RigCreateError, "cmd.exe"):
                create_test_rig("_rig-p", core, into=root / "o%PATH%ps", doctor=_fake_doctor())
            with self.assertRaisesRegex(RigCreateError, "heap"):
                create_test_rig("_rig-p", core, into=root / "ops", heap_gb=0, doctor=_fake_doctor())

    def test_a_copy_that_does_not_hash_as_its_source_is_refused_and_removed(self) -> None:
        real_copytree = rig_create.shutil.copytree

        def corrupting(source, destination):  # the module calls copytree(source, destination); its recursion uses the real one
            with mock.patch.object(rig_create.shutil, "copytree", real_copytree):
                real_copytree(source, destination)
            first = sorted(p for p in Path(destination).rglob("*") if p.is_file())[0]
            first.write_bytes(first.read_bytes() + b"!")

        with resolved_temp_dir() as root:
            core, libs, jdk = _core(root), _libs(root), _jdk(root)
            with mock.patch.object(rig_create.shutil, "copytree", corrupting):
                with self.assertRaisesRegex(RigCreateError, "does not hash as"):
                    create_test_rig("_rig-h", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], doctor=_fake_doctor())
                with self.assertRaisesRegex(RigCreateError, "differs from"):
                    create_test_rig("_rig-h", core, into=root / "ops", jdk=jdk, copy_jdk=True, doctor=_fake_doctor())
            made = (root / "ops" / "_rig-h").exists()
        self.assertFalse(made)

    def test_rig_up_keeps_what_was_created_and_records_the_core_build_again(self) -> None:
        from bridgeforge.rig import rig_up as rig_up_module

        with resolved_temp_dir() as root:
            core, libs = _core(root), _libs(root)
            create_test_rig("_rig-u", core, into=root / "ops", libs_from=libs, libs=["MagicLib"], doctor=_fake_doctor())
            rig = root / "ops" / "_rig-u"
            with mock.patch.object(rig_up_module, "_running_java_under", return_value=[]):
                rig_up_module.rig_up(rig, root / "queue", ["MagicLib"], doctor=_fake_doctor("PASS"), today="2026-12-20")
            state = json.loads((rig / "rig_up_state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["date"], "2026-12-20")
        self.assertEqual([e["id"] for e in state["enabled"]], ["lw_lazylib", "MagicLib"])
        self.assertEqual(state["core_build"], BUILD)
        self.assertEqual(state["created"]["core_build"], BUILD)
        self.assertEqual([lib["id"] for lib in state["created"]["libraries"]], ["lw_lazylib", "MagicLib"])


class CliTests(unittest.TestCase):
    def test_the_command_prints_json_and_exits_2_on_a_refusal(self) -> None:
        from bridgeforge.cli import main

        with resolved_temp_dir() as root:
            core = _core(root)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(rig_create, "_run_doctor", return_value={"status": "WARN", "checks": []}), redirect_stdout(out):
                code = main(["rig-create-test", "--core", str(core), "--name", "_rig-c", "--into", str(root / "ops"), "--json"])
            with redirect_stderr(err):
                again = main(["rig-create-test", "--core", str(core), "--name", "_rig-c", "--into", str(root / "ops")])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["core_build"], BUILD)
        self.assertEqual(again, 2)
        self.assertIn("already exists", err.getvalue())


if __name__ == "__main__":
    unittest.main()
