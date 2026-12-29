"""ROADMAP-3 106.3, E6, E8 and E10: classes the game loads by name, what a hull needs, and what one spec names in another."""
from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path

from bridgeforge.scan.scanner import scan_mod
from tests.scan_reference_fixture import CLASS, FACTION, HULLS, MOD, MODS, WINGS, facts, findings, hull, info, make_core, variant, write_all
from tests.support import resolved_temp_dir

CLASSES = ("data-class-reference-missing", "configured-source-class-missing-from-jar")
HULL_NEEDS = ("hull-style-undefined", "hull-style-file-missing", "hull-phase-sprite-missing", "engine-style-undefined", "hull-style-sound-undefined")
LINKS = ("wing-variant-missing", "module-variant-missing", "hull-system-missing")
IMAGES = ("startup-asset-missing", "asset-reference-missing")
SOURCE = "package org.me;\npublic class Eff {}\n"


class ClassReferenceTests(unittest.TestCase):
    def _missing(self, root: Path, files: dict[str, str], **more) -> list[tuple]:
        return [(f.severity, f.file, f.evidence) for f in findings(root, CLASSES, files, **more)]

    def test_every_table_and_list_the_game_loads_classes_from_is_read(self) -> None:
        cases = {"data/campaign/special_items.csv": ("plugin", "name,id,plugin\nIt,tm_it,org.me.No\n#Old,old,org.me.Gone\n"),
                 "data/campaign/market_conditions.csv": ("script", "name,id,script\nC,tm_c,org.me.No\n"),
                 "data/campaign/abilities.csv": ("plugin", "name,id,plugin\nA,tm_a,org.me.No\n"),
                 "data/config/custom_entities.json": ("pluginClass", '{"tm_ent":{"pluginClass":"org.me.No"},"plain":{"sprite":"x"}}'),
                 "data/config/battle_objectives.json": ("effectClass", '{"tm_obj":{"effectClass":"org.me.No"}}'),
                 "data/campaign/terrain.json": ("plugin", '{"tm_ter":{"plugin":"org.me.No"}}'),
                 "data/campaign/events.json": ("script", '{"tm_ev":{"script":"org.me.No"}}')}
        with resolved_temp_dir() as root:
            for file, (field, text) in cases.items():
                with self.subTest(file=file):
                    self.assertEqual(self._missing(root, {file: text}), [("critical", file, [f"field:{field}", "class:org.me.No"])])
                    self.assertEqual(self._missing(root, {file: text.replace("org.me.No", CLASS)}), [])

    def test_a_source_the_game_never_compiles_is_not_the_class(self) -> None:
        weapon = {"data/weapons/tm_gun.wpn": '{"id":"tm_gun","everyFrameEffect":"org.me.Eff"}'}
        with resolved_temp_dir() as root:
            self.assertEqual(self._missing(root, {**weapon, "src/org/me/Eff.java": SOURCE}),
                             [("critical", "data/weapons/tm_gun.wpn", ["field:everyFrameEffect", "class:org.me.Eff", "source-only:src/org/me/Eff.java"])])
            self.assertEqual(self._missing(root, {**weapon, "org/me/Eff.java": SOURCE}), [])  # where the game's own compiler looks

    def test_a_source_under_data_wins_over_its_copy_in_src(self) -> None:
        source = "package data.scripts;\npublic class Eff {}\n"
        files = {"data/hullmods/hull_mods.csv": MODS + "Mod,tm_mod,data.scripts.Eff,\n", "data/scripts/Eff.java": source, "src/data/scripts/Eff.java": source}
        with resolved_temp_dir() as root:
            self.assertEqual(self._missing(root, files), [])
            del files["data/scripts/Eff.java"]
            self.assertEqual([f.id for f in findings(root, CLASSES, files)], ["configured-source-class-missing-from-jar"])  # said once

    def test_an_entity_the_game_leaves_out_never_asks_for_its_class(self) -> None:
        file = "data/config/custom_entities.json"
        own = '{"tm_a":{"baseId":"tm_a","pluginClass":"org.me.No"}%s}'
        with resolved_temp_dir() as root:
            self.assertEqual(self._missing(root, {file: own % ""}), [("low", file, ["field:pluginClass", "class:org.me.No", "entity-never-loaded:tm_a"])])
            for more in (',"tm_b":{"pluginClass":"org.me.No"}', ',"tm_c":{},"tm_b":{"baseId":"tm_c","pluginClass":"org.me.No"}',
                         ',"tm_b":{"baseId":"of_a_mod_not_seen","pluginClass":"org.me.No"}'):
                with self.subTest(more):  # an entity that is loaded names it too
                    self.assertEqual([severity for severity, _file, _evidence in self._missing(root, {file: own % more})], ["critical"])

    def test_a_library_that_was_read_and_lacks_the_class(self) -> None:
        row = {"data/hullmods/hull_mods.csv": MODS + "Mod,tm_mod,org.lazywizard.lazylib.Gone,\n"}
        with resolved_temp_dir() as root:
            for package, severity in (("org.lazywizard.lazylib", "critical"), ("org.lazywizard.console", "low")):
                library = {"data/other.txt": "", f"{package.replace('.', '/')}/MathUtils.java": ""}
                with self.subTest(package=package):
                    case = write_all(root / package, {"tm/mod_info.json": info("tm", "lib"), **{f"tm/{k}": v for k, v in {**MOD, **row}.items()},
                                                      "mods/Lib/mod_info.json": json.dumps({"id": "lib", "version": "1", "jars": ["lib.jar"]}), **{f"mods/Lib/{k}": v for k, v in library.items()}})
                    with zipfile.ZipFile(case / "mods" / "Lib" / "lib.jar", "w") as jar:
                        jar.writestr(f"{package.replace('.', '/')}/MathUtils.class", b"")
                    core = root / "core" if (root / "core").is_dir() else make_core(root / "core")
                    found = [f for f in scan_mod(case / "tm", vanilla_core=core, provider_roots=[case / "mods"]).findings if f.id == CLASSES[0]]
                    self.assertEqual([f.severity for f in found], [severity])
                    self.assertIn("declared dependency read, class absent" if severity == "critical" else "external dependency, unverified", found[0].evidence)


