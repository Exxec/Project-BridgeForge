"""`bridgeforge library-builds`: a removed game method, a consumer it does not reach and a build that is not here have three outcomes (ROADMAP-3 110.8)."""
from __future__ import annotations

import contextlib
import functools
import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge import library_builds as lb
from bridgeforge.cli import main
from bridgeforge.linkage import core_index
from tests import test_library_users as made_there
from tests.support import javac_path, resolved_temp_dir, write_text as _write

GAME = {"com/fs/starfarer/api/Ship.java": "package com.fs.starfarer.api; public interface Ship { void turn(); %s }",
        "com/fs/starfarer/api/Plugin.java": "package com.fs.starfarer.api; public interface Plugin { void tick(); %s }"}
LIBRARY = {
    "bf/legacyfleets/LegacyFleets.java": "package bf.legacyfleets; public class LegacyFleets { public static void createFleet(com.fs.starfarer.api.Ship s) { s.turn(); } }",
    "bf/legacyworld/LegacyWorld.java": "package bf.legacyworld; public class LegacyWorld { public static void addPlanet(com.fs.starfarer.api.Ship s) { bf.Drones.go(s); } }",
    "bf/Drones.java": "package bf; public class Drones { public static void go(com.fs.starfarer.api.Ship s) { s.launch(); } }",
    "bf/Ticker.java": "package bf; public class Ticker implements com.fs.starfarer.api.Plugin { public void tick() { } }",
}


@functools.cache
def _built() -> dict[str, bytes]:
    """The library compiled against the first build, and three builds of a game."""
    jars = {}
    with resolved_temp_dir() as root:
        for name, ship, plugin in (("one", "void launch();", ""), ("two", "", ""), ("three", "void launch();", "void late();")):
            out = made_there._javac(root / name, {file: text % (ship if "Ship" in file else plugin) for file, text in GAME.items()})
            made_there._pack(list(out.rglob("*.class")), out, root / f"{name}.jar")
        out = made_there._javac(root / "lib", LIBRARY, root / "one.jar")
        made_there._pack(list(out.rglob("*.class")), out, root / "lib.jar")
        for path in root.glob("*.jar"):
            jars[path.stem] = path.read_bytes()
    return jars


