"""A rig launcher travels with its rig (ROADMAP-3 93.9): the JDK is named relative to the launcher, and every reader follows it."""
from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

from bridgeforge import env_check, run_manifest
from bridgeforge.bytecode.java_matrix import build_launcher, launcher_jdk
from tests.support import resolved_temp_dir

SET_RT = "@ECHO OFF\r\nSET RT=%~dp0\r\n"


def _jdk(home: Path, version: str = "25.0.4") -> Path:
    (home / "bin").mkdir(parents=True)
    (home / "bin" / "java.exe").write_bytes(b"placeholder")
    (home / "release").write_text(f'JAVA_VERSION="{version}"\n', encoding="utf-8")
    return home


class LauncherJdkTests(unittest.TestCase):
    def test_a_jdk_beside_or_inside_the_rig_is_named_relative_to_the_launcher(self) -> None:
        with resolved_temp_dir() as root:
            ops = root / "ops"
            self.assertEqual(launcher_jdk(ops / "_rig" / "jdk-25", ops / "_rig-0985a"), "%RT%..\\_rig\\jdk-25")
            self.assertEqual(launcher_jdk(ops / "_rig-0985a" / "jdk" / "jdk-25", ops / "_rig-0985a"), "%RT%jdk\\jdk-25")

    def test_a_jdk_elsewhere_stays_absolute(self) -> None:
        with resolved_temp_dir() as root:
            for home in (root / "tools" / "jdk-25", root / "ops-other" / "jdk-25", root / "ops"):
                self.assertEqual(launcher_jdk(home, root / "ops" / "_rig-0985a"), str(home))


    def test_a_rig_directly_on_a_drive_does_not_count_the_whole_drive_as_beside_it(self) -> None:
        drive = Path(Path.cwd().anchor)
        self.assertEqual(launcher_jdk(drive / "tools" / "jdk-25", drive / "_rig-x"), str(drive / "tools" / "jdk-25"))
        self.assertEqual(launcher_jdk(drive / "_rig-x" / "jdk-25", drive / "_rig-x"), "%RT%jdk-25")


class ReaderTests(unittest.TestCase):
    def test_the_manifest_and_env_check_follow_the_launcher_after_the_folder_moved(self) -> None:
        with resolved_temp_dir() as root:
            ops = root / "ops"
            rig = ops / "_rig-0985a"
            rig.mkdir(parents=True)
            text = build_launcher(launcher_jdk(_jdk(ops / "_rig" / "jdk-25"), rig), "direct", 25)
            (rig / "run-j25-direct.bat").write_text(text, encoding="utf-8", newline="")
            moved = root / "moved here"
            ops.rename(moved)
            rig, java = moved / "_rig-0985a", moved / "_rig" / "jdk-25" / "bin" / "java.exe"
            bat = rig / "run-j25-direct.bat"
            found = run_manifest._launcher_files(rig, bat)[1]
            self.assertEqual(found, str(java))
            self.assertEqual(run_manifest._resolve_java_executable(rig, bat, found), java)
            self.assertEqual(run_manifest._java_version(rig, bat, found), "25.0.4")
            checked = env_check.env_check(bat)
        self.assertEqual(checked["java"], str(java))
        self.assertEqual(checked["java_major"], 25)

    def test_a_variable_the_launcher_does_not_set_to_its_own_folder_is_not_guessed(self) -> None:
        with resolved_temp_dir() as root:
            bat = root / "run.bat"
            for head, java in (("", "%RT%jdk\\bin\\java.exe"), ("SET RT=C:\\elsewhere\\\r\n", "%RT%jdk\\bin\\java.exe"),
                               (SET_RT + "SET RT=C:\\elsewhere\\\r\n", "%RT%jdk\\bin\\java.exe"),
                               (SET_RT + 'IF EXIST x SET "RT=C:\\elsewhere\\"\r\n', "%RT%jdk\\bin\\java.exe"),
                               ("REM SET RT=%~dp0\r\n", "%RT%jdk\\bin\\java.exe"), (SET_RT, "%JAVA_HOME%\\bin\\java.exe")):
                bat.write_text(f'{head}"{java}" -Xmx4g\r\n', encoding="utf-8", newline="")
                found = run_manifest._launcher_files(root, bat)[1]
                self.assertEqual(found, java, head)
                self.assertIsNone(run_manifest._resolve_java_executable(root, bat, found), head)

    def test_a_variable_set_after_java_starts_is_not_used(self) -> None:
        with resolved_temp_dir() as root:
            bat = root / "run.bat"
            bat.write_text('"%RT%jdk\\bin\\java.exe" -Xmx4g\r\nSET RT=%~dp0\r\n', encoding="utf-8", newline="")
            self.assertEqual(run_manifest._launcher_files(root, bat)[1], "%RT%jdk\\bin\\java.exe")

    def test_a_commented_out_java_is_not_the_one_that_ran(self) -> None:
        with resolved_temp_dir() as root:
            java = _jdk(root / "jdk") / "bin" / "java.exe"
            bat = root / "run.bat"
            bat.write_text('REM old: "C:\\old\\bin\\java.exe"\r\n' + SET_RT + '"%RT%jdk\\bin\\java.exe" -Xmx4g\r\n', encoding="utf-8", newline="")
            self.assertEqual(run_manifest._launcher_files(root, bat)[1], str(java))

    def test_a_rig_moved_without_its_jdk_is_reported(self) -> None:
        with resolved_temp_dir() as root:
            rig = root / "ops" / "_rig-x"
            rig.mkdir(parents=True)
            jdk = _jdk(root / "ops" / "_rig" / "jdk-25")
            (rig / "run-j25-direct.bat").write_text(build_launcher(launcher_jdk(jdk, rig), "direct", 25), encoding="utf-8", newline="")
            self.assertNotIn("launcher-java-missing", [f["id"] for f in env_check.env_check(rig / "run-j25-direct.bat")["findings"]])
            alone = root / "alone"
            rig.rename(alone)
            self.assertIn("launcher-java-missing", [f["id"] for f in env_check.env_check(alone / "run-j25-direct.bat")["findings"]])

    def test_the_batch_folder_variable_itself_is_followed(self) -> None:
        with resolved_temp_dir() as root:
            java = _jdk(root / "jdk") / "bin" / "java.exe"
            bat = root / "run.bat"
            bat.write_text('"%~dp0jdk\\bin\\java.exe" -Xmx4g\r\n', encoding="utf-8", newline="")
            self.assertEqual(run_manifest._launcher_files(root, bat)[1], str(java))

    @unittest.skipUnless(os.name == "nt", "cmd.exe")
    def test_cmd_starts_the_same_file_the_readers_name(self) -> None:
        with resolved_temp_dir() as root:
            rig = root / "a b" / "_rig-x"
            (rig / "starsector-core").mkdir(parents=True)
            tool = root / "a b" / "_rig" / "jdk" / "bin" / "java.exe"
            tool.parent.mkdir(parents=True)
            tool.write_bytes(Path(os.environ["SystemRoot"], "System32", "whoami.exe").read_bytes())
            bat = rig / "run.bat"
            bat.write_text(SET_RT + 'CD /D "%RT%starsector-core"\r\n"%RT%..\\_rig\\jdk\\bin\\java.exe"\r\n', encoding="utf-8", newline="")
            done = subprocess.run(["cmd.exe", "/d", "/c", str(bat)], capture_output=True, timeout=60, check=False)
            self.assertEqual(env_check.read_launch(bat)["java"], str(tool))
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
