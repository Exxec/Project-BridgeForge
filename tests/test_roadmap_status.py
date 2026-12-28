"""ROADMAP-3 item 101: Status lines on the roadmap's sub-items, their grammar, `apply_table` and the lint ratchet."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from bridgeforge.cli import main
from bridgeforge.roadmap_lint import roadmap_text, violations
from bridgeforge.roadmap_status import (StatusError, analyse, apply_table, lint, load_status_baseline, parse_status,
                                        prune_baseline, read_raw)
from tests.support import resolved_temp_dir

ROOT = Path(__file__).resolve().parent.parent

# Each form the active page uses: a bold-titled sub-item, a size-tagged one, a G id, one without a bold title, a "Done"
# marker before the title, lettered parts, an interstitial column-0 paragraph, and a top-level item with no sub-items.
ROADMAP = """**12. A hotfix (owner 2026-12-17).** The owner asked for it.
- 12.9 **Rule commands.** Body text
  continued.
  - (a) a lettered part;
  - (b) another.

- 12.2 (M) **Port the four.** Approved.
Found during 12.2, queued the same way:
- 12.3 **Done 2026-11-25.** **Repoint the rigs.** Done.
- 12.G2 **Sequencing and proof**: closure.
  - P1 and P2 labelled parts.
- 12.4 Open: a dormant verdict, no bold title.

**11. A top-level item without sub-items (owner 2026-10-22).** Goal text.
Second line.

## A section