class HullNeedTests(unittest.TestCase):
    def test_a_clean_mod_has_none(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(facts(findings(root, HULL_NEEDS + LINKS + IMAGES + CLASSES)), [])

    def test_an_undefined_hull_style_and_a_style_file_or_sound_that_is_not_there(self) -> None:
        boat, styles = "data/hulls/tm_boat.ship", "data/config/hull_styles.json"
        own = json.dumps({"TM": {"cover": "graphics/nope.png", "shieldRaiseSet": "nope_sound"}})
        with resolved_temp_dir() as root:
            self.assertEqual(facts(findings(root, HULL_NEEDS, {boat: hull("tm_boat", style="NOPE")})), [("hull-style-undefined", "critical", boat, ["style:NOPE"])])
            self.assertEqual(facts(findings(root, HULL_NEEDS, {boat: hull("tm_boat", style="TM"), styles: own})),
                             [("hull-style-file-missing", "critical", styles, ["style:TM", "path:graphics/nope.png"]),
                              ("hull-style-sound-undefined", "high", styles, ["style:TM", "sound:nope_sound"])])

    def test_a_styles_file_that_does_not_parse_makes_nothing_undefined(self) -> None:
        with resolved_temp_dir() as root:
            files = {"data/hulls/tm_boat.ship": hull("tm_boat", style="TM"), "data/config/hull_styles.json": '{"TM":{"a":[}'}
            self.assertEqual(facts(findings(root, HULL_NEEDS, files)), [])

    def test_an_undefined_engine_style(self) -> None:
        slots = [{"style": "CUSTOM", "styleId": "nope"}, {"style": "LOW_TECH"}, {"style": "CUSTOM", "styleSpec": {}}]
        with resolved_temp_dir() as root:
            self.assertEqual(facts(findings(root, HULL_NEEDS, {"data/hulls/tm_boat.ship": hull("tm_boat", engineSlots=slots)})),
                             [("engine-style-undefined", "high", "data/hulls/tm_boat.ship", ["style:nope"])])

    def test_a_phase_hull_needs_its_glow_images(self) -> None:
        phase = {"data/hulls/ship_data.csv": HULLS + "Boat,tm_boat,,PHASE,phasecloak,,\n", "data/hulls/tm_boat.ship": hull("tm_boat", spriteName="graphics/ghost.png"),
                 "graphics/ghost.png": "x", "graphics/ghost_glow1.png": "x"}
        with resolved_temp_dir() as root:
            self.assertEqual(facts(findings(root, HULL_NEEDS, phase)),
                             [("hull-phase-sprite-missing", "critical", "data/hulls/tm_boat.ship", ["hull:tm_boat", "path:graphics/ghost_glow2.png"])])
            self.assertEqual(findings(root, HULL_NEEDS, {**phase, "graphics/ghost_glow2.png": "x"}), [])

    def test_a_dependencys_style_counts_and_an_unseen_dependency_leaves_it_unknown(self) -> None:
        files, library = {"data/hulls/tm_boat.ship": hull("tm_boat", style="LIB")}, {"data/config/hull_styles.json": '{"LIB":{}}'}
        with resolved_temp_dir() as root:
            self.assertEqual(findings(root, HULL_NEEDS, files, library=library), [])
            unseen = findings(root, HULL_NEEDS, files, library=library, visible=False)
            self.assertEqual([(f.id, f.severity, f.classification, f.confidence) for f in unseen], [("hull-style-undefined", "medium", "UNKNOWN", "LOW")])


class SpecLinkTests(unittest.TestCase):
    CASES = (
        ("wing-variant-missing", {"data/hulls/wing_data.csv": WINGS + "tm_ftr_wing,nope_std,FIGHTER,x\n#old_wing,gone_std,FIGHTER,x\n"},
         "data/hulls/wing_data.csv", ["variant:nope_std", "wing:tm_ftr_wing"], {"data/variants/deep/n.variant": variant("nope_std", "tm_boat")}),
        ("module-variant-missing", {"data/variants/tm_boat_std.variant": variant("tm_boat_std", "tm_boat", modules=[{"WS 1": "nope_mod"}, {"WS 2": "tm_boat_Hull"}])},
         "data/variants/tm_boat_std.variant", ["variant:nope_mod", "slot:WS 1"], {"data/variants/n.variant": variant("nope_mod", "tm_boat")}),
        ("hull-system-missing", {"data/hulls/ship_data.csv": HULLS + "Boat,tm_boat,nope,,,,\nNo file,ghost,gone,,,,\n"},
         "data/hulls/ship_data.csv", ["system:nope", "hull:tm_boat"], {"data/shipsystems/n.system": '{"id":"nope"}'}),
        ("hull-system-missing", {"data/hulls/skins/tm_boat_x.skin": '{"skinHullId":"tm_boat_x","baseHullId":"tm_boat","systemId":"nope"}'},
         "data/hulls/skins/tm_boat_x.skin", ["system:nope", "skin:tm_boat_x"], {"data/shipsystems/n.system": '{"id":"nope"}'}),
    )

    def test_a_name_nothing_defines_is_reported_as_read_from_the_code(self) -> None:
        with resolved_temp_dir() as root:
            for ident, files, file, evidence, supplied in self.CASES:
                with self.subTest(ident=ident, file=file):
                    found = findings(root, LINKS, files)
                    self.assertEqual(facts(found), [(ident, "high", file, evidence)])
                    self.assertEqual((found[0].classification, found[0].confidence), ("REVIEW", "MEDIUM"))
                    self.assertIn("not seen in a run", found[0].explanation)
                    self.assertEqual(findings(root, LINKS, {**files, **supplied}), [])
                    self.assertEqual(findings(root, LINKS, files, library=supplied), [])
                    self.assertEqual([f.classification for f in findings(root, LINKS, files, library=supplied, visible=False)], ["UNKNOWN"])


class NamedImageTests(unittest.TestCase):
    def _paths(self, root: Path, files: dict[str, str], **more) -> list[tuple]:
        return [(f.id, f.file, f.evidence[:2]) for f in findings(root, IMAGES, files, **more)]

    def test_hull_mod_and_skin_sprites(self) -> None:
        skin = "data/hulls/skins/tm_boat_x.skin"
        with resolved_temp_dir() as root:
            self.assertEqual(self._paths(root, {"data/hullmods/hull_mods.csv": MODS + f"Mod,tm_mod,{CLASS},graphics/no.png\n#Old,old,{CLASS},graphics/gone.png\n"}),
                             [("startup-asset-missing", "data/hullmods/hull_mods.csv", ["field:sprite", "path:graphics/no.png"])])
            self.assertEqual(self._paths(root, {skin: '{"skinHullId":"tm_boat_x","baseHullId":"tm_boat","spriteName":"graphics/no.png"}'}),
                             [("asset-reference-missing", skin, ["field:spriteName", "path:graphics/no.png"])])

    def test_the_images_of_a_faction_the_game_reads(self) -> None:
        file = "data/world/factions/tmf.faction"
        faction = {**FACTION, "logo": "graphics/a.png", "crest": "graphics/b.png", "flags": [{"logo": "graphics/c.png", "crest": "graphics/flag.png"}],
                   "portraits": {"standard_male": ["graphics/d.png", "graphics/face.png"], "note": ["graphics/e.png"]}}
        with resolved_temp_dir() as root:
            found = self._paths(root, {file: json.dumps(faction)})
            self.assertEqual({evidence[1] for _id, _file, evidence in found}, {f"path:graphics/{name}.png" for name in "abcd"})
            self.assertEqual(self._paths(root, {"data/world/factions/spare.faction": json.dumps(faction)}), [])  # in no factions.csv
            self.assertEqual(self._paths(root, {file: json.dumps(faction)}, library={f"graphics/{name}.png": "x" for name in "abcd"}), [])


if __name__ == "__main__":
    unittest.main()
