"""revalidate-plan (ROADMAP-3 item 95.11): on a new build, smoke every archived group and run a full live test only where
target-impact is not CLEAN. The planner reads Done/ and a TARGET_IMPACT.json and runs nothing; its plan is a `probe-group`
plan, so `probe-group install`/`smoke` and `live-queue` take it as it is."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bridgeforge import corpus_coverage as cov
from bridgeforge.cli import main
from bridgeforge.probe.revalidate_plan import NO_VERDICT, archive_group_key, plan_revalidation, render
from tests.support import resolved_temp_dir, room_on_disk
from tests.support import write_text as _write


def setUpModule() -> None:
    room_on_disk()


RESTORE = "bridgeforge restore-from-done"


def _archive(done: Path, name: str, mod_id: str, version: str = "1.0", *, runs: tuple[str, ...] = (), status: str = "LIVE_VALIDATED",
             dependencies: tuple[str, ...] = (), note_test: str | None = None) -> Path:
    """A `Done/<name>/` as `archive` writes it: the mod folder, workspace/REVIVAL_REPORT.md with one heading per live run (in
    the order they were recorded) and ARCHIVE_NOTE.md."""
    folder = done / name
    info = {"id": mod_id, "name": name, "version": version, "dependencies": [{"id": d} for d in dependencies]}
    _write(folder / name / "mod_info.json", json.dumps(info))
    headings = "".join(f"\n## Live probe run {run} (group run, RC9 rig)\n\nPASS\n" for run in runs)
    _write(folder / "workspace" / "REVIVAL_REPORT.md", f"# Report\n\nREADY_FOR_LIVE_TEST\n{headings}\n{status}\n")
    note = f"Live-validated 2026-12-01 (test {note_test}); the shipped files are the ones tested.\n" if note_test else ""
    _write(folder / "ARCHIVE_NOTE.md", f"# {name}: archive note\n\n{note}")
    return folder


def _record(name: str, mod_id: str, verdict: str = "CLEAN", version: str = "1.0", nxt: tuple[str, ...] = (),
            fixers_only: bool = False, root: str = "Done") -> dict:
    return {"mod": f"{root}/{name}", "id": mod_id, "version": version, "path": f"C:/elsewhere/{root}/{name}/{name}",
            "verdict": verdict, "linkage": [], "interfaces": [], "data": [], "sources": [], "next": list(nxt),
            "fixers_only": fixers_only}


def _impact(*records: dict) -> dict:
    return {"schema_version": 1, "mode": "TARGET_IMPACT", "old_core": "C:/old/starsector-core", "new_core": "C:/new/starsector-core",
            "records": list(records), "skipped": []}


def _group_of(plan: dict, workspace: str) -> dict:
    return next(g for g in plan["groups"] if workspace in [m["workspace"] for m in g["members"]])


class FixtureMixin:
    def corpus(self, root: Path) -> tuple[Path, Path, dict]:
        done, queue = root / "Done", root / "In operation"
        queue.mkdir(parents=True)
        _archive(done, "Alpha", "alpha", runs=("G1-0985a-20261127",), dependencies=("lw_lazylib",))
        _archive(done, "Beta", "beta", runs=("G1-0985a-20261127",))
        # Gamma ran with group 1 of 2026-09 first and again with group 2 later: it belongs to the later run.
        _archive(done, "Gamma", "gamma", runs=("GRP1-20261005b", "G2-0985a-20261127"))
        _archive(done, "Delta", "delta", runs=("G2-0985a-20261127",))
        _archive(done, "Epsilon", "epsilon")  # archived without a recorded live run
        impact = _impact(
            _record("Alpha", "alpha"),
            _record("Beta", "beta", "BREAKS", nxt=(f'{RESTORE} "C:/x/Done/Beta" --queue "C:/x/In operation" --for-retarget',
                                                   "hand port: com.fs.starfarer.ui.ooO0.<init>")),
            _record("Gamma", "gamma"), _record("Delta", "delta"), _record("Epsilon", "epsilon"),
            _record("Delta", "delta", "BREAKS", root="In operation"))  # a queue workspace of the same name is not the archive
        return done, queue, impact


class GroupingTests(FixtureMixin, unittest.TestCase):
    def test_a_group_with_a_member_that_is_not_clean_gets_a_full_live_run_with_the_reason_and_its_next_steps(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue)
        group = _group_of(plan, "Beta")
        self.assertEqual(sorted(m["workspace"] for m in group["members"]), ["Alpha", "Beta"])
        self.assertEqual(group["validated_by"], "G1-0985a-20261127")
        self.assertTrue(group["smoke"])
        self.assertTrue(group["live"])
        self.assertEqual(group["reasons"], [{"workspace": "Beta", "verdict": "BREAKS"}])
        steps = {p["workspace"]: p["steps"] for p in group["prerequisites"]}
        self.assertIn("hand port: com.fs.starfarer.ui.ooO0.<init>", steps["Beta"])  # target-impact's own next, verbatim
        self.assertTrue(group["blocked"])  # a hand port must land before the live run means anything

    def test_a_group_whose_members_are_all_clean_is_smoked_only(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue)
        group = _group_of(plan, "Delta")
        self.assertTrue(group["smoke"])
        self.assertFalse(group["live"])
        self.assertEqual(group["reasons"], [])

    def test_members_are_grouped_by_their_last_recorded_live_run(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue)
            self.assertEqual(archive_group_key(done / "Gamma")["test_id"], "G2-0985a-20261127")
        self.assertEqual(sorted(m["workspace"] for m in _group_of(plan, "Gamma")["members"]), ["Delta", "Gamma"])

    def test_an_id_without_a_date_still_names_the_group(self) -> None:
        # previous_build's reader drops `GRP1-20261005b` (no ISO day, the id does not end in one); 25 archives use such ids.
        with resolved_temp_dir() as root:
            folder = _archive(root / "Done", "Old", "old", runs=("GRP1-20261005b",))
            self.assertEqual(archive_group_key(folder)["test_id"], "GRP1-20261005b")

    def test_an_archive_with_no_recorded_run_is_a_group_of_its_own(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Eta", "eta")  # a second archive with no recorded run: not grouped with the first
            impact["records"].append(_record("Eta", "eta"))
            plan = plan_revalidation(impact, done, queue)
        group = _group_of(plan, "Epsilon")
        self.assertEqual([m["workspace"] for m in group["members"]], ["Epsilon"])
        self.assertIsNone(group["validated_by"])

    def test_a_note_that_names_another_run_than_the_report_is_listed(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Zeta", "zeta", runs=("G3-0985a-20261127",), note_test="G9-0985a-20261201")
            impact["records"].append(_record("Zeta", "zeta"))
            plan = plan_revalidation(impact, done, queue)
        self.assertEqual(plan["note_disagrees"], [{"archive": "Zeta", "report": "G3-0985a-20261127", "note": "G9-0985a-20261201"}])
        self.assertEqual(_group_of(plan, "Zeta")["validated_by"], "G3-0985a-20261127")

    def test_groups_needing_a_live_run_come_first_and_are_numbered_from_one(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue)
        self.assertEqual([g["group"] for g in plan["groups"]], list(range(1, len(plan["groups"]) + 1)))
        self.assertEqual([g["live"] for g in plan["groups"]], [True, False, False])


class VerdictTests(FixtureMixin, unittest.TestCase):
    def test_a_missing_verdict_is_not_clean_and_is_counted_as_not_read(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            impact["records"] = [r for r in impact["records"] if r["mod"] != "Done/Delta"]
            plan = plan_revalidation(impact, done, queue)
        group = _group_of(plan, "Delta")
        self.assertTrue(group["live"])
        self.assertEqual([r["verdict"] for r in group["reasons"]], [NO_VERDICT.text])
        self.assertEqual(plan["coverage"]["could_not_read"], {NO_VERDICT.text: 1})
        self.assertEqual(plan["coverage"]["read"], 4)

    def test_a_verdict_for_another_version_of_the_archive_is_not_its_verdict(self) -> None:
        # The RC9 -> RC10 report of 2026-12-17 predates three archives refreshed on 2026-12-17 and -18.
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            for record in impact["records"]:
                if record["mod"] == "Done/Delta":
                    record["version"] = "0.9"
            plan = plan_revalidation(impact, done, queue)
        group = _group_of(plan, "Delta")
        self.assertTrue(group["live"])
        self.assertEqual(group["reasons"], [{"workspace": "Delta", "verdict": NO_VERDICT.text}])
        steps = {p["workspace"]: p["steps"] for p in group["prerequisites"]}
        self.assertTrue(any("target-impact" in step for step in steps["Delta"]))
        self.assertTrue(group["blocked"])


    def test_a_version_object_in_the_report_matches_the_same_version_as_text(self) -> None:
        # target-impact copies mod_info's {"major","minor","patch"} object as it is (Anex Weapons, RC9 -> RC10 report).
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            for record in impact["records"]:
                if record["mod"] == "Done/Delta":
                    record["version"] = {"major": "1", "minor": "0"}
            plan = plan_revalidation(impact, done, queue)
        self.assertFalse(_group_of(plan, "Delta")["live"])
        self.assertEqual(plan["coverage"]["could_not_read"], {})


class SkipTests(FixtureMixin, unittest.TestCase):
    def test_closed_underscore_flat_and_empty_folders_are_skipped_and_named(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Night", "night", runs=("G1-0985a-20261127",), status="SUPERSEDED")
            _write(done / "_replaced-2026-12-18" / "Old" / "mod_info.json", "{}")
            _write(done / "Flat-1.5" / "mod_info.json", json.dumps({"id": "flat", "version": "1.5"}))
            (done / "Tools").mkdir()
            _write(done / "Alpha-1.0.zip", "zip")  # a file at Done/'s top is not an archive
            impact["records"].append(_record("Flat-1.5", "flat", "BREAKS", version="1.5"))
            plan = plan_revalidation(impact, done, queue)
        skipped = {s["archive"]: s for s in plan["skipped"]}
        self.assertEqual(set(skipped), {"Night", "_replaced-2026-12-18", "Flat-1.5", "Tools"})
        self.assertEqual(skipped["Night"]["status"], "SUPERSEDED")
        self.assertEqual(skipped["Flat-1.5"]["reason"], cov.FLAT_UNSUPPORTED.text)
        self.assertEqual(skipped["Flat-1.5"]["verdict"], "BREAKS")  # a parked BREAKS stays visible
        self.assertEqual(skipped["Tools"]["kind"], cov.UNREAD)
        self.assertNotIn("Night", [m["workspace"] for g in plan["groups"] for m in g["members"]])
        coverage = plan["coverage"]
        self.assertEqual((coverage["read"], coverage["total"]), (5, 9))
        self.assertEqual(coverage["by_rule"], {cov.CLOSED.text: 1, cov.FLAT_UNSUPPORTED.text: 1, cov.UNDERSCORE.text: 1})
        self.assertEqual(coverage["could_not_read"], {cov.NO_MOD_ROOT.text: 1})


class StepTests(FixtureMixin, unittest.TestCase):
    def test_a_member_the_queue_lacks_is_restored_first_and_one_it_holds_is_not(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _write(queue / "Delta" / "working" / "mod_info.json", '{"id": "delta", "version": "1.0"}')
            plan = plan_revalidation(impact, done, queue)
        steps = {p["workspace"]: p["steps"] for g in plan["groups"] for p in g["prerequisites"]}
        self.assertEqual(len(steps["Delta"]), 1)
        # Held at the archive's version with no done-audit to compare the files: a check, never a guess (owner 2026-12-19).
        self.assertTrue(steps["Delta"][0].startswith(f"check: whether {queue / 'Delta'} differs"))
        self.assertFalse(_group_of(plan, "Delta")["blocked"])  # a check is setup, not a blocker
        self.assertEqual(steps["Gamma"], [f'{RESTORE} "{done / "Gamma"}" --queue "{queue}" --for-retarget'])
        # Beta's report step restored it into the other machine's queue: replaced by this queue's, not added twice.
        self.assertEqual([step for step in steps["Beta"] if RESTORE in step],
                         [f'{RESTORE} "{done / "Beta"}" --queue "{queue}" --for-retarget'])
        self.assertFalse(_group_of(plan, "Gamma")["blocked"])  # restoring or naming a workspace does not block a group

    def test_a_dependency_neither_the_rig_nor_the_group_provides_is_a_blocking_prerequisite(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            rig = root / "rig"
            _write(rig / "mods" / "Other" / "mod_info.json", json.dumps({"id": "other"}))
            lacking = plan_revalidation(impact, done, queue, rig=rig)
            _write(rig / "mods" / "LazyLib" / "mod_info.json", json.dumps({"id": "lw_lazylib"}))
            having = plan_revalidation(impact, done, queue, rig=rig)
            without_rig = plan_revalidation(impact, done, queue)
        steps = {p["workspace"]: p["steps"] for p in _group_of(lacking, "Delta")["prerequisites"]}
        self.assertTrue(any("lw_lazylib" in step for step in {p["workspace"]: p["steps"] for p in _group_of(lacking, "Alpha")["prerequisites"]}["Alpha"]))
        self.assertFalse(any("dependency" in step for step in steps["Delta"]))
        self.assertFalse(_group_of(lacking, "Delta")["blocked"])
        self.assertTrue(_group_of(lacking, "Alpha")["blocked"])
        alpha_steps = [p["steps"] for p in _group_of(having, "Alpha")["prerequisites"] if p["workspace"] == "Alpha"][0]
        self.assertFalse(any("lw_lazylib" in step for step in alpha_steps))
        self.assertFalse(any("lw_lazylib" in step for g in without_rig["groups"] for p in g["prerequisites"] for step in p["steps"]))

    def test_each_group_names_the_probe_group_commands_and_never_archives(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue, plan_path=root / "plan.json", rig=root / "rig")
        beta, delta = _group_of(plan, "Beta"), _group_of(plan, "Delta")
        self.assertTrue(any(f"probe-group install {delta['group']} --plan " in c and "--stage-providers" in c for c in delta["commands"]))
        # smoke names the queue too: without --rig its rig is <queue>/_rig, the one install used
        self.assertTrue(any(c.startswith(f'bridgeforge probe-group smoke --queue "{queue}"') for c in delta["commands"]))
        self.assertFalse(any("live-queue" in c for c in delta["commands"]))
        self.assertTrue(any("probe-group live-queue" in c and f"--group {beta['group']}" in c for c in beta["commands"]))
        self.assertFalse(any("--archive" in c for g in plan["groups"] for c in g["commands"]))

    def test_the_plan_is_a_probe_group_plan_that_live_queue_takes(self) -> None:
        from bridgeforge.live_queue import live_queue

        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            plan = plan_revalidation(impact, done, queue)
            path = root / "plan.json"
            path.write_text(json.dumps(plan), encoding="utf-8")
            rig = root / "rig"
            rig.mkdir()
            installed: list[tuple[int, list[str], list[str]]] = []

            def install(loaded, number):
                group = next(g for g in loaded["groups"] if g["group"] == number)  # install_group's own lookup
                installed.append((number, [m["workspace"] for m in group["members"]], [m["mod_id"] for m in group["members"]]))

            def play(_rig, _test_id):
                return SimpleNamespace(verdict="LIVE_STUCK", stage="main-menu", detail="stand-in", log=None)

            beta = _group_of(plan, "Beta")["group"]
            with mock.patch("bridgeforge.live_queue.refusal", return_value=None):
                live_queue(path, queue, rig, root / "lq.json", groups=[beta], install=install, play=play, judge=None,
                           record=None, quiet=True, test_prefix="RV")
        self.assertEqual(installed, [(beta, ["Alpha", "Beta"], ["alpha", "beta"])])
        member = next(m for m in _group_of(plan, "Alpha")["members"] if m["workspace"] == "Alpha")
        self.assertEqual(member["dependencies"], ["lw_lazylib"])
        self.assertEqual(member.get("stage_providers", []), [])


class CliTests(FixtureMixin, unittest.TestCase):
    def _run(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_the_command_writes_the_plan_and_prints_its_coverage(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            impact_path = root / "TARGET_IMPACT.json"
            impact_path.write_text(json.dumps(impact), encoding="utf-8")
            target = root / "out" / "REVALIDATE_PLAN.json"
            code, out, err = self._run("revalidate-plan", "--impact", str(impact_path), "--done", str(done), "--queue", str(queue),
                                       "--write", str(target))
            written = json.loads(target.read_text(encoding="utf-8"))
            markdown = target.with_suffix(".md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("coverage: read 5 of 5; nothing skipped", err)
        self.assertEqual(written["mode"], "REVALIDATE_PLAN")
        self.assertEqual(len(written["groups"]), 3)
        self.assertIn("full live", out)
        self.assertIn("Beta", markdown)

    def test_the_command_exits_3_when_most_verdicts_are_missing(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            impact["records"] = impact["records"][:1]
            impact_path = root / "TARGET_IMPACT.json"
            impact_path.write_text(json.dumps(impact), encoding="utf-8")
            code, _, err = self._run("revalidate-plan", "--impact", str(impact_path), "--done", str(done), "--queue", str(queue))
        self.assertEqual(code, cov.EXIT_LOW_COVERAGE)
        self.assertIn("coverage too low", err)

    def test_an_unreadable_impact_file_is_an_error(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, _ = self.corpus(root)
            (root / "bad.json").write_text("{", encoding="utf-8")
            code, _, err = self._run("revalidate-plan", "--impact", str(root / "bad.json"), "--done", str(done))
        self.assertEqual(code, 2)
        self.assertIn("bridgeforge:", err)

    def test_a_smoke_only_group_missing_a_dependency_is_shown_blocked(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _archive(done, "Theta", "theta", runs=("G7-0985a-20261127",), dependencies=("nowhere",))
            impact["records"].append(_record("Theta", "theta"))
            (root / "rig" / "mods").mkdir(parents=True)
            plan = plan_revalidation(impact, done, queue, rig=root / "rig")
            text = render(plan)
        group = _group_of(plan, "Theta")
        self.assertFalse(group["live"])
        self.assertTrue(group["blocked"])
        self.assertIn(f"### Group {group['group']}: smoke only (blocked)", text)
        self.assertEqual(plan["summary"]["smoke_only_blocked"], 1)  # Theta's; the other smoke-only groups lack nothing
        self.assertIn("1 of them blocked (a dependency the rig lacks)", text)

    def test_a_markdown_write_target_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            (root / "i.json").write_text(json.dumps(impact), encoding="utf-8")
            code, _, err = self._run("revalidate-plan", "--impact", str(root / "i.json"), "--done", str(done), "--write", str(root / "p.md"))
            self.assertFalse((root / "p.md").exists())
        self.assertEqual(code, 2)
        self.assertIn("--write", err)

    def test_a_malformed_record_is_no_verdict_not_a_crash(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            impact["records"] = [r for r in impact["records"] if r["mod"] != "Done/Delta"] + ["junk", {"mod": "Done/Delta", "id": "delta", "version": "1.0"}]
            plan = plan_revalidation(impact, done, queue)
        self.assertEqual(_group_of(plan, "Delta")["reasons"], [{"workspace": "Delta", "verdict": NO_VERDICT.text}])

    def test_render_names_skips_and_blocked_groups(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _write(done / "Flat-1.5" / "mod_info.json", json.dumps({"id": "flat", "version": "1.5"}))
            text = render(plan_revalidation(impact, done, queue))
        self.assertIn("Flat-1.5", text)
        self.assertIn("blocked", text)
        self.assertIn("coverage: read 5 of 6", text)


if __name__ == "__main__":
    unittest.main()