@unittest.skipUnless(javac_path(), "needs a JDK")
class LibraryBuildsTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.addCleanup(core_index.cache_clear)
        self.library = self.root / "lib.jar"
        self.library.write_bytes(_built()["lib"])
        for name in ("one", "two", "three"):
            (self.root / name).mkdir()
            (self.root / name / "starfarer.api.jar").write_bytes(_built()[name])
        self.enterContext(mock.patch("bridgeforge.targets.core_build", self.build_of))

    def build_of(self, core: Path) -> str:
        from bridgeforge.targets import TargetError

        if not (core / "starfarer.api.jar").is_file():
            raise TargetError(f"{core} is not a starsector-core folder")
        return f"0.1-{core.name}"

    def run_it(self, *words: object) -> tuple[int, dict]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["library-builds", str(self.library), *map(str, words), "--json"])
        return code, json.loads(out.getvalue()) if out.getvalue() else {"error": err.getvalue()}

    def test_a_removed_method_an_unchanged_consumer_and_a_missing_build(self) -> None:
        code, result = self.run_it(self.root / "one", self.root / "two", self.root / "gone")
        self.assertEqual(code, 1)
        one, two, gone = result["builds"]
        self.assertEqual((one["status"], two["status"], gone["status"]), (lb.OK, lb.BROKEN, lb.NOT_CHECKED))
        self.assertEqual(two["classes"], {"bf.Drones": ["com.fs.starfarer.api.Ship.launch"]})
        self.assertEqual(two["through"], {"bf.legacyworld.LegacyWorld": "bf.Drones"})
        fleets, planets = "BridgeForge's fixers: bf.legacyfleets.LegacyFleets.createFleet", "BridgeForge's fixers: bf.legacyworld.LegacyWorld.addPlanet"
        self.assertEqual((two["consumers"][fleets], two["consumers"][planets]), (lb.OK, lb.BROKEN))
        self.assertEqual({*gone["consumers"].values()}, {lb.NOT_CHECKED})
        self.assertIn("not a starsector-core folder", gone["why"])
        self.assertEqual(self.run_it(self.root / "one")[0], 0)
        self.assertEqual(self.run_it(self.root / "one", self.root / "gone")[0], 3)

    def test_a_method_the_new_build_asks_for_is_a_break(self) -> None:
        code, result = self.run_it(self.root / "three")
        self.assertEqual((code, list(result["builds"][0]["classes"])), (1, ["bf.Ticker"]))
        self.assertIn("must implement", result["builds"][0]["classes"]["bf.Ticker"][0])

    def test_the_mods_and_projects_that_use_it(self) -> None:
        mods = self.root / "mods"
        sources = {"m/Low.java": "package m; public class Low { void f() { bf.legacyworld.LegacyWorld.addPlanet(null); } }", "n/Own.java": "package n; public class Own { void f() { bf.legacyfleets.LegacyFleets.createFleet(null); } }"}
        both = self.root / "both.jar"
        with zipfile.ZipFile(both, "w") as into:
            for name in ("lib", "one"):
                with zipfile.ZipFile(io.BytesIO(_built()[name])) as source:
                    for entry in source.namelist():
                        into.writestr(entry, source.read(entry))  # made above by this test
        out = made_there._javac(self.root / "mods-build", sources, both)
        for name, package in (("Low", "m"), ("Own", "n")):
            made_there._pack([out / package / f"{name}.class"], out, made_there._mod(mods / name / name, name.lower(), "jars/m.jar") / "jars/m.jar")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["library-users", str(self.library), str(mods), "--write", str(self.root), "--quiet"]), 0)
        users = self.root / "LIBRARY_USERS.json"
        code, result = self.run_it(self.root / "two", "--users", users)
        states = result["builds"][0]["consumers"]
        self.assertEqual((code, states.get("mods/Low"), states.get("mods/Own")), (1, lb.BROKEN, lb.OK), states)
        self.library.write_bytes(both.read_bytes())  # another library than the one the list was made for
        code, result = self.run_it(self.root / "two", "--users", users)
        self.assertEqual(code, 2)
        self.assertIn("not a LIBRARY_USERS.json of this very jar", result["error"])

    def test_a_project_whose_use_is_not_recorded_is_hit_by_any_break(self) -> None:
        from bridgeforge.suite_graph import REVENANTLIB, SPW, Edge

        with mock.patch("bridgeforge.suite_graph.EDGES", (Edge("x", REVENANTLIB, SPW, (), (), ()),)):
            self.assertEqual(self.run_it(self.root / "two")[1]["builds"][0]["consumers"][SPW], lb.BROKEN)
            self.assertEqual(self.run_it(self.root / "one")[1]["builds"][0]["consumers"][SPW], lb.OK)

    def test_without_a_folder_every_recorded_build_is_asked(self) -> None:
        for build, core in (("0.1-one", "one"), ("0.1-old", "two"), ("0.1-lost", "lost")):  # another build was installed over 0.1-old
            _write(self.root / f"bridgeforge-state/targets/{build}/build.json", json.dumps({"build": build, "core": str(self.root / core)}))
        with mock.patch("bridgeforge.paths.data_root", return_value=self.root):
            code, result = self.run_it()
        self.assertEqual({build["build"]: build["status"] for build in result["builds"]}, {"0.1-one": lb.OK, "0.1-old": lb.NOT_CHECKED, "0.1-lost": lb.NOT_CHECKED})
        self.assertEqual(code, 3)
        with mock.patch("bridgeforge.paths.data_root", return_value=self.root / "empty"):
            self.assertEqual(self.run_it()[0], 2)

    def test_a_break_is_followed_through_any_number_of_classes(self) -> None:
        uses = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"e"}, "e": set()}
        self.assertEqual(lb.closure(uses, {"c"}), {"c": None, "b": "c", "a": "c"})

    def test_what_a_person_reads(self) -> None:
        text = lb.render(lb.library_builds(self.library, [(None, self.root / "two"), ("0.1-lost", self.root / "lost")]))
        for line in ("0.1-two: BROKEN", "  bf.Drones: com.fs.starfarer.api.Ship.launch", "  and 1 class(es) of the library that use these", "0.1-lost: NOT CHECKED (", "No mod was looked at"):
            self.assertIn(line, text)


if __name__ == "__main__":
    unittest.main()
