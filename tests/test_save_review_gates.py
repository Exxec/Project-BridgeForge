"""ROADMAP-3 106.3, area 4, second half: the gates that read the save checks (release, revision), the removal plan, snapshots and the
offline fingerprint. Every save, mod and core here is made up."""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.release import _save_corpus_gate
from bridgeforge.revision_renames import PACK_FIELDS, migration_requirement, write_evidence
from bridgeforge.save import save_snapshot
from bridgeforge.save.save_fingerprint_offline import compare_fingerprints, hundredths, offline_fingerprint
from bridgeforge.save.save_format_survey import survey_save
from bridgeforge.save.save_removal_plan import plan_removal
from bridgeforge.save.save_snapshot import SaveSnapshotError, snapshot_list, snapshot_restore, snapshot_tag
from tests.save_fixtures import write_descriptor, write_mod_class_jar, write_mod_data, write_mod_info, write_text
from tests.support import link_dir, resolved_temp_dir


def _save(folder: Path, body: str, mods: tuple[str, ...] = ()) -> Path:
    write_text(folder / "campaign.xml", f'<?xml version="1.0" ?>\n<CampaignEngine z="1">\n{body}\n</CampaignEngine>\n')
    write_descriptor(folder, [{"id": mod_id, "name": mod_id, "version": "1.0"} for mod_id in mods])
    return folder


class ReleaseCorpusGateTests(unittest.TestCase):
    """S5: the content half was looked up under a name that does not exist, so the gate passed on the class half alone, UNKNOWN included."""

    SHIP = '<knownShips z="2"><st>mm_ship</st></knownShips>'
    CLASS = '<x cl="mm.Plugin" z="3"></x>'

    def _gate(self, root: Path, *bodies: str, mods: bool = True) -> dict:
        mod = root / "mod"
        write_mod_info(mod, mod_id="mm")
        write_mod_class_jar(mod, ["mm.Plugin"])
        write_mod_data(mod, hulls=("mm_ship",))
        for number, body in enumerate(bodies):
            _save(root / "corpus" / f"save_{number}", body, ("mm",))
        write_mod_data(root / "core", hulls=("wolf",))
        write_mod_class_jar(root / "core", ["com.fs.starfarer.api.Script"], jar_name="starfarer.api.jar")
        (root / "mods").mkdir()
        return _save_corpus_gate(mod, "mm", root / "corpus", root / "core", root / "mods" if mods else None)

    def test_each_verdict(self) -> None:
        cases = {
            "both halves load": (self.SHIP + "\n" + self.CLASS, "PASS"),
            "only ids": (self.SHIP, "PASS"),
            "only classes": (self.CLASS, "PASS"),
            "a removed ship": (self.CLASS + '\n<knownShips z="4"><st>mm_gone</st></knownShips>', "FAIL"),
            "a removed class": (self.SHIP + '\n<x cl="mm.Gone" z="4"></x>', "FAIL"),
            "nothing of the mod": ("<x>1</x>", "REVIEW"),
            "a class nobody has": (self.CLASS + '\n<x cl="mm.gone.Intel" z="4"></x>', "REVIEW"),
        }
        for label, (body, wanted) in cases.items():
            with self.subTest(label), resolved_temp_dir() as root:
                gate = self._gate(root, body)
                self.assertEqual(gate["status"], wanted, gate)
                self.assertNotIn(gate["saves"][0]["save_content_compat"], ("UNAVAILABLE", None))

    def test_the_worst_save_decides_and_a_bare_zip_counts(self) -> None:
        import zipfile

        with resolved_temp_dir() as root:
            write_text(root / "corpus" / "descriptor.xml", "<SaveGameData/>")
            with zipfile.ZipFile(root / "corpus" / "old.zip", "w") as archive:
                archive.writestr("campaign.xml", '<CampaignEngine z="1">\n<x cl="mm.Gone" z="4"></x>\n</CampaignEngine>')
            gate = self._gate(root, self.SHIP, '<x cl="mm.Gone" z="4"></x>')
        # The bare zip has no mod list, so the removed class in it can be another mod's.
        self.assertEqual((gate["status"], [row["status"] for row in gate["saves"]]), ("FAIL", ["REVIEW", "PASS", "FAIL"]))

    def test_a_save_that_cannot_be_read_is_review_with_its_reason(self) -> None:
        with resolved_temp_dir() as root:
            (root / "corpus" / "empty").mkdir(parents=True)
            gate = self._gate(root, self.SHIP)
        self.assertEqual((gate["status"], gate["saves"][0]["save_compat"]), ("REVIEW", "ERROR"))
        self.assertIn("campaign.xml", gate["saves"][0]["save_compat_reasons"][0])


