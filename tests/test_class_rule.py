"""`probe-group class-rule` (ROADMAP-3 95.1): the owner's class-sweep rule, each condition shown or the line is left for a person."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import unittest
from pathlib import Path

from bridgeforge import cli, run_manifest
from bridgeforge.probe.class_rule import class_rule
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

START, OTHER = "data.campaign.MyStart", "data.campaign.Fine"
NEX = "java.lang.NoClassDefFoundError: exerelin/campaign/customstart/CustomStart"


class Bench:
    """A rig's logs folder and one workspace, `MyMod`, whose custom start extends a Nexerelin class."""

    def __init__(self, root: Path) -> None:
        self.queue, self.rig = root / "queue", root / "queue" / "_rig"
        self.working = self.queue / "MyMod" / "working"
        self.accepted = self.working / "reports" / "probe_accepted.json"
        _write(self.working / "mod_info.json", json.dumps({"id": "mymod", "name": "MyMod", "version": "1"}))
        _write(self.working / "data/config/exerelin/customStarts.json", json.dumps({"starts": [{"class": START}]}))
        self.runs = 0

    def run(self, run_id: str, enabled: list[str], fails: dict[str, str], *, files: str = "aaa", core: str = "RC10", swept: bool = True,
            classes: tuple[str, ...] = (START, OTHER)) -> str:
        self.runs += 1
        config = json.dumps({"group_members": {"mymod": {"classes": list(classes)}}}).encode()
        body = {"schema_version": run_manifest.MANIFEST_VERSION, "fileset_algorithm": run_manifest.FILESET_ALGORITHM, "run_id": run_id,
                "rig_core": core, "enabled": [{"id": mod} for mod in enabled], "targets": {"mymod": {"candidate_sha256": files}},
                "runtime": {"probe_config_sha256": hashlib.sha256(config).hexdigest()}}
        manifest = {**body, "manifest_id": hashlib.sha256(run_manifest._canonical(body)).hexdigest(), "created_at": "", "created_epoch": self.runs}
        _write(run_manifest.manifest_path(self.rig, run_id), json.dumps(manifest))
        run_manifest.run_config_path(self.rig, run_id).write_bytes(config)
        lines = [f"1 [main] INFO  x  - BF-PROBE|0.3.12|class-sweep|FAIL|{name}|{detail}" for name, detail in fails.items()]
        if swept:
            lines.append(f"1 [main] INFO  x  - BF-PROBE|0.3.12|class-sweep|{'FAIL' if fails else 'OK'}|all-classes|loaded=1 failed={len(fails)}")
        _write(self.rig / "logs" / f"{run_id}.stdout.log", "\n".join(lines) + "\n")
        return run_id

    def judge(self, run_id: str = "NOW", **options) -> dict:
        return class_rule(self.rig, self.queue, run_id, **options)


class ClassRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        context = resolved_temp_dir()
        self.bench = Bench(context.__enter__())
        self.addCleanup(context.__exit__, None, None, None)

    def _why(self, result: dict) -> str:
        self.assertEqual(result["mods"][0]["settled"], [])
        return result["mods"][0]["left"][0]["why"]

    def _usual(self, **earlier) -> None:
        self.bench.run("BEFORE", ["mymod", "nexerelin"], {}, **earlier)
        self.bench.run("NOW", ["mymod"], {START: NEX})

    def test_a_line_that_meets_all_three_conditions_is_accepted_with_its_total(self) -> None:
        self._usual()
        shown = self.bench.judge()
        self.assertFalse(self.bench.accepted.exists())  # nothing is written without --apply
        self.assertEqual([item["subject"] for item in shown["mods"][0]["settled"]], [START, "all-classes"])
        for part in ("nexerelin", "NOW", "BEFORE", "data/config/exerelin/customStarts.json", "2026-11-27"):
            self.assertIn(part, shown["mods"][0]["settled"][0]["reason"])
        self.bench.judge(apply=True)
        self.assertEqual([item["subject"] for item in json.loads(self.bench.accepted.read_text(encoding="utf-8"))["accepted"]], [START, "all-classes"])

    def test_what_was_accepted_before_is_kept_and_not_repeated(self) -> None:
        old = {"accepted": [{"check": "bounty", "subject": "x", "reason": "r"}], "note": "kept"}
        _write(self.bench.accepted, json.dumps(old))
        self._usual()
        self.bench.judge(apply=True)
        self.bench.judge(apply=True)
        data = json.loads(self.bench.accepted.read_text(encoding="utf-8"))
        self.assertEqual(([item["subject"] for item in data["accepted"]], data["note"]), (["x", START, "all-classes"], "kept"))

    def test_the_other_mod_enabled_in_this_run_is_a_real_failure(self) -> None:
        self.bench.run("BEFORE", ["mymod", "nexerelin"], {})
        self.bench.run("NOW", ["mymod", "nexerelin"], {START: NEX})
        self.assertIn("was enabled in this run", self._why(self.bench.judge()))

    def test_a_class_the_game_itself_would_load_is_not_optional(self) -> None:
        _write(self.bench.working / "data/hullmods/hull_mods.csv", f"name,id,script\nX,x,{START}\n")
        self._usual()
        self.assertIn("data/hullmods/hull_mods.csv", self._why(self.bench.judge()))

    def test_no_sign_of_an_integration_is_left_unless_mod_info_names_the_mod(self) -> None:
        (self.bench.working / "data/config/exerelin/customStarts.json").unlink()
        self._usual()
        self.assertIn("nothing in the mod's data", self._why(self.bench.judge()))
        _write(self.bench.working / "mod_info.json", json.dumps({"id": "mymod", "version": "1", "dependencies": [{"id": "nexerelin"}]}))
        self.assertIn("mod_info.json", self.bench.judge()["mods"][0]["settled"][0]["reason"])

    def test_a_longer_name_is_another_class(self) -> None:
        _write(self.bench.working / "data/config/exerelin/customStarts.json", json.dumps({"class": START + "Two", "other": START + ".Inner"}))
        self._usual()
        self.assertIn("nothing in the mod's data", self._why(self.bench.judge()))

    def test_an_earlier_run_proves_it_only_for_the_same_files_core_and_a_finished_sweep(self) -> None:
        for name, earlier in {"other files": {"files": "bbb"}, "other core": {"core": "RC9"}, "sweep not finished": {"swept": False},
                              "class not swept": {"classes": (OTHER,)}}.items():
            with self.subTest(name):
                self._usual(**earlier)
                self.assertIn("no run of these mod files", self._why(self.bench.judge()))

    def test_an_earlier_run_that_failed_on_it_too_proves_nothing(self) -> None:
        self.bench.run("BEFORE", ["mymod", "nexerelin"], {START: NEX})
        self.bench.run("NOW", ["mymod"], {START: NEX})
        self.assertIn("no run of these mod files", self._why(self.bench.judge()))

    def test_one_line_left_keeps_the_total_open_and_the_exit_code_1(self) -> None:
        self.bench.run("BEFORE", ["mymod", "nexerelin"], {})
        self.bench.run("NOW", ["mymod"], {START: NEX, OTHER: "java.lang.NoSuchMethodError: x"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["probe-group", "class-rule", "NOW", "--rig", str(self.bench.rig), "--queue", str(self.bench.queue)])
        self.assertEqual([item["subject"] for item in self.bench.judge()["mods"][0]["settled"]], [START])
        self.assertEqual(code, 1)
        self.assertIn(f"LEFT {OTHER}", out.getvalue())

    def test_a_class_no_member_owns_is_listed(self) -> None:
        self.bench.run("NOW", ["mymod"], {"data.Stray": NEX})
        self.assertEqual(self.bench.judge()["unowned"], ["data.Stray"])


if __name__ == "__main__":
    unittest.main()
