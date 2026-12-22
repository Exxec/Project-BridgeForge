"""faction-commander-skill-unregistered (ROADMAP-3 104.20): Hiigaran Descendants, RC10LV-G34-0985a-20261221."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.fixers import FixerError, apply_fix, compute_fix
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir

FINDING = "faction-commander-skill-unregistered"
SKILLS = ("id,name,tags\nofficer_management,Officer,\nelectronic_warfare,Warfare,\ncoordinated_maneuvers,Manoeuvres,\n"
          "best_of_the_best,Best,player_only\n#fleet_logistics,Logistics,\n#fighter_doctrine,Fighter,\"npc_only, deprecated\"\n")


class CommanderSkillTests(unittest.TestCase):
    def _case(self, root: Path, skills: str, shuffle: str = '"commanderSkillsShuffleProbability":0,', extra: str = "") -> tuple[Path, Path, Path]:
        core, mod = root / "core", root / "mod"
        for folder in (core / "data" / "characters" / "skills", mod / "data" / "world" / "factions"):
            folder.mkdir(parents=True)
        (core / "data" / "characters" / "skills" / "skill_data.csv").write_text(SKILLS, encoding="utf-8")
        (mod / "mod_info.json").write_text(json.dumps({"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}), encoding="utf-8")
        (mod / "data" / "world" / "factions" / "factions.csv").write_text("faction\ndata/world/factions/f.faction\n", encoding="utf-8")
        faction = mod / "data" / "world" / "factions" / "f.faction"
        faction.write_bytes(('{\r\n\t"id":"f", # the "faction"\r\n\t"factionDoctrine":{\r\n\t\t' + shuffle + '\r\n\t\t"commanderSkills":[' + skills
                             + '],\r\n\t},\r\n' + extra + '}\r\n').encode("utf-8"))
        return mod, core, faction

    def _found(self, mod: Path, core: Path | None, providers: list[Path] | None = None) -> list:
        return [f for f in scan_mod(mod, vanilla_core=core, provider_roots=providers).findings if f.id == FINDING]

    def _provider(self, root: Path, mod: Path, skills: str) -> Path:
        """A mods folder holding `lib`, which `mod` declares and which registers `skills` in its own skill_data.csv."""
        lib = root / "mods" / "Lib"
        (lib / "data" / "characters" / "skills").mkdir(parents=True)
        (lib / "mod_info.json").write_text(json.dumps({"id": "lib", "name": "L", "version": "1", "gameVersion": "0.98.5a-RC10"}), encoding="utf-8")
        (lib / "data" / "characters" / "skills" / "skill_data.csv").write_text("id,name,tags\n" + skills, encoding="utf-8")
        info = json.loads((mod / "mod_info.json").read_text(encoding="utf-8"))
        (mod / "mod_info.json").write_text(json.dumps({**info, "dependencies": [{"id": "lib"}]}), encoding="utf-8")
        return root / "mods"

    def test_a_commented_out_skill_listed_first_is_high_and_names_the_skill(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, '"fighter_doctrine","officer_management"')
            found = self._found(mod, core)
            without_core = self._found(mod, None)
        self.assertEqual([(f.severity, f.classification, f.evidence) for f in found], [("high", "REVIEW", ["commanderSkills:fighter_doctrine"])])
        self.assertEqual(without_core, [])

    def test_a_third_entry_of_an_unshuffled_list_is_low_and_of_a_shuffled_one_high(self) -> None:
        third = '"officer_management","electronic_warfare","fighter_doctrine"'
        for shuffle, severity in (('"commanderSkillsShuffleProbability":0,', "low"), ('"commanderSkillsShuffleProbability":1,', "high"), ("", "low")):
            with self.subTest(shuffle=shuffle), resolved_temp_dir() as root:
                mod, core, _ = self._case(root, third, shuffle)
                self.assertEqual([f.severity for f in self._found(mod, core)], [severity])

    def test_a_player_only_skill_before_it_is_dropped_first_so_the_third_entry_is_reached(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, '"best_of_the_best","officer_management","fighter_doctrine"')
            self.assertEqual([f.severity for f in self._found(mod, core)], ["high"])

    def test_any_other_unregistered_skill_stops_the_game_wherever_it_stands(self) -> None:
        # CoreLifecyclePluginImpl.verifyFactionData walks the whole list at every load and forgives fighter_doctrine only.
        with resolved_temp_dir() as root:
            mod, core, faction = self._case(root, '"officer_management","electronic_warfare","fleet_logistics"')
            found = self._found(mod, core)
            faction.write_bytes(faction.read_bytes().replace(b'"commanderSkills"', b'"officerSkills"').replace(b"fleet_logistics", b"fighter_doctrine"))
            officers = self._found(mod, core)
            apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core}))
            left = self._found(mod, core)
        self.assertEqual([(f.severity, f.evidence) for f in found], [("high", ["commanderSkills:fleet_logistics"])])
        self.assertEqual([(f.severity, f.evidence) for f in officers], [("high", ["officerSkills:fighter_doctrine"])])
        self.assertEqual(left, [])

    def test_an_id_nobody_knows_counts_only_once_every_dependency_was_looked_at(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, '"officer_management","lib_skill","nonsense"')
            mods = self._provider(root, mod, "lib_skill,Lib,\n")
            unresolved, resolved = self._found(mod, core), self._found(mod, core, [mods])
        self.assertEqual(unresolved, [])
        self.assertEqual([f.evidence for f in resolved], [["commanderSkills:nonsense"]])

    def test_a_skill_a_dependency_registers_is_neither_flagged_nor_removed(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, faction = self._case(root, '"fighter_doctrine","nonsense"')
            mods = self._provider(root, mod, "fighter_doctrine,Fighter,\n")
            found = self._found(mod, core, [mods])
            before = faction.read_bytes()
            rows = [{"id": f.id, "file": f.file, "evidence": f.evidence} for f in found]
            apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core, "scan_findings": rows}))
            by_scan = faction.read_bytes()
            faction.write_bytes(before)
            apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core, "provider_roots": [mods]}))
            by_providers = faction.read_bytes()
        self.assertEqual([f.evidence for f in found], [["commanderSkills:nonsense"]])
        self.assertIn(b'"commanderSkills":["fighter_doctrine",]', by_scan)
        self.assertEqual(by_scan, by_providers)

    def test_a_faction_the_game_does_not_load_a_stray_byte_and_a_nested_entry(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, faction = self._case(root, '"fighter_doctrine",{"a":1}')
            faction.write_bytes(faction.read_bytes().replace(b'the "faction"', b"the faction\x92s"))
            stray = self._found(mod, core)
            with self.assertRaises(FixerError):
                compute_fix(mod, FINDING, {"vanilla_core": core})
            (mod / "data" / "world" / "factions" / "factions.csv").write_text("faction\n", encoding="utf-8")
            unloaded = self._found(mod, core)
        self.assertEqual([f.severity for f in stray], ["high"])
        self.assertEqual(unloaded, [])

    def test_a_file_over_a_vanilla_faction_is_high_because_its_order_is_vanillas_too(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, '"officer_management","electronic_warfare","fighter_doctrine"')
            vanilla = core / "data" / "world" / "factions"
            vanilla.mkdir(parents=True)
            (vanilla / "f.faction").write_text('{"id":"f"}', encoding="utf-8")
            self.assertEqual([f.severity for f in self._found(mod, core)], ["high"])

    def test_registered_skills_and_a_skill_the_mod_registers_are_not_flagged(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, '"officer_management","electronic_warfare"')
            clean = self._found(mod, core)
        with resolved_temp_dir() as root:
            mod, core, _ = self._case(root, '"fighter_doctrine"')
            own = mod / "data" / "characters" / "skills" / "skill_data.csv"
            own.parent.mkdir(parents=True)
            own.write_text("id,name,tags\nfighter_doctrine,Fighter,\n", encoding="utf-8")
            registered = self._found(mod, core)
        self.assertEqual((clean, registered), ([], []))

    def test_a_list_in_an_old_doctrine_block_is_never_read_and_not_flagged(self) -> None:
        # The Nomads: SpecStore passes `doctrine` to the ship roles only (RC10 javap 2026-12-22).
        with resolved_temp_dir() as root:
            mod, core, faction = self._case(root, '"fighter_doctrine"', '"commanderSkillsShuffleProbability":1,')
            faction.write_bytes(faction.read_bytes().replace(b'"factionDoctrine"', b'"doctrine"'))
            self.assertEqual(self._found(mod, core), [])

    def test_the_fixer_removes_only_the_entry_and_its_line(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, faction = self._case(root, '\r\n\t\t\t"officer_management", # keep "this"\r\n\t\t\t"fighter_doctrine", # gone\r\n\t\t\t"electronic_warfare",\r\n\t\t',
                                            extra='\t"note":"fighter_doctrine",\r\n')
            before = faction.read_bytes()
            apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core}))
            after = faction.read_bytes()
            left = self._found(mod, core)
        self.assertEqual(after, before.replace(b'\t\t\t"fighter_doctrine", # gone\r\n', b""))
        self.assertEqual(left, [])

    def test_the_fixer_edits_a_one_line_list_first_middle_and_last(self) -> None:
        for skills in ('"fighter_doctrine","officer_management"', '"officer_management","fighter_doctrine","electronic_warfare"', '"officer_management","fighter_doctrine"'):
            with self.subTest(skills=skills), resolved_temp_dir() as root:
                mod, core, _ = self._case(root, skills)
                apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core}))
                self.assertEqual(self._found(mod, core), [])

    def test_the_fixer_leaves_a_commented_out_list_alone_and_refuses_without_a_core_or_a_hit(self) -> None:
        with resolved_temp_dir() as root:
            mod, core, faction = self._case(root, '"fighter_doctrine","officer_management"', '#"commanderSkills":["fighter_doctrine"],\r\n\t\t"commanderSkillsShuffleProbability":0,')
            with self.assertRaises(FixerError):
                compute_fix(mod, FINDING, {})
            apply_fix(compute_fix(mod, FINDING, {"vanilla_core": core}))
            self.assertIn(b'#"commanderSkills":["fighter_doctrine"],', faction.read_bytes())
            with self.assertRaises(FixerError):
                compute_fix(mod, FINDING, {"vanilla_core": core})


if __name__ == "__main__":
    unittest.main()