class RevisionPackTests(unittest.TestCase):
    """S3: a pack passed the gate although its save names a class of a package the revision drops whole."""

    def _requirement(self, root: Path, body: str) -> dict:
        old, new, workspace = root / "old", root / "ws" / "working", root / "ws"
        for mod, classes in ((old, ["data.scripts.Plugin", "data.scripts.intel.OldIntel"]), (new, ["data.scripts.Plugin"])):
            write_mod_info(mod, mod_id="m")
            write_mod_class_jar(mod, classes)
        pack = {**{field: "text" for field in PACK_FIELDS}, "save_compat": {"save": str(_save(root / "save", body))}}
        write_evidence(workspace, migration_requirement(workspace, old, new), pack=pack)
        return migration_requirement(workspace, old, new)

    def test_a_save_that_names_a_removed_class_refuses_the_pack(self) -> None:
        with resolved_temp_dir() as root:
            result = self._requirement(root, '<x cl="data.scripts.Plugin" z="2"></x>\n<x cl="data.scripts.intel.OldIntel" z="3"></x>')
        self.assertFalse(result["satisfied"])
        self.assertIn("still names 1 class(es) this revision removes: data.scripts.intel.OldIntel", " ".join(result["problems"]))

    def test_other_mods_classes_in_the_save_do_not(self) -> None:
        with resolved_temp_dir() as root:
            result = self._requirement(root, '<x cl="data.scripts.Plugin" z="2"></x>\n<x cl="other.mod.Thing" z="3"></x>')
        self.assertEqual((result["satisfied"], result["how"]), (True, "pack"))

    def test_an_unreadable_jar_is_not_nothing_removed(self) -> None:
        with resolved_temp_dir() as root:
            for name in ("old", "new"):
                write_text(root / name / "mod_info.json", json.dumps({"id": "m", "jars": ["m.jar"]}))
                write_text(root / name / "m.jar", "damaged")
            result = migration_requirement(root / "ws", root / "old", root / "new")
            with self.assertRaises(ValueError):
                write_evidence(root / "ws", result, reason="a reason of more than twenty characters")
        self.assertEqual((result["required"], result["satisfied"]), (True, False))
        self.assertIn("cannot be read as a jar", result["problems"][0])


class RemovalPlanTests(unittest.TestCase):
    """S16: an object only a BLOCKED one refers to was DROPPABLE, and removing it broke the blocked one."""

    def _plan(self, root: Path, body: str) -> dict:
        write_mod_info(root / "mods" / "kept", mod_id="kept")
        write_mod_class_jar(root / "mods" / "kept", ["kept.Plugin"])
        return plan_removal(_save(root / "save", body, ("kept",)), root / "mods")

    def test_blocked_spreads_to_what_a_blocked_object_refers_to(self) -> None:
        body = ('<gone.A z="2"></gone.A>\n<gone.B z="3">\n<a ref="2"></a>\n</gone.B>\n<gone.C z="5">\n<b ref="3"></b>\n</gone.C>\n'
                '<gone.D z="6"></gone.D>\n<gone.E z="7">\n<d ref="6"></d>\n</gone.E>\n<list z="8">\n<x ref="3"></x>\n</list>')
        with resolved_temp_dir() as root:
            rows = {row["class"][-1]: row for row in self._plan(root, body)["rows"]}
        self.assertEqual({name: row["state"] for name, row in rows.items()},
                         {"A": "BLOCKED", "B": "BLOCKED", "C": "DROPPABLE", "D": "DROPPABLE", "E": "DROPPABLE"})
        self.assertEqual(rows["A"]["blocked_through"], {"class": "gone.B", "line": 4})
        self.assertEqual((rows["D"]["together_with"], rows["A"]["end_line"], rows["B"]["end_line"]), ([11], 3, 6))

    def test_two_objects_that_only_refer_to_each_other_stay_droppable(self) -> None:
        with resolved_temp_dir() as root:
            plan = self._plan(root, '<gone.A z="2">\n<b ref="3"></b>\n</gone.A>\n<gone.B z="3">\n<a ref="2"></a>\n</gone.B>')
        self.assertEqual((plan["droppable"], plan["blocked"]), (2, 0))

    def test_defined_in_is_planned_and_an_installed_mods_class_is_named_but_not_planned(self) -> None:
        with resolved_temp_dir() as root:
            plan = self._plan(root, '<f defined-in="gone.A" z="2"></f>\n<x cl="kept.Dropped" z="3"></x>')
        self.assertEqual([row["class"] for row in plan["rows"]], ["gone.A"])
        self.assertEqual(plan["not_planned"], ["kept.Dropped"])


