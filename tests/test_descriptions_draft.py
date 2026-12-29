"""`bridgeforge descriptions draft` (ROADMAP item 73 D1; owner decision 2026-10-14)."""
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.descriptions import CREDITS_FILE, apply_draft, parse_draft, parse_draft_sources
from bridgeforge.agent_command import AgentTimeout
from bridgeforge.descriptions_draft import DRAFT_RELATIVE, check_crafted, draft_descriptions, draft_workspace
from bridgeforge.sibling_assets import sibling_roots
from tests.support import resolved_temp_dir

SHIP_DATA = "name,id,designation,tech/manufacturer,hints\n{rows}"
GOOD = "A sturdy escort hull. It carries light weapons and a modest cargo bay."


def make_mod(root: Path, name: str, mod_id: str, hulls: list[str], described: dict[str, str] | None = None) -> Path:
    working = root / name / "working"
    (working / "data" / "hulls").mkdir(parents=True)
    (working / "data" / "strings").mkdir(parents=True)
    (working / "mod_info.json").write_text(json.dumps({"id": mod_id, "name": name, "author": "Someone", "version": "1"}), encoding="utf-8")
    (working / "data" / "hulls" / "ship_data.csv").write_text(
        SHIP_DATA.format(rows="".join(f"{h.title()},{h},Frigate,Low Tech,\n" for h in hulls)), encoding="utf-8")
    rows = "".join(f"{cid},SHIP,{text},,,,,\n" for cid, text in (described or {}).items())
    (working / "data" / "strings" / "descriptions.csv").write_text("id,type,text1,text2,text3,text4,text5,notes\n" + rows, encoding="utf-8")
    return root / name


class StubCrafter:
    def __init__(self, text: str = GOOD) -> None:
        self.text, self.calls, self.entries = text, 0, []

    def __call__(self, chunk_file: Path) -> str:
        self.calls += 1
        document = json.loads(chunk_file.read_text(encoding="utf-8"))
        for entry in document["entries"]:
            entry["text"] = self.text
            self.entries.append(entry)
        chunk_file.write_text(json.dumps(document), encoding="utf-8")
        return "ok"


class DraftSourceOrderTests(unittest.TestCase):
    def test_version_beats_sibling_beats_crafted(self) -> None:
        with resolved_temp_dir() as root:
            target = make_mod(root, "Mod", "modid", ["h_version", "h_sibling", "h_crafted"])
            # Another version of the same mod and a sibling mod both describe h_version; only the sibling has h_sibling.
            make_mod(root, "Mod old", "modid", ["h_version"], {"h_version": "From the old version."})
            make_mod(root, "Pack mate", "other", ["h_version", "h_sibling"], {"h_version": "From the sibling.", "h_sibling": "From the sibling."})
            crafter = StubCrafter()
            result = draft_workspace(target, crafter=crafter)
            rows = {(r[0]): r for r in parse_draft(target / DRAFT_RELATIVE)}
            sources = parse_draft_sources(target / DRAFT_RELATIVE)
        self.assertEqual(rows["h_version"][2], "From the old version.")
        self.assertEqual(sources[("h_version", "SHIP")], "version: Mod old")
        self.assertEqual(rows["h_sibling"][2], "From the sibling.")
        self.assertEqual(sources[("h_sibling", "SHIP")], "sibling: Pack mate")
        self.assertEqual(rows["h_crafted"][2], GOOD)
        self.assertEqual(sources[("h_crafted", "SHIP")], "crafted")
        self.assertEqual(result["by_source"], {"version": 1, "sibling": 1, "crafted": 1})
        self.assertEqual([e["id"] for e in crafter.entries], ["h_crafted"])  # the agent only sees what no copy had
        self.assertEqual(crafter.entries[0]["facts"]["name"], "H_Crafted")

    def test_no_crafted_skips_the_agent_and_lists_the_rest_unresolved(self) -> None:
        with resolved_temp_dir() as root:
            target = make_mod(root, "Mod", "modid", ["h_one"])
            result = draft_workspace(target, crafter=None)
            text = (target / DRAFT_RELATIVE).read_text(encoding="utf-8")
        self.assertEqual(result["rows"], 0)
        self.assertEqual(result["unresolved"][0]["id"], "h_one")
        self.assertIn("## Unresolved", text)

    def test_extra_version_source_folder_is_searched_by_mod_id(self) -> None:
        with resolved_temp_dir() as root:
            queue = root / "queue"
            queue.mkdir()
            target = make_mod(queue, "Mod", "modid", ["h_one"])
            done = root / "Done"
            make_mod(done, "Mod archive", "modid", ["h_one"], {"h_one": "Archived text."})
            draft_workspace(target, crafter=None, version_sources=[done])
            sources = parse_draft_sources(target / DRAFT_RELATIVE)
        self.assertTrue(sources[("h_one", "SHIP")].startswith("version:"))


