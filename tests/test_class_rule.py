"""`probe-group class-rule` (ROADMAP-3 95.1): the owner's class-sweep rule, each condition shown or the line is left for a person."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import unittest
import zipfile
from pathlib import Path

from bridgeforge import cli, run_manifest
from bridgeforge.group_accept import assess_group
from bridgeforge.live.live_trust import shipped_hash
from bridgeforge.probe.class_rule import class_rule
from bridgeforge.probe.probe_record import accepted_probe_findings, group_report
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

    def run(self, run_id: str, enabled: list[str], fails: dict[str, str], *, files: str | None = None, staged: str = "s", core: str = "RC10",
            build: str = "0.98.5a-RC10", swept: bool = True, classes: tuple[str, ...] = (START, OTHER)) -> str:
        self.runs += 1
        config = json.dumps({"group_members": {"mymod": {"classes": list(classes)}}}).encode()
        body = {"schema_version": run_manifest.MANIFEST_VERSION, "fileset_algorithm": run_manifest.FILESET_ALGORITHM, "run_id": run_id,
                "rig_core": core, "enabled": [{"id": mod, "staged_sha256": staged} for mod in enabled],
                "targets": {"mymod": {"candidate_sha256": files or shipped_hash(self.working)}},
                "runtime": {"probe_config_sha256": hashlib.sha256(config).hexdigest()}}
        manifest = {**body, "manifest_id": hashlib.sha256(run_manifest._canonical(body)).hexdigest(), "created_at": "", "created_epoch": self.runs}
        _write(run_manifest.manifest_path(self.rig, run_id), json.dumps(manifest))
        run_manifest.run_config_path(self.rig, run_id).write_bytes(config)
        lines = [f"1 [main] INFO  com.fs.starfarer.StarfarerLauncher  - Starting Starsector {build} launcher"]
        lines += [f"1 [main] INFO  x  - BF-PROBE|0.3.12|class-sweep|FAIL|{name}|{detail}" for name, detail in fails.items()]
        if swept:
            lines.append(f"1 [main] INFO  x  - BF-PROBE|0.3.12|class-sweep|{'FAIL' if fails else 'OK'}|all-classes|loaded=1 failed={len(fails)}")
        _write(self.rig / "logs" / f"{run_id}.stdout.log", "\n".join(lines) + "\n")
        return run_id

    def jar(self, **classes: bytes) -> None:
        """jars/My.jar with one class file per name (`__` for `/`); only the names inside matter to the rule."""
        (self.working / "jars").mkdir(exist_ok=True)
        with zipfile.ZipFile(self.working / "jars" / "My.jar", "w") as archive:
            for name, data in classes.items():
                archive.writestr(name.replace("__", "/") + ".class", data)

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

    def test_a_line_that_meets_all_three_conditions_is_accepted(self) -> None:
        self._usual()
        shown = self.bench.judge()
        self.assertFalse(self.bench.accepted.exists())  # nothing is written without --apply
        self.assertEqual([item["subject"] for item in shown["mods"][0]["settled"]], [START])
        for part in ("nexerelin", "NOW", "BEFORE", "data/config/exerelin/customStarts.json", "2026-11-27"):
            self.assertIn(part, shown["mods"][0]["settled"][0]["reason"])
        self.bench.judge(apply=True)
        self.assertEqual([item["subject"] for item in json.loads(self.bench.accepted.read_text(encoding="utf-8"))["accepted"]], [START])

    def test_what_was_accepted_before_is_kept_and_not_repeated(self) -> None:
        old = {"accepted": [{"check": "bounty", "subject": "x", "reason": "r"}], "note": "kept"}
        _write(self.bench.accepted, json.dumps(old))
        self._usual()
        self.bench.judge(apply=True)
        self.bench.judge(apply=True)
        data = json.loads(self.bench.accepted.read_text(encoding="utf-8"))
        self.assertEqual(([item["subject"] for item in data["accepted"]], data["note"]), (["x", START], "kept"))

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
        self.assertIn("nothing in the mod's files", self._why(self.bench.judge()))
        _write(self.bench.working / "mod_info.json", json.dumps({"id": "mymod", "version": "1", "dependencies": [{"id": "nexerelin"}]}))
        self._usual()
        self.assertIn("mod_info.json", self.bench.judge()["mods"][0]["settled"][0]["reason"])

    def test_a_longer_name_is_another_class(self) -> None:
        _write(self.bench.working / "data/config/exerelin/customStarts.json", json.dumps({"class": START + "Two", "other": START + ".Inner"}))
        self._usual()
        self.assertIn("nothing in the mod's files", self._why(self.bench.judge()))

    def test_an_earlier_run_proves_it_only_for_the_same_files_core_and_a_finished_sweep(self) -> None:
        for name, earlier in {"other files": {"files": "bbb"}, "other staged files": {"staged": "t"}, "other core": {"core": "RC9"},
                              "another build in the same folder": {"build": "0.98.5a-RC9"}, "sweep not finished": {"swept": False},
                              "class not swept": {"classes": (OTHER,)}}.items():
            with self.subTest(name):
                self._usual(**earlier)
                self.assertIn("no run of these mod files", self._why(self.bench.judge()))

    def test_an_earlier_run_that_failed_on_it_too_proves_nothing(self) -> None:
        self.bench.run("BEFORE", ["mymod", "nexerelin"], {START: NEX})
        self.bench.run("NOW", ["mymod"], {START: NEX})
        self.assertIn("it failed in BEFORE too", self._why(self.bench.judge()))

    def test_the_newest_run_with_the_mod_enabled_decides(self) -> None:
        self.bench.run("OLD", ["mymod", "nexerelin"], {})
        self.bench.run("NEWER", ["mymod", "nexerelin"], {START: NEX})
        self.bench.run("NOW", ["mymod"], {START: NEX})
        self.assertIn("it failed in NEWER too", self._why(self.bench.judge()))

    def test_a_run_without_the_mod_enabled_proves_nothing(self) -> None:
        self.bench.run("BEFORE", ["mymod", "lunalib"], {})
        self.bench.run("NOW", ["mymod"], {START: NEX})
        self.assertIn("no run of these mod files", self._why(self.bench.judge()))

    def test_another_dependency_shows_no_integration(self) -> None:
        (self.bench.working / "data/config/exerelin/customStarts.json").unlink()
        _write(self.bench.working / "mod_info.json", json.dumps({"id": "mymod", "version": "1", "dependencies": [{"id": "MagicLib"}]}))
        self._usual()
        self.assertIn("nothing in the mod's", self._why(self.bench.judge()))

    def test_a_mod_without_a_folder_of_its_own_is_refused_for_any_data_file(self) -> None:
        _write(self.bench.working / "mod_info.json", json.dumps({"id": "mymod", "version": "1", "dependencies": [{"id": "lunalib"}]}))
        self.bench.run("BEFORE", ["mymod", "lunalib"], {})
        self.bench.run("NOW", ["mymod"], {START: "java.lang.NoClassDefFoundError: lunalib/Button"})
        self.assertIn("customStarts.json names it", self._why(self.bench.judge()))

    def test_a_commented_out_line_shows_no_integration(self) -> None:
        # Epta's sevencorp.json names its fleet namer only behind a '#'.
        _write(self.bench.working / "data/config/exerelin/customStarts.json", f'{{\n  #"class":"{START}",\n}}\n')
        self._usual()
        self.assertIn("nothing in the mod's", self._why(self.bench.judge()))

    def test_another_way_to_the_class_is_left_for_a_person(self) -> None:
        ways = {"data/hullmods/Hull.java": f"import {START};", "mod_info.json": json.dumps({"id": "mymod", "version": "1", "modPlugin": START}),
                "data/config/settings.json": '{"ruleCommandPackages":["data.campaign"]}'}
        for place, text in ways.items():
            with self.subTest(place):
                old = (self.bench.working / place).read_text(encoding="utf-8") if (self.bench.working / place).is_file() else None
                _write(self.bench.working / place, text)
                self._usual()
                self.assertIn(place, self._why(self.bench.judge()))
                (self.bench.working / place).unlink()
                if old is not None:
                    _write(self.bench.working / place, old)

    def test_a_class_of_the_mod_that_uses_it_is_named_unless_it_fails_alike(self) -> None:
        # Sunrider's Nexerelin quest skip calls a helper inside a Console Commands class.
        inside = b"\x00\x17data/campaign/MyStart\x01"
        self.bench.jar(data__campaign__MyStart=inside, data__campaign__MyStart__=inside, data__campaign__Fine=inside)
        self._usual()
        self.assertIn("My.jar!data/campaign/", self._why(self.bench.judge()))
        self.bench.jar(**{"data__campaign__MyStart": inside, "data__campaign__MyStart$1": inside, "data__campaign__Near": b"\x00data/campaign/MyStartTwo\x01"})
        self._usual()
        self.assertEqual(len(self.bench.judge()["mods"][0]["settled"]), 1)
        self.bench.jar(data__campaign__Fine=inside)
        self.bench.run("BEFORE", ["mymod", "nexerelin"], {})
        self.bench.run("NOW", ["mymod"], {START: NEX, OTHER: NEX})
        self.assertIn(START, [item["subject"] for item in self.bench.judge()["mods"][0]["settled"]])

    def test_a_working_copy_changed_since_the_run_is_left(self) -> None:
        self._usual()
        _write(self.bench.working / "data/new.csv", "id\n")
        self.assertIn("changed since this run", self._why(self.bench.judge()))

    def test_module_info_needs_no_ruling(self) -> None:
        self.bench.run("NOW", ["mymod"], {"module-info": "java.lang.NoClassDefFoundError: module-info is not a class because access_flag ACC_MODULE is set"})
        self.assertEqual((self.bench.judge()["failed"], self.bench.judge()["unowned"]), (0, []))

    def test_a_file_that_is_not_an_acceptance_list_is_refused_and_kept(self) -> None:
        self._usual()
        for text in ("[]", '{"accepted": null}', "not json"):
            with self.subTest(text):
                _write(self.bench.accepted, text)
                with contextlib.redirect_stderr(io.StringIO()):
                    code = cli.main(["probe-group", "class-rule", "NOW", "--apply", "--rig", str(self.bench.rig), "--queue", str(self.bench.queue)])
                self.assertEqual((code, self.bench.accepted.read_text(encoding="utf-8")), (2, text))

    def test_the_acceptance_covers_the_line_only_while_the_mod_is_missing(self) -> None:
        self._usual()
        self.bench.judge(apply=True)
        error = "java.lang.NoSuchMethodError: exerelin.x"
        for name, enabled, detail, covered in (("same case", ["mymod"], NEX, True), ("mod enabled", ["mymod", "nexerelin"], NEX, False),
                                               ("another error", ["mymod"], error, False),
                                               ("another missing class", ["mymod"], "java.lang.NoClassDefFoundError: exerelin/Other", False), ("enabled mods unknown", None, NEX, False)):
            with self.subTest(name):
                run_id = self.bench.run(f"LATER{self.bench.runs}", enabled or ["mymod"], {START: detail})
                log = self.bench.rig / "logs" / f"{run_id}.stdout.log"
                config = {"group_members": {"mymod": {"classes": [START, OTHER]}}}
                carry = assess_group(log, [self.bench.working.parent], enabled=set(enabled) if enabled else None)
                self.assertEqual(carry["uncovered_keys"], [] if covered else sorted([f"class-sweep|{START}", "class-sweep|all-classes"]))
                if name in ("mod enabled", "another error"):  # the report itself sets aside a missing class of a mod that is off
                    report = group_report(log, config, accepted=accepted_probe_findings(self.bench.queue), enabled=enabled)
                    self.assertEqual(len(report["members"]["mymod"]["failures"]), 1)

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