class SnapshotTests(unittest.TestCase):
    """S7: `--replace` deleted the live save before the copy, and never looked at the manifest's hashes."""

    def setUp(self) -> None:
        context = resolved_temp_dir()
        self.root = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.root / "core").mkdir()
        self.rig = self.root / "rig"
        self.rig.mkdir()
        link_dir(self.root / "core", self.rig / "starsector-core")
        self.save = _save(self.rig / "saves" / "save_A", "<v>old</v>")
        patcher = mock.patch.object(save_snapshot, "_running_java_under", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _live(self) -> str:
        return (self.save / "campaign.xml").read_text(encoding="utf-8")

    def _names(self) -> list[str]:
        return sorted(path.name for folder in ("saves", "save_snapshots") for path in (self.rig / folder).iterdir())

    def test_restore_replaces_the_save_and_leaves_nothing_behind(self) -> None:
        snapshot_tag(self.rig, "save_A", "t1")
        write_text(self.save / "campaign.xml", "<new/>")
        write_text(self.save / "extra.txt", "x")
        result = snapshot_restore(self.rig, "t1", replace=True)
        self.assertIn("<v>old</v>", self._live())
        self.assertFalse((self.save / "extra.txt").exists())
        self.assertEqual((self._names(), result["old_save_left_at"]), (["save_A", "t1"], None))

    def test_a_copy_that_fails_keeps_the_live_save(self) -> None:
        snapshot_tag(self.rig, "save_A", "t1")
        write_text(self.save / "campaign.xml", "<new/>")
        with mock.patch.object(shutil, "copytree", side_effect=OSError("disk full")), self.assertRaisesRegex(SaveSnapshotError, "disk full"):
            snapshot_restore(self.rig, "t1", replace=True)
        self.assertEqual((self._live(), self._names()), ("<new/>", ["save_A", "t1"]))

    def test_a_swap_that_fails_puts_the_live_save_back(self) -> None:
        snapshot_tag(self.rig, "save_A", "t1")
        write_text(self.save / "campaign.xml", "<new/>")
        real = save_snapshot._replace

        def swap(source: str, target: Path) -> None:
            if ".restoring-" in source:
                raise OSError("held open")
            real(source, target)

        with mock.patch.object(save_snapshot, "_replace", swap), self.assertRaises(SaveSnapshotError):
            snapshot_restore(self.rig, "t1", replace=True)
        self.assertEqual((self._live(), self._names()), ("<new/>", ["save_A", "t1"]))

    def test_a_save_that_cannot_be_put_back_is_named_and_kept(self) -> None:
        snapshot_tag(self.rig, "save_A", "t1")
        write_text(self.save / "campaign.xml", "<new/>")
        real = save_snapshot._replace

        def swap(source: str, target: Path) -> None:
            if Path(target).name == "save_A" and Path(target).parent.name == "saves":
                raise OSError("held open")
            real(source, target)

        with mock.patch.object(save_snapshot, "_replace", swap), self.assertRaisesRegex(SaveSnapshotError, "replaced-"):
            snapshot_restore(self.rig, "t1", replace=True)
        kept = list((self.rig / "saves").glob(".save_A.replaced-*"))
        self.assertEqual([(path / "campaign.xml").read_text(encoding="utf-8") for path in kept], ["<new/>"])

    def test_a_changed_snapshot_is_refused(self) -> None:
        snapshot_tag(self.rig, "save_A", "t1")
        write_text(self.rig / "save_snapshots" / "t1" / "save_A" / "campaign.xml", "")
        write_text(self.save / "campaign.xml", "<new/>")
        with self.assertRaisesRegex(SaveSnapshotError, "campaign.xml"):
            snapshot_restore(self.rig, "t1", replace=True)
        self.assertEqual(self._live(), "<new/>")

    def test_a_tag_whose_copy_is_not_the_source_fails_and_the_tag_stays_free(self) -> None:
        real = shutil.copytree

        def short(source: Path, dest: Path) -> None:
            real(source, dest)
            write_text(Path(dest) / "campaign.xml", "")

        with mock.patch.object(shutil, "copytree", short), self.assertRaises(SaveSnapshotError):
            snapshot_tag(self.rig, "save_A", "t1")
        self.assertEqual(snapshot_list(self.rig), [])
        snapshot_tag(self.rig, "save_A", "t1")
        self.assertEqual([row["tag"] for row in snapshot_list(self.rig)], ["t1"])


MARKET = ('<economy z="10">\n<econ z="11">\n<markets z="12">\n<Market z="20">\n<id>alpha</id>\n<size>5</size>\n<factionId>pirates</factionId>\n'
          '<conditions z="21">\n<MCon z="22" i="arid"></MCon>\n{more}</conditions>\n</Market>\n</markets>\n</econ>\n</economy>\n<c cl="MCon" z="40" i="ore"></c>')


class FingerprintTests(unittest.TestCase):
    """S15: a condition, industry or submarket written as `ref` was dropped, so two different markets were "equal"."""

    def test_a_referenced_condition_counts(self) -> None:
        with resolved_temp_dir() as root:
            plain = offline_fingerprint(_save(root / "a", MARKET.format(more="")))
            extra = offline_fingerprint(_save(root / "b", MARKET.format(more='<MCon ref="40"></MCon>\n')))
            written = offline_fingerprint(_save(root / "c", MARKET.format(more='<MCon z="41" i="ore"></MCon>\n')))
        self.assertEqual(compare_fingerprints(plain, extra)["markets"], "differ")
        self.assertEqual(compare_fingerprints(written, extra)["markets"], "equal")

    def test_a_reference_to_nothing_is_not_comparable(self) -> None:
        with resolved_temp_dir() as root:
            row = offline_fingerprint(_save(root / "a", MARKET.format(more='<MCon ref="99"></MCon>\n')))["sections"]["markets"]
        self.assertFalse(row["comparable"])
        self.assertIn("1 reference(s)", row["reason"])

    def test_two_saves_without_a_market_are_not_equal(self) -> None:
        with resolved_temp_dir() as root:
            result = offline_fingerprint(_save(root / "a", "<x>1</x>"))
        self.assertTrue(result["sections"]["markets"]["comparable"])  # Salvor's contract: the section keeps its digest
        self.assertEqual(compare_fingerprints(result, result)["markets"], "not-comparable")

    def test_hundredths_rounds_like_java_for_any_float(self) -> None:
        values = {"nan": "0", "inf": "2147483647", "-inf": "-2147483648", "1e39": "2147483647", "1e30": "2147483647", "0.125": "13", "-0.125": "-12"}
        self.assertEqual({value: hundredths(float(value)) for value in values}, values)


class FormatSurveyTests(unittest.TestCase):
    def test_a_player_fleet_written_in_place_is_found(self) -> None:
        with resolved_temp_dir() as root:
            result = survey_save(_save(root / "a", '<playerFleet z="5">\n<fD z="6">\n<cargo z="7" mC="1.0"></cargo>\n</fD>\n</playerFleet>'))
        self.assertEqual(result["player_fleet"]["tag"], "playerFleet")
        self.assertIsNotNone(result["cargo"])


if __name__ == "__main__":
    unittest.main()