class LockedNeighbourTests(unittest.TestCase):
    def test_a_workspace_that_cannot_be_listed_is_named_and_left_out(self) -> None:
        with resolved_temp_dir() as root:
            target = make_mod(root, "Mod", "modid", ["h_one"])
            good = make_mod(root, "Other", "other", ["h_two"])
            locked = make_mod(root, "Locked", "locked", []) / "original"
            locked.mkdir()
            listing, errors = Path.iterdir, io.StringIO()

            def iterdir(path: Path):
                if path == locked:
                    raise PermissionError(13, "Access is denied", str(path))
                return listing(path)

            with mock.patch.object(Path, "iterdir", iterdir), contextlib.redirect_stderr(errors):
                roots = sibling_roots(target)
        self.assertEqual(roots, [good / "working"])
        self.assertIn("Locked cannot be read", errors.getvalue())


class CraftedRowTests(unittest.TestCase):
    def test_bad_crafted_text_is_rejected_not_written(self) -> None:
        with resolved_temp_dir() as root:
            target = make_mod(root, "Mod", "modid", ["h_one"])
            result = draft_workspace(target, crafter=StubCrafter("One sentence only."))
        self.assertEqual(result["rows"], 0)
        self.assertIn("sentence", result["unresolved"][0]["reason"])

    def test_a_craft_agent_stopped_at_its_timeout_leaves_its_rows_unresolved(self) -> None:
        def stopped(chunk_file: Path) -> str:
            StubCrafter(GOOD)(chunk_file)
            raise AgentTimeout(5, "half way")

        with resolved_temp_dir() as root:
            result = draft_workspace(make_mod(root, "Mod", "modid", ["h_one"]), crafter=stopped)
        self.assertEqual(result["rows"], 0)
        self.assertIn("did not finish within 5s", result["unresolved"][0]["reason"])

    def test_check_crafted_rules(self) -> None:
        self.assertIsNone(check_crafted(GOOD))
        self.assertEqual(check_crafted(""), "blank")
        self.assertIsNotNone(check_crafted("Has | a bar. And two."))
        self.assertIsNotNone(check_crafted("舰船. Second sentence."))
        self.assertIsNotNone(check_crafted("One. Two. Three. Four. Five."))

    def test_only_crafted_rows_are_credited_as_crafted_on_apply(self) -> None:
        with resolved_temp_dir() as root:
            target = make_mod(root, "Mod", "modid", ["h_version", "h_crafted"])
            make_mod(root, "Mod old", "modid", ["h_version"], {"h_version": "From the old version."})
            draft_workspace(target, crafter=StubCrafter())
            apply_draft(target, target / DRAFT_RELATIVE)
            credits = (target / "working" / CREDITS_FILE).read_text(encoding="utf-8")
            csv_text = (target / "working" / "data" / "strings" / "descriptions.csv").read_text(encoding="utf-8")
        self.assertIn("h_crafted", credits)
        self.assertNotIn("h_version", credits)
        self.assertIn("From the old version.", csv_text)
        self.assertIn(GOOD, csv_text)

    def test_a_hand_written_three_column_draft_still_counts_as_crafted(self) -> None:
        with resolved_temp_dir() as root:
            target = make_mod(root, "Mod", "modid", [])
            draft = root / "d.md"
            draft.write_text("| ID | Type | Text |\n| --- | --- | --- |\n| `x_ship` | SHIP | A hull. |\n", encoding="utf-8")
            apply_draft(target, draft)
            credits = (target / "working" / CREDITS_FILE).read_text(encoding="utf-8")
        self.assertIn("x_ship", credits)