Some prose.
"""


class GrammarTests(unittest.TestCase):
    def test_every_state_parses_with_its_detail_date_and_prs(self) -> None:
        cases = {
            "OPEN": ("OPEN", "", "", []),
            "OPEN (remainder: (b), (c); (d) #283, (e)/(h) #285)": ("OPEN", "remainder: (b), (c); (d) #283, (e)/(h) #285", "", [283, 285]),
            "PR #281": ("PR", "", "", [281]),
            "PR #281, #283 (review fixes)": ("PR", "review fixes", "", [281, 283]),
            "NEEDS-LIVE (a run on Test1)": ("NEEDS-LIVE", "a run on Test1", "", []),
            "NEEDS-OWNER (keep or cull)": ("NEEDS-OWNER", "keep or cull", "", []),
            "PARKED (owner 2026-11-17)": ("PARKED", "", "2026-11-17", []),
            "PARKED (owner 2026-11-17: after the G series)": ("PARKED", "after the G series", "2026-11-17", []),
            "DONE 2026-11-27": ("DONE", "", "2026-11-27", []),
            "DONE 2026-11-27 (#270, #271)": ("DONE", "", "2026-11-27", [270, 271]),
            "DONE 2026-11-27 (#270) (menu reading)": ("DONE", "menu reading", "2026-11-27", [270]),
            "DONE 2026-11-27 (menu reading)": ("DONE", "menu reading", "2026-11-27", []),
            "CLOSED (superseded by 94.G1)": ("CLOSED", "superseded by 94.G1", "", []),
        }
        for text, (state, detail, date, prs) in cases.items():
            with self.subTest(text):
                self.assertEqual(parse_status(text), {"state": state, "detail": detail, "date": date, "prs": prs})

    def test_malformed_states_are_refused(self) -> None:
        for text in ("open", "DONE", "DONE yesterday", "PR 281", "NEEDS-LIVE", "NEEDS-OWNER keep", "PARKED (2026-11-17)",
                     "CLOSED", "WIP (x)", "OPEN (unclosed", "PARKED (owner 2026-1-17)"):
            with self.subTest(text):
                self.assertIsNone(parse_status(text))


class SegmentTests(unittest.TestCase):
    def test_each_form_is_an_item_and_lettered_parts_are_not(self) -> None:
        result = analyse(ROADMAP)
        statusable = [i.id for i in result["items"] if i.statusable]
        self.assertEqual(statusable, ["12.9", "12.2", "12.3", "12.G2", "12.4", "11"])
        titles = {i.id: i.title for i in result["items"]}
        self.assertEqual(titles["12.3"], "Repoint the rigs")
        self.assertEqual(titles["12.4"], "Open: a dormant verdict, no bold title")
        self.assertEqual(titles["12"], "A hotfix (owner 2026-12-17)")
        self.assertEqual(result["unstatused"], statusable)
        self.assertEqual(result["errors"], [])

    def test_a_duplicate_id_a_second_status_and_a_malformed_status_are_errors(self) -> None:
        dup = ROADMAP.replace("- 12.4 Open", "- 12.9 Open")
        self.assertIn("id 12.9 heads 2 items", analyse(dup)["errors"][0]["error"])
        two = ROADMAP.replace("  continued.\n", "  continued.\n  Status: OPEN\n  Status: DONE 2026-11-01\n")
        self.assertEqual([e["error"][:18] for e in analyse(two)["errors"]], ["second Status line"])
        bad = ROADMAP.replace("  continued.\n", "  continued.\n  Status: done\n")
        self.assertEqual(analyse(bad)["errors"][0]["error"], "malformed Status line")
        indented = ROADMAP.replace("  continued.\n", "  continued.\n    Status: OPEN\n")
        self.assertEqual(analyse(indented)["errors"][0]["error"], "malformed Status line")
        on_parent = ROADMAP.replace("The owner asked for it.\n", "The owner asked for it.\n  Status: OPEN\n")
        self.assertEqual(analyse(on_parent)["errors"][0]["error"], "Status line on an item with sub-items")
        orphan = ROADMAP.replace("Some prose.\n", "Some prose.\n  Status: OPEN\n")
        self.assertEqual(analyse(orphan)["errors"][0]["error"], "Status line outside any statusable item")


TABLE = {"12.9": "OPEN (remainder: (b))", "12.2": "PR #281", "12.3": "DONE 2026-11-25 (#270)", "12.G2": "NEEDS-LIVE (a run)",
         "12.4": "CLOSED (superseded)", "11": "PARKED (owner 2026-11-17: after the G series)"}


class ApplyTableTests(unittest.TestCase):
    def test_status_lines_go_last_in_each_body_before_blank_lines_and_interstitial_paragraphs(self) -> None:
        out = apply_table(ROADMAP, TABLE)
        self.assertIn("  - (b) another.\n  Status: OPEN (remainder: (b))\n\n- 12.2", out)
        self.assertIn("Approved.\n  Status: PR #281\nFound during 12.2", out)
        self.assertIn("  - P1 and P2 labelled parts.\n  Status: NEEDS-LIVE (a run)\n- 12.4", out)
        self.assertIn("no bold title.\n  Status: CLOSED (superseded)\n\n**11.", out)
        self.assertIn("Second line.\n  Status: PARKED (owner 2026-11-17: after the G series)\n\n## A section", out)
        result = analyse(out)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["unstatused"], [])
        self.assertEqual(result["statuses"]["12.3"]["prs"], [270])

    def test_applying_twice_gives_the_same_bytes_and_a_change_replaces_in_place(self) -> None:
        once = apply_table(ROADMAP, TABLE)
        self.assertEqual(apply_table(once, TABLE), once)
        changed = apply_table(once, {"12.2": "DONE 2026-12-18 (#281)"})
        self.assertEqual(len(changed.splitlines()), len(once.splitlines()))
        self.assertIn("Approved.\n  Status: DONE 2026-12-18 (#281)\nFound", changed)
        self.assertNotIn("PR #281", changed)

    def test_only_status_lines_change_and_crlf_is_kept(self) -> None:
        crlf = ROADMAP.replace("\n", "\r\n")
        out = apply_table(crlf, TABLE)
        self.assertNotIn("\n", out.replace("\r\n", ""))
        self.assertEqual([line for line in out.splitlines() if not line.startswith("  Status: ")], crlf.splitlines())

    def test_mixed_line_endings_are_refused_and_other_separators_survive(self) -> None:
        mixed = ROADMAP.replace("Approved.\n", "Approved.\r\n")
        with self.assertRaisesRegex(StatusError, "mixes CRLF and LF"):
            apply_table(mixed, {"12.2": "OPEN"})
        odd = ROADMAP.replace("Body text", "Body\x0ctext\u2028here")  # str.splitlines would break these lines
        out = apply_table(odd, {"12.9": "OPEN"})
        self.assertEqual(out, odd.replace("  - (b) another.\n", "  - (b) another.\n  Status: OPEN\n"))
        no_newline = ROADMAP.split("\n\n## A section")[0]  # ends "Second line." with no line break
        self.assertEqual(apply_table(no_newline, {"11": "OPEN"}), no_newline + "\n  Status: OPEN")

    def test_an_unknown_id_a_bad_value_or_a_roadmap_with_errors_changes_nothing(self) -> None:
        for table in ({"12.7": "OPEN"}, {"12": "OPEN"}, {"12.9": "done"}, {"12.9": "OPEN\n- 12.8 **x**"}, {"12.9": 3}):
            with self.subTest(table), self.assertRaises(StatusError):
                apply_table(ROADMAP, table)
        with self.assertRaises(StatusError):
            apply_table(ROADMAP.replace("- 12.4 Open", "- 12.9 Open"), {"12.2": "OPEN"})

    def test_a_status_line_anywhere_in_the_body_counts_and_is_replaced_where_it_stands(self) -> None:
        # Open PRs append lines to item bodies, so a Status line need not stay last (coordinator 2026-12-18).
        mid = ROADMAP.replace("  continued.\n", "  continued.\n  Status: OPEN\n")
        self.assertEqual(analyse(mid)["statuses"]["12.9"]["state"], "OPEN")
        self.assertEqual(analyse(mid)["errors"], [])
        out = apply_table(mid, {"12.9": "DONE 2026-12-18 (#300)"})
        self.assertIn("  continued.\n  Status: DONE 2026-12-18 (#300)\n  - (a)", out)
        self.assertEqual(out.count("Status:"), 1)

    def test_the_guards_refuse_a_change_to_another_line_or_a_second_run_that_differs(self) -> None:
        from unittest import mock

        import bridgeforge.roadmap_status as module
        real = module._apply_once
        with mock.patch.object(module, "_apply_once", lambda text, table: real(text, table).replace("Approved.", "Changed.")):
            with self.assertRaisesRegex(StatusError, "not a Status line"):
                apply_table(ROADMAP, {"12.2": "OPEN"})
        calls = []

        def unstable(text: str, table: dict) -> str:
            calls.append(text)
            return real(text, table) + ("\n" if len(calls) > 1 else "")

        with mock.patch.object(module, "_apply_once", unstable):
            with self.assertRaisesRegex(StatusError, "twice"):
                apply_table(ROADMAP, {"12.2": "OPEN"})

    def test_the_cli_applies_a_table_file_and_dry_run_writes_nothing(self) -> None:
        with resolved_temp_dir() as root:
            roadmap, table = root / "ROADMAP-3.md", root / "table.json"
            roadmap.write_bytes(ROADMAP.encode("utf-8"))
            table.write_text(json.dumps(TABLE), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["roadmap-status", "apply", str(table), "--roadmap", str(roadmap), "--dry-run"]), 0)
            self.assertIn("12.2: (none) -> PR #281", out.getvalue())
            self.assertEqual(read_raw(roadmap), ROADMAP)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["roadmap-status", "apply", str(table), "--roadmap", str(roadmap)]), 0)
            self.assertEqual(read_raw(roadmap), apply_table(ROADMAP, TABLE))
            table.write_text(json.dumps({"99.1": "OPEN"}), encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["roadmap-status", "apply", str(table), "--roadmap", str(roadmap)]), 1)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["roadmap-status", "show", "--roadmap", str(roadmap)]), 0)


class MergedTests(unittest.TestCase):
    """`roadmap-status merged N`: 25 items had to be set by hand after pull request 405."""

    TABLE = {"12.2": "PR #281", "12.3": "PR #281 (remainder: a run)", "12.4": "DONE 2026-12-01 (#281)", "12.9": "PR #282"}

    def _run(self, *extra: str, answer: str = '{"state": "MERGED", "mergedAt": "2026-12-28T12:00:00Z"}') -> tuple[int, str, str]:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.roadmap_board.run_gh", return_value=answer), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
            page = root / "ROADMAP.md"
            page.write_text(apply_table(ROADMAP, self.TABLE), encoding="utf-8", newline="")
            code = main(["roadmap-status", "merged", "281", "--roadmap", str(page), *extra])
            return code, out.getvalue(), page.read_text(encoding="utf-8")

    def test_only_an_item_with_nothing_left_is_done(self) -> None:
        code, said, text = self._run()
        self.assertEqual(code, 0)
        self.assertEqual({k: v["raw"] for k, v in analyse(text)["statuses"].items()}, {**self.TABLE, "12.2": "DONE 2026-12-28 (#281)"})
        self.assertIn("left for you: 12.3: PR #281 (remainder: a run)", said)

    def test_a_date_is_taken_as_given_and_an_unmerged_pull_request_changes_nothing(self) -> None:
        self.assertIn("DONE 2026-12-30 (#281)", self._run("--date", "2026-12-30", answer="")[2])
        code, said, text = self._run(answer='{"state": "OPEN", "mergedAt": null}')
        self.assertEqual((code, text), (1, apply_table(ROADMAP, self.TABLE)))
        self.assertIn("#281 is open, not merged", said)


class RatchetTests(unittest.TestCase):
    def test_new_unstatused_ids_fail_baselined_ones_are_tolerated_and_statused_ones_must_be_pruned(self) -> None:
        all_ids = set(analyse(ROADMAP)["unstatused"])
        self.assertEqual(lint(ROADMAP, all_ids), {"errors": [], "new": [], "stale": [], "statused": [], "tolerated": 6})
        self.assertEqual(lint(ROADMAP, all_ids - {"12.4"})["new"], ["12.4"])
        statused = apply_table(ROADMAP, {"12.4": "OPEN"})
        self.assertEqual(lint(statused, all_ids)["stale"], ["12.4"])
        self.assertEqual(lint(statused, all_ids)["statused"], ["12.4"])
        gone = lint(ROADMAP.replace("- 12.4 Open", "Prose, 12.4 Open"), all_ids)  # an id that left the page: prune, not fail
        self.assertEqual((gone["stale"], gone["statused"]), (["12.4"], []))

    def test_prune_only_shrinks_the_baseline(self) -> None:
        with resolved_temp_dir() as root:
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({"items": ["12.9", "12.4"]}), encoding="utf-8")
            statused = apply_table(ROADMAP, {"12.4": "OPEN"})
            self.assertEqual(prune_baseline(statused, baseline), ["12.4"])
            self.assertEqual(load_status_baseline(baseline), {"12.9"})  # 12.2 etc. lack a status but were never baselined

    def test_roadmap_lint_fails_a_new_unstatused_item_or_a_malformed_line_and_passes_a_baselined_one(self) -> None:
        with resolved_temp_dir() as root:
            roadmap, baseline, status_baseline = root / "ROADMAP.md", root / "b.json", root / "s.json"
            roadmap.write_text("1. **Old.** Proposed.\n", encoding="utf-8")
            (root / "ROADMAP-2.md").write_text(ROADMAP, encoding="utf-8")
            # 12.3 claims Done without evidence; the Done-evidence lint reads this form since item 104.2, so it is baselined
            done = [v["key"] for v in violations(roadmap_text(roadmap))]
            self.assertEqual([k.split("|")[0] for k in done], ["12.3"])
            baseline.write_text(json.dumps({"items": done}), encoding="utf-8")
            status_baseline.write_text(json.dumps({"items": analyse(ROADMAP)["unstatused"]}), encoding="utf-8")
            argv = ["roadmap-lint", "--roadmap", str(roadmap), "--baseline", str(baseline), "--status-baseline", str(status_baseline)]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(argv), 0)
            (root / "ROADMAP-2.md").write_text(ROADMAP + "\n**13. New.** Text.\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(argv), 1)
            self.assertIn("13: no Status line", out.getvalue())
            (root / "ROADMAP-2.md").write_text(ROADMAP.replace("Approved.\n", "Approved.\n  Status: open\n"), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(argv), 1)
            # a baselined id that gained a Status line fails until the baseline is pruned, as the suite does
            (root / "ROADMAP-2.md").write_text(ROADMAP.replace("Approved.\n", "Approved.\n  Status: OPEN\n"), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(argv), 1)
            self.assertIn("prune-baseline", out.getvalue())
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["roadmap-status", "prune-baseline", "--roadmap", str(root / "ROADMAP-2.md"),
                                       "--baseline", str(status_baseline)]), 0)
                self.assertEqual(main(argv), 0)


class RealRoadmapTests(unittest.TestCase):
    def test_the_active_page_has_no_status_errors_and_the_baseline_only_shrinks(self) -> None:
        # A new item without a Status line fails `roadmap-lint` (checks.sh), not this suite, so an open pull request that
        # adds sub-items does not turn CI red; a malformed or duplicate line does, and so does a baseline id that has a status.
        result = lint(read_raw(ROOT / "ROADMAP-3.md"), load_status_baseline(ROOT / "tests" / "roadmap_status_baseline.json"))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["stale"], [], "these ids now have a Status line: run `bridgeforge roadmap-status prune-baseline`")


if __name__ == "__main__":
    unittest.main()
