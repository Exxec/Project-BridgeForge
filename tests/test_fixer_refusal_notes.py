"""Fixer follow-ups to 104.8 (ROADMAP-3 item 104.10): full-width punctuation in JSON, the addNebulaFromPNG age, and per-file
refusals a fixer reports beside the changes it made."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from bridgeforge.fixers import FixerError, apply_fix, compute_fix
from bridgeforge.scan.scan_json import _parse_json
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

INFO = '{"id":"demo","name":"Demo","version":"1.0","gameVersion":"0.98a-RC8"}'
FIX = "fullwidth-punctuation-in-text"


def _fix_one(name: str, before: str) -> tuple[str, list[str]]:
    with resolved_temp_dir() as root:
        _write(root / "mod_info.json", INFO)
        path = root / "data" / name
        _write(path, before)
        plan = compute_fix(root, FIX, {})
        apply_fix(plan)
        return path.read_text(encoding="utf-8"), plan.notes


class FullwidthJsonTests(unittest.TestCase):
    def test_a_fullwidth_quote_or_backslash_in_a_json_string_is_escaped(self) -> None:
        # The line rule made `＂` a bare `"`, which ends a JSON string early (RC10 json.jar JSONTokener.nextString: `"` and `'`
        # end a string; `\"`, `\'`, `\\` and `\/` are the escapes it accepts, javap 2026-12-19).
        before = ('{\n  "desc":"He said ＂no＂，twice ＼o",\n'
                  "  'name':'It＇s ＂fine＂',\n"
                  '  "plain":"a：b", # note＂ here\n'
                  '}\n')
        after, notes = _fix_one("hulls/demo.ship", before)
        parsed, _ = _parse_json(after)
        self.assertEqual(parsed, {"desc": 'He said "no", twice \\o', "name": "It's \"fine\"", "plain": "a:b"})
        self.assertIn('# note" here', after)  # a comment is not parsed: converted as written
        self.assertEqual(notes, [])

    def test_json_marks_that_would_become_syntax_or_a_comment_are_refused(self) -> None:
        # Outside a string every one of `,:]}/\\"[{;=#` ends an unquoted value (nextValue's terminator string, javap 2026-12-19).
        # The game's `#` pass (RC10 LoadingUtils, javap 2026-12-21) counts every `"`, escaped or not, and no `'`: a line it
        # would cut elsewhere than org.json's comment is refused; `//` outside a string is never stripped (104.10 remainder).
        game_pass, outside = "the game's '#' pass", "outside a string would become JSON syntax"
        cases = {"bareword comma": ('{"id":foo，bar}\n', outside),
                 "bareword colon": ('{"id":foo：bar}\n', outside),
                 "hash in a single-quoted string": ("{'desc':'costs ＃5'}\n", game_pass),
                 "converted quote escaped before a hash": ('{"desc":"a ＂ #1"}\n', game_pass),
                 # review: the author's `\"` already makes the game keep this `#`, so the file does not load; the converted
                 # `\"` would even the count and make it load: refused, as the original line is not consistent
                 "author's line already not loadable": ('{"a":"x\\"y＂z", # c\n', game_pass),
                 "double slash outside a string": ('{"a":"x，y"} // note\n', "'//' outside a string")}
        for label, (before, rule) in cases.items():
            with self.subTest(label), resolved_temp_dir() as root:
                _write(root / "mod_info.json", INFO)
                path = root / "data" / "config" / "demo.json"
                _write(path, before)
                with self.assertRaisesRegex(FixerError, rf"demo\.json:line 1: .*{rule}"):
                    compute_fix(root, FIX, {})
                self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_a_quote_inside_an_unquoted_value_is_text_and_only_org_json_line_breaks_count(self) -> None:
        # Review of 104.10: nextValue opens a string only as a value's first character, so `don't` and `it's` are bareword
        # text; and nextString ends a string at \n, \r or NUL only, where str.splitlines also splits at U+2028.
        after, _ = _fix_one("config/demo.json", '{it\'s: "say ＂hi＂"}\n')
        self.assertEqual(after, '{it\'s: "say \\"hi\\""}\n')  # `it's` is a bareword key; the string's quotes escaped
        after, _ = _fix_one("config/demo.json", '{"d": "a\u2028", e: "x＂y"}\n')
        self.assertEqual(_parse_json(after)[0], {"d": "a\u2028", "e": 'x"y'})
        for before in ('{name: don\'t stop，please}\n', '{"d": "a\u2028b", e: hi，there}\n'):
            with self.subTest(before), resolved_temp_dir() as root:
                _write(root / "mod_info.json", INFO)
                _write(root / "data" / "config" / "demo.json", before)
                with self.assertRaisesRegex(FixerError, "outside a string"):
                    compute_fix(root, FIX, {})

    def test_a_single_slash_or_a_hash_free_line_still_converts(self) -> None:
        after, _ = _fix_one("config/demo.json", '{"desc":"and／or！"}\n')
        self.assertEqual(_parse_json(after)[0], {"desc": "and/or!"})

    def test_a_double_slash_inside_a_string_converts(self) -> None:
        after, _ = _fix_one("config/demo.json", '{"url":"http:／／example"}\n')  # RC10 loads it as text (RC8-74)
        self.assertEqual(after, '{"url":"http://example"}\n')

    def test_a_hash_inside_a_double_quoted_string_converts(self) -> None:
        # RC10 LoadingUtils keeps a `#` while an odd number of `"` precede it (javap 2026-12-21)
        after, _ = _fix_one("config/demo.json", '{"desc":"costs ＃5"} # note＃\n')
        self.assertEqual(after, '{"desc":"costs #5"} # note#\n')

    def test_the_game_comment_pass_model(self) -> None:
        from bridgeforge.scan.scan_json_load import game_comment_start
        self.assertEqual(game_comment_start('"a#b" # c'), 6)
        self.assertEqual(game_comment_start('"a\\" #b"'), 5)  # the escape does not hide the quote from the game
        self.assertEqual(game_comment_start("'a#b'"), 2)  # a single quote is not tracked
        self.assertIsNone(game_comment_start('"#"'))


class RefusalNoteTests(unittest.TestCase):
    def _mod(self, root: Path) -> Path:
        _write(root / "mod_info.json", INFO)
        _write(root / "data" / "config" / "good.json", '{"desc":"one，two"}\n')
        _write(root / "data" / "config" / "bad.json", '{"desc":foo，bar}\n')
        return root

    def test_a_plan_carries_the_files_it_refused_beside_its_changes(self) -> None:
        with resolved_temp_dir() as root:
            plan = compute_fix(self._mod(root), FIX, {})
        self.assertEqual([Path(c.path).name for c in plan.changes], ["good.json"])
        self.assertEqual(len(plan.notes), 1)
        self.assertIn("data/config/bad.json:line 1", plan.notes[0])

    def test_notes_are_only_this_runs(self) -> None:
        # The options dict is the fixer's side of the channel; a reused dict must not carry an earlier run's notes forward.
        with resolved_temp_dir() as root:
            self._mod(root)
            options = {"partial_refusals": ["an earlier run's note"]}
            plan = compute_fix(root, FIX, options)
        self.assertEqual(len(plan.notes), 1)
        self.assertNotIn("an earlier run's note", plan.notes)

    def test_fix_prints_the_refusals_in_a_dry_run_and_with_apply(self) -> None:
        from bridgeforge.cli import main

        for extra in ([], ["--apply"], ["--json"], ["--apply", "--json"]):
            with self.subTest(extra), resolved_temp_dir() as root:
                self._mod(root)
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    main(["fix", str(root), "--finding", FIX, *extra])
                text = out.getvalue()
                if "--json" in extra:
                    self.assertIn("data/config/bad.json:line 1", " ".join(json.loads(text)["refused"]))
                else:
                    self.assertIn("Refused: data/config/bad.json:line 1", text)

    def test_a_refusal_repeated_by_a_later_round_is_listed_once(self) -> None:
        # Revive keeps every round's entries; a fixer that changes files in two rounds refuses the same file in both.
        from bridgeforge.revive_jars import partial_refusals

        note = {"finding": FIX, "state": "FIXER_REFUSED", "reason": "a.json:line 1 (left for review)", "partial": True}
        entries = [note, {"finding": FIX, "state": "READY_NOT_APPLIED"}, dict(note), {**note, "partial": False, "reason": "whole"}]
        self.assertEqual(partial_refusals(entries), [{"finding": FIX, "reason": "a.json:line 1 (left for review)"}])

    def test_revive_lists_the_refusals_in_revive_md_and_json(self) -> None:
        from bridgeforge.revive import revive

        for apply in (False, True):
            with self.subTest(apply=apply), resolved_temp_dir() as root:
                workspace = root / "In operation" / "Demo"
                self._mod(workspace / "working")
                result = revive(workspace, apply=apply)
                report = (workspace / "reports" / "revive" / "REVIVE.md").read_text(encoding="utf-8")
                stored = json.loads((workspace / "reports" / "revive" / "REVIVE.json").read_text(encoding="utf-8"))
            self.assertEqual([item["finding"] for item in result["fixer_refusals"]], [FIX])
            self.assertIn("data/config/bad.json:line 1", result["fixer_refusals"][0]["reason"])
            self.assertEqual(stored["fixer_refusals"], result["fixer_refusals"])
            self.assertIn("## Files fixers left alone (1)", report)
            self.assertIn(f"- `{FIX}`: ", report)
            self.assertEqual(result["fixers_not_run"], [])  # a refusal is not a fixer that could not run (104.6's exit 1)


if __name__ == "__main__":
    unittest.main()