class QueueTests(unittest.TestCase):
    def test_queue_run_writes_a_sheet_per_workspace_and_removes_the_checkpoint(self) -> None:
        with resolved_temp_dir() as root:
            make_mod(root, "A", "a", ["a_hull"])
            make_mod(root, "B", "b", ["b_hull"])
            checkpoint = root / "description-drafts.partial.jsonl"
            result = draft_descriptions(root, crafter=StubCrafter(), checkpoint_path=checkpoint, quiet=True)
            sheets = [(root / n / DRAFT_RELATIVE).is_file() for n in ("A", "B")]
        self.assertEqual((result["mods"], result["rows"], result["by_source"]["crafted"]), (2, 2, 2))
        self.assertEqual(sheets, [True, True])
        self.assertFalse(checkpoint.exists())


class GroundedFactsTests(unittest.TestCase):
    """ROADMAP-3 items 92.15/92.30 (2026-11-16): 13 of 23 crafted rows contradicted the mod's data."""

    def test_facts_carry_the_spec_fields_that_decide_what_a_thing_is(self) -> None:
        from bridgeforge.descriptions_draft import _facts

        with resolved_temp_dir() as root:
            data = root / "data"
            (data / "hulls").mkdir(parents=True)
            (data / "weapons").mkdir()
            (data / "shipsystems").mkdir()
            (data / "hulls" / "ship_data.csv").write_text("name,id,designation\nRaidsuit,mm_r,Destroyer\n", encoding="utf-8")
            (data / "hulls" / "mm_r.ship").write_text('{"hullId":"mm_r","hullSize":"FRIGATE"}', encoding="utf-8")
            (data / "weapons" / "weapon_data.csv").write_text("name,id,type,damage/shot,range,hints\nLance,mm_l,ENERGY,2800,1200,STRIKE\n", encoding="utf-8")
            (data / "weapons" / "mm_l.wpn").write_text('{"id":"mm_l","type":"BALLISTIC","size":"LARGE","specClass":"projectile"}', encoding="utf-8")
            (data / "shipsystems" / "ship_systems.csv").write_text("name,id\nReckoning,bt_r\n", encoding="utf-8")
            (data / "shipsystems" / "bt_r.system").write_text('{"id":"bt_r","type":"TELEPORTER","aiType":"PHASE_DISPLACER"}', encoding="utf-8")
            facts = _facts(root, {"name": "Mod"})
            hull, weapon, system = facts("mm_r", "hull"), facts("mm_l", "weapon"), facts("bt_r", "ship-system")
        self.assertEqual(hull["hull_size"], "FRIGATE")
        self.assertEqual((weapon["damage/shot"], weapon["hints"], weapon["damage_type"], weapon["mount_size"]), ("2800", "STRIKE", "ENERGY", "LARGE"))
        self.assertEqual((system["spec_type"], system["ai_type"]), ("TELEPORTER", "PHASE_DISPLACER"))

    def test_contradictions_from_the_batch_are_rejected(self) -> None:
        from bridgeforge.descriptions_draft import check_against_facts

        self.assertIn("STRIKE", check_against_facts("A Musashi energy weapon suited to general combat roles.", {"hints": "STRIKE,USE_VS_FRIGATES"}))
        self.assertIn("FRIGATE", check_against_facts("A destroyer-class hull for raiding.", {"hull_size": "FRIGATE"}))
        self.assertIn("TELEPORTER", check_against_facts("Pushes weapons past their limits.", {"kind": "ship-system", "spec_type": "TELEPORTER"}))
        self.assertIsNone(check_against_facts("Tears the ship out of normal space and sets it down at a new position in an instant.",
                                              {"kind": "ship-system", "spec_type": "TELEPORTER"}))
        self.assertIsNone(check_against_facts("A long-range strike cannon.", {"hints": "STRIKE", "hull_size": ""}))


if __name__ == "__main__":
    unittest.main()


class CsvRowShapeTests(unittest.TestCase):
    def test_rows_with_extra_or_missing_cells_are_read_not_crashed_on(self) -> None:
        # 93.61: `descriptions draft` for Station Augments crashed on a sibling descriptions.csv row with more cells than its
        # header ('list' object has no attribute 'strip'): DictReader puts extra cells in a list under the None key.
        from bridgeforge.sibling_assets import _read_rows

        with resolved_temp_dir() as root:
            path = root / "descriptions.csv"
            path.write_text("id,type,text1\n"
                            " ship_a ,SHIP, A hull ,extra,cells\n"
                            "ship_b,SHIP\n", encoding="utf-8")
            rows = _read_rows(path)
        self.assertEqual(rows, [{"id": "ship_a", "type": "SHIP", "text1": "A hull"},
                                {"id": "ship_b", "type": "SHIP", "text1": ""}])
