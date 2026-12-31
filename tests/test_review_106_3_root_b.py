"""ROADMAP-3 106.3, root files, second batch (independent review of 2026-12-30): one test for each fault found."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
import types
import unittest
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from bridgeforge import checks_index, hygiene, skill_check, suite_graph
from bridgeforge.scan.scanner import scan_mod
from bridgeforge.translation import apply_translation, export_translation
from bridgeforge.translation_apply import _apply_jar, _mirror_jar_strings_to_sources
from bridgeforge.translation_formats import _decode_java_string, _encode_java_string, _jsonlike_strings
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_skill_check import _parser


class CommandsPageTests(unittest.TestCase):
    def test_the_page_is_the_same_wherever_it_is_made(self) -> None:
        here = checks_index.build_commands_index()
        self.assertIn("| `--root` ROOT | default this checkout | the folder holding Done/", here)
        self.assertIn("default current directory", here)
        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"BRIDGEFORGE_DATA_ROOT": str(root)}):
            before = Path.cwd()
            os.chdir(root)
            try:
                self.assertEqual(checks_index.build_commands_index(), here)
                self.assertEqual((os.environ["BRIDGEFORGE_DATA_ROOT"], Path.cwd().resolve()), (str(root), root.resolve()))
            finally:
                os.chdir(before)


class TestedFindingTests(unittest.TestCase):
    def test_a_longer_name_and_a_line_that_says_absent_test_nothing(self) -> None:
        for line, tested in (('self.assertIn("jar-linkage-unresolved", ids)', False), ('self.assertEqual(_ids(result, "jar-linkage"), [])', False),
                             ('self.assertEqual(_ids(result, "jar-linkage"), ["a"])', True), ("self.assertIn('jar-linkage', ids)", True)):
            with self.subTest(line):
                self.assertEqual(checks_index._tests_naming("jar-linkage", {"test_x": line}), ["test_x"] if tested else [])
        self.assertEqual(checks_index._tests_naming("jar-{...}", {"test_x": 'self.assertIn("jar-linkage", ids)'}), ["test_x"])

    def test_the_two_ids_that_only_absent_lines_named(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "a" / "mod_info.json", '{"id": "a", "name": "A", "version": "1", "jars": ["jars/a.jar"]}')
            _write(root / "a" / "jars" / "a.jar", "not a zip")
            _write(root / "b" / "mod_info.json", '{"id": {{{')
            self.assertIn("unreadable-jar", {finding.id for finding in scan_mod(root / "a").findings})
            self.assertIn("unverified-mod-info-syntax", {finding.id for finding in scan_mod(root / "b").findings})


class HygieneTests(unittest.TestCase):
    def test_a_build_that_goes_on_is_ended_at_its_limit(self) -> None:
        with resolved_temp_dir() as root:
            _write(root / "slow.py", "import time, pathlib\nprint('begun', flush=True)\ntime.sleep(20)\npathlib.Path('done').write_text('x')\n")
            began = time.monotonic()
            with mock.patch.object(hygiene, "BUILD_TIMEOUT_SECONDS", 3):
                result = hygiene._check_build(root, f'"{sys.executable}" slow.py')
            self.assertLess(time.monotonic() - began, 15)
            self.assertEqual((result["status"], result["exit_code"], result["tail"][-1]), (hygiene.FINDING, None, "timed out after 3 seconds"))
            _write(root / "ok.py", "print('fine')\n")
            self.assertEqual(hygiene._check_build(root, f'"{sys.executable}" ok.py')["tail"], ["fine"])

    def test_the_names_a_java_file_offers(self) -> None:
        text = "public class Old extends Base {\n  // public void gone() {}\n  /* public int also() { } */\n  public static List<String> names(int a) { }\n  public Old() { }\n  public int field = f();\n}\npublic record Pair(int a) {}\npublic interface I extends J {}"
        self.assertEqual(hygiene._public_names("Old.java", text), {"Old", "names", "Pair", "I"})

    def test_an_install_whose_checkout_is_gone(self) -> None:
        with resolved_temp_dir() as root:
            for folder, status in ((root, hygiene.PASS), (root / "gone", hygiene.FINDING)):
                said = json.dumps({"url": folder.as_uri(), "dir_info": {"editable": True}})
                result = hygiene._check_installed(root, types.SimpleNamespace(version="1", read_text=lambda _name, said=said: said))
                self.assertEqual(result["status"], status, result)
            self.assertIn("is gone", result["reason"])


class SkillCheckTests(unittest.TestCase):
    def said(self, text: str) -> list[str]:
        with resolved_temp_dir() as root:
            return [row.why for row in skill_check.check_text("s.md", text, _parser(), root, root)]

    def test_words_that_forbid_something_else_excuse_nothing(self) -> None:
        for wrong in ("If you cannot push, use `git push --force`.", "If the push can't go through, run `git push --force`.", "Don't worry: `git reset --hard origin/main` puts it right.",
                      "If git refuses, run `git push --force`.", "`git push --force` is not dangerous on your own branch.", "```bash\ngit push --force  # when the push is refused\n```"):
            with self.subTest(wrong):
                self.assertEqual(len(self.said(wrong)), 1)
        for fine in ("If git refuses, never run `git push --force`.", "When a push fails, do not use `git push --force`.", "`git push --force` is never used.", "`git push --force` is not allowed.",
                     "```bash\ngit push --force  # never, also when the push is refused\n```"):
            with self.subTest(fine):
                self.assertEqual(self.said(fine), [])

    def test_a_wrong_name_is_seen_however_it_is_written_or_started(self) -> None:
        for wrong in ("target_bump X", "scan_mod M", "Scan M"):
            with self.subTest(wrong):
                self.assertEqual(self.said(f"`bridgeforge {wrong}`"), [f"there is no command {wrong.split()[0]}"])
        for line in ("time bridgeforge skan", "nohup bridgeforge skan", "timeout 60 bridgeforge skan", "sudo -E bridgeforge skan", "if bridgeforge skan", "(cd x && bridgeforge skan)"):
            with self.subTest(line):
                self.assertEqual(self.said(f"```bash\n{line}\n```"), ["there is no command skan"])
        self.assertEqual(self.said("`bridgeforge COMMAND`, `bridgeforge <command>`, `echo bridgeforge skan`"), [])


class MergedBranchTests(unittest.TestCase):
    def test_an_old_branch_counts_from_its_merge(self) -> None:
        def git(*words: str, day: int = 1) -> str:
            when = f"2026-01-{day:02d}T12:00:00+00:00"
            env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *words], cwd=root, env=env, check=True, capture_output=True, text=True).stdout.strip()

        with resolved_temp_dir() as root:
            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "a")
            git("checkout", "-q", "-b", "side")
            git("commit", "-q", "--allow-empty", "-m", "old work", day=2)
            git("checkout", "-q", "main")
            git("commit", "-q", "--allow-empty", "-m", "b", day=22)
            pin = git("rev-parse", "HEAD")
            git("merge", "-q", "--no-ff", "-m", "merge", "side", day=22)
            state, text = suite_graph.commit_state(pin, root, datetime(2026, 1, 22, 13, tzinfo=timezone.utc))
        self.assertEqual((state, text.split(", ")[1]), (suite_graph.BEHIND, "2 commit(s) and 0 day(s) behind"))


class TranslationTests(unittest.TestCase):
    def test_a_class_nobody_translates_does_not_stop_the_jar(self) -> None:
        with resolved_temp_dir() as root:
            with zipfile.ZipFile(root / "m.jar", "w") as jar:
                jar.writestr("__MACOSX/a/._Foo.class", b"not a class")
            data, taken = _apply_jar(root / "m.jar", {}, [])
        self.assertEqual(taken, [])
        with zipfile.ZipFile(io.BytesIO(data)) as jar:
            self.assertEqual(jar.read("__MACOSX/a/._Foo.class"), b"not a class")

    def test_a_source_that_keeps_its_text_is_named(self) -> None:
        entry = {"source": "红色舰队", "translation": "Red Fleet", "context": {"class": "a/Foo"}}
        for encoding, named in (("gb18030", True), ("utf-8", False)):
            with self.subTest(encoding), resolved_temp_dir() as root:
                (root / "src" / "a").mkdir(parents=True)
                (root / "src/a/Foo.java").write_bytes('class Foo { String s = "红色舰队"; }'.encode(encoding))
                problems: list[str] = []
                planned: dict[str, bytes] = {}
                _mirror_jar_strings_to_sources(root, [entry], Counter(), planned, problems)
                self.assertEqual((len(problems), len(planned)), (1, 0) if named else (0, 1))
                self.assertEqual("src/a/Foo.java" in "".join(problems), named)

    def test_chinese_without_quotes_is_exported_and_applied(self) -> None:
        text = '{name:红色 舰队, "k":红, plain:abc, on:true // 注释\n, list:[蓝, 1]}'
        self.assertEqual([(value, is_key) for _s, _e, value, _path, is_key in _jsonlike_strings(text)], [("红色 舰队", False), ("k", True), ("红", False), ("蓝", False)])
        with resolved_temp_dir() as root:
            _write(root / "mod" / "mod_info.json", '{"id": "m", "name": "M", "version": "1"}')
            _write(root / "mod" / "data" / "x.json", text)
            document = export_translation(root / "mod")
            units = document["entries"]
            self.assertEqual([unit["source"] for unit in units], ["红色 舰队", "红", "蓝"])
            done = {"红色 舰队": "Red Fleet", "红": "Red", "蓝": "Blue"}
            result = apply_translation(root / "mod", {**document, "entries": [{**unit, "translation": done[unit["source"]]} for unit in units]}, root / "out")
            self.assertEqual(result["problems"], [])
            written = next((root / "out").rglob("x.json")).read_text(encoding="utf-8")
        self.assertEqual(written, '{name:"Red Fleet", "k":"Red", plain:abc, on:true // 注释\n, list:["Blue", 1]}')

    def test_a_character_of_two_halves_in_java(self) -> None:
        self.assertEqual(_encode_java_string("A😀B é"), '"A\\ud83d\\ude00B \\u00e9"')
        self.assertEqual(_decode_java_string('"A\\ud83d\\ude00B"'), "A😀B")


if __name__ == "__main__":
    unittest.main()
