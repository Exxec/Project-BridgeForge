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
from bridgeforge.revenantlib_contract import CONTRACT
from tests import test_library_users as made_there
from tests.support import javac_path, resolved_temp_dir, write_text as _write

# Each class of the game in the build the library was compiled for and in a later one; None: not there.
GAME: dict[str, tuple[str | None, str | None]] = {
    "Ship": ("interface Ship { void turn(); void launch(); }", "interface Ship { void turn(); }"),
    "Plugin": ("interface Plugin { void tick(); }", "interface Plugin { void tick(); void late(); }"),
    "Call": ("interface Call { void a(); }", "interface Call { void a(); void b(); }"),
    "Hull": ("class Hull { public void gone() { } public void stays() { } }", "class Hull { public void stays() { } }"),
    "Gone": ("class Gone { }", None),
}
# Each library class, and what the later build takes from it (None: it is fine).
LIBRARY: dict[str, tuple[str, str | None]] = {
    "Drones": ("{ public static void go(Ship s) { s.launch(); } }", "com.fs.starfarer.api.Ship.launch"),
    "Fine": ("{ public static void turn(Ship s) { s.turn(); } }", None),
    "Ticker": ("implements Plugin { public void tick() { } }", "must implement com.fs.starfarer.api.Plugin.late()V"),
    "Asks": ("{ boolean f(Object o) { return o instanceof Gone; } }", "com.fs.starfarer.api.Gone"),
    "Lambda": ("{ Call f() { return () -> { }; } }", "makes a lambda of com.fs.starfarer.api.Call"),
    "Uses": ("{ public static void go() { Drones.go(null); } }", "through bf.Drones"),
    "ByText": ("{ Object f() throws Exception { return Class.forName(\"bf.Drones\"); } }", "through bf.Drones"),
    "Heir": ("extends Drones { }", "through bf.Drones"),
    "Maker": ("{ Object f() { return (Own) () -> { }; } }", "makes a lambda of bf.Own"),
    "ByLambda": ("{ Object f() { return (Loaded) () -> { }; } }", "through bf.Loaded"),
    "Outer": ("{ public static class In { public static void go(Ship s) { s.launch(); } } }", "through bf.Outer$In"),
    "Base": ("extends Hull { }", None),
    "Half": ("implements Plugin { public void tick() { } }", None),
    "Getter": ("{ public static Drones get() { return null; } }", None),  # who then calls the Drones uses them itself
}
MODS: dict[str, tuple[str, str]] = {
    "Low": ("void f() { bf.Uses.go(); }", lb.BROKEN), "Good": ("void f() { bf.Fine.turn(null); }", lb.OK),
    "OnlyExtends": ("extends bf.Heir { }", lb.BROKEN), "Inherits": ("extends bf.Base { void f() { gone(); } }", lb.BROKEN), "StaysFine": ("extends bf.Base { void f() { stays(); } }", lb.OK),
    "OnObject": ("void f() { new bf.Base().gone(); }", lb.BROKEN), "Duty": ("extends bf.Half { }", lb.BROKEN), "Itself": ("void f(com.fs.starfarer.api.Ship s) { s.launch(); bf.Fine.turn(s); }", lb.OK),
}
PACKAGE = "package com.fs.starfarer.api; public "


def _source(name: str, body: str) -> str:
    kind = "abstract class" if name == "Half" else "class"
    return f"package bf; import com.fs.starfarer.api.*; public {kind} {name} {body}"


def _contract() -> dict[str, str]:
    """The library's part the fixers call, with the exact methods they write."""
    return {"bf/legacyfleets/LegacyFleets.java": "package bf.legacyfleets; import com.fs.starfarer.api.campaign.*; public class LegacyFleets { public static CampaignFleetAPI createFleet(String a, String b) { return null; } }",
            "bf/legacyworld/LegacyWorld.java": "package bf.legacyworld; import com.fs.starfarer.api.campaign.*; public class LegacyWorld {"
            " public static PlanetAPI addPlanet(LocationAPI l, SectorEntityToken t, String a, String b, float c, float d, float e, float f) { bf.Drones.go(null); return null; }"
            " public static SectorEntityToken addOrbitalStation(LocationAPI l, SectorEntityToken t, float c, float d, float e, String a, String b) { return null; } }"}


@functools.cache
def _built() -> dict[str, bytes]:
    """Two builds of a game, a library with and without the fixers' calls, and the mods: five javac runs for all of the tests."""
    campaign = {f"com/fs/starfarer/api/campaign/{name}.java": f"package com.fs.starfarer.api.campaign; public interface {name} {{ }}" for name in ("CampaignFleetAPI", "LocationAPI", "SectorEntityToken", "PlanetAPI")}
    library = {f"bf/{name}.java": _source(name, body) for name, (body, _what) in LIBRARY.items()} | {"bf/Own.java": "package bf; public interface Own extends com.fs.starfarer.api.Call { }",
               "bf/Loaded.java": "package bf; public interface Loaded { void x(); default void y(com.fs.starfarer.api.Ship s) { s.launch(); } }"}
    with resolved_temp_dir() as root:
        for index, build in enumerate(("old", "new")):
            out = made_there._javac(root / build, campaign | {f"com/fs/starfarer/api/{name}.java": PACKAGE + str(bodies[index]) for name, bodies in GAME.items() if bodies[index]})
            made_there._pack(list(out.rglob("*.class")), out, root / f"{build}.jar")
        for name, sources in (("lib", library), ("revenant", library | _contract())):
            out = made_there._javac(root / f"{name}-build", sources, root / "old.jar")
            made_there._pack(list(out.rglob("*.class")), out, root / f"{name}.jar")
        both = root / "both.jar"
        with zipfile.ZipFile(both, "w") as into:
            for name in ("lib", "old"):
                with zipfile.ZipFile(root / f"{name}.jar") as source:
                    for entry in source.namelist():
                        into.writestr(entry, source.read(entry))  # made above
        out = made_there._javac(root / "mods-build", {f"m/{name}.java": made_there._source(name, body) for name, (body, _state) in MODS.items()}, both)
        for name in MODS:
            made_there._pack([out / f"m/{name}.class"], out, root / f"mod-{name}.jar")
        return {path.stem: path.read_bytes() for path in root.glob("*.jar")}


@unittest.skipIf(javac_path() is None, "no javac")
class LibraryBuildsTests(unittest.TestCase):
    def setUp(self) -> None:
        held = resolved_temp_dir()
        self.root = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        core_index.cache_clear()
        self.addCleanup(core_index.cache_clear)
        self.library = self.root / "lib.jar"
        self.library.write_bytes(_built()["lib"])
        for name in ("old", "new"):
            self.core(name, _built()[name])
        self.enterContext(mock.patch("bridgeforge.targets.core_build", self.build_of))

    def core(self, name: str, jar: bytes) -> Path:
        (self.root / name).mkdir(exist_ok=True)
        (self.root / name / "starfarer.api.jar").write_bytes(jar)
        return self.root / name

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

    def states(self, build: dict) -> dict[str, str]:
        return {name.rpartition("/")[2]: one["state"] for name, one in build["consumers"].items()}

    def users(self, **changed: object) -> Path:
        """What `library-users` says of the mods."""
        for name in MODS:
            folder = made_there._mod(self.root / "mods" / name / name, name.lower(), "jars/m.jar")
            (folder / "jars").mkdir(exist_ok=True)
            (folder / "jars/m.jar").write_bytes(_built()[f"mod-{name}"])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["library-users", str(self.library), str(self.root / "mods"), "--write", str(self.root), "--quiet"]), 0)
        file = self.root / "LIBRARY_USERS.json"
        if changed:
            _write(file, json.dumps(json.loads(file.read_text(encoding="utf-8")) | changed))
        return file

    def test_a_removed_method_an_unchanged_consumer_and_a_missing_build(self) -> None:
        self.library.write_bytes(_built()["revenant"])
        code, result = self.run_it(self.root / "old", self.root / "new", self.root / "gone")
        self.assertEqual(code, 1)
        old, new, gone = result["builds"]
        self.assertEqual((old["status"], new["status"], gone["status"]), (lb.OK, lb.BROKEN, lb.NOT_CHECKED))
        fleets, planets = "BridgeForge's fixers: bf.legacyfleets.LegacyFleets.createFleet", "BridgeForge's fixers: bf.legacyworld.LegacyWorld.addPlanet"
        self.assertEqual({one["state"] for one in old["consumers"].values()}, {lb.OK})
        self.assertEqual((new["consumers"][fleets]["state"], new["consumers"][planets]["state"]), (lb.OK, lb.BROKEN))
        self.assertEqual({one["state"] for one in gone["consumers"].values()}, {lb.NOT_CHECKED})
        self.assertIn("not a starsector-core folder", gone["why"])
        self.assertEqual(self.run_it(self.root / "old")[0], 0)
        self.assertEqual(self.run_it(self.root / "old", self.root / "gone")[0], 3)

    def test_every_way_a_class_of_the_library_is_hit(self) -> None:
        old, new = self.run_it(self.root / "old", self.root / "new")[1]["builds"]
        self.assertEqual((old["classes"], old["through"], old["consumers"]), ({}, {}, {}))  # not RevenantLib: no fixer calls it
        for name, (_body, expected) in LIBRARY.items():
            with self.subTest(name):
                said = [f"through {new['through'][f'bf.{name}']}"] if f"bf.{name}" in new["through"] else new["classes"].get(f"bf.{name}", [])
                self.assertEqual(len(said), 1 if expected else 0, said)
                if expected:
                    self.assertTrue(said[0].startswith(expected), said)

    def test_the_mods_that_use_it_also_through_what_they_inherit(self) -> None:
        users = self.users()
        code, result = self.run_it(self.root / "old", self.root / "new", "--users", users)
        old, new = result["builds"]
        self.assertEqual(code, 1)
        self.assertEqual(set(self.states(old).values()), {lb.OK})
        self.assertEqual(self.states(new), {name: state for name, (_body, state) in MODS.items()})
        self.assertEqual(next(one["why"] for name, one in new["consumers"].items() if name.endswith("/OnObject")), "m.OnObject: bf.Base.gone inherited from com.fs.starfarer.api.Hull")

    def test_what_library_users_could_not_judge_is_not_fine(self) -> None:
        whole = json.loads(self.users().read_text(encoding="utf-8"))
        rows = {row["mod"]: row for row in whole["users"]}
        good, fine = (next(name for name in rows if name.endswith(end)) for end in ("/Good", "/StaysFine"))
        for change, name, state, code in (
                ({"users": [{**rows[good], "missing": {"bf.Fine.lost()": ["x"]}}]}, good, lb.BROKEN, 1), ({"users": [{**rows[good], "unread": ["jars/m.jar: not there"]}]}, good, lb.NOT_CHECKED, 3),
                ({"users": [{**rows[good], "folder": str(self.root / "moved")}]}, good, lb.NOT_CHECKED, 3), ({"users": [rows[good]], "unread": {"Other": ["no"]}}, "Other", lb.NOT_CHECKED, 3),
                ({"users": [{**rows[good], "missing": {"bf.Fine.lost()": ["x"]}}], "depend_on_a_user": {"Third": ["Second"], "Second": [good]}}, "Third", lb.BROKEN, 1),
                ({"users": [{**rows[good], "unread": ["x"]}, rows[fine]], "depend_on_a_user": {"Next": [fine, good]}}, "Next", lb.NOT_CHECKED, 3)):
            with self.subTest(change):
                got, result = self.run_it(self.root / "old", "--users", self.users(**change))
                self.assertEqual((result["builds"][0]["consumers"][name]["state"], got), (state, code))
        chained = {**rows[good], "classes": {"bf.Fine": ["x"]}, "members": {"bf.Drones.go(Ship)": ["a loose script"]}}
        self.assertEqual(self.run_it(self.root / "new", "--users", self.users(users=[chained]))[1]["builds"][0]["consumers"][good]["state"], lb.BROKEN)

    def test_a_mod_changed_since_the_list_was_made_is_not_fine(self) -> None:
        file = self.users()
        whole = json.loads(file.read_text(encoding="utf-8"))
        good = next(row for row in whole["users"] if row["mod"].endswith("/Good"))
        _write(file, json.dumps(whole | {"users": [good]}))
        self.assertEqual(self.run_it(self.root / "old", "--users", file)[0], 0)
        (Path(good["folder"]) / "jars/m.jar").write_bytes(b"another jar")
        code, result = self.run_it(self.root / "old", "--users", file)
        self.assertEqual((code, result["builds"][0]["consumers"][good["mod"]]["state"]), (3, lb.NOT_CHECKED))

    def test_a_list_for_another_library_or_a_damaged_one_is_refused(self) -> None:
        file = self.users()
        whole = file.read_text(encoding="utf-8")
        for text in ("[1]", "{}", "{", json.dumps(json.loads(whole) | {"mode": "X"}), json.dumps(json.loads(whole) | {"users": [{"mod": "x"}]}), json.dumps(json.loads(whole) | {"unread": []})):
            _write(file, text)
            self.assertEqual(self.run_it(self.root / "old", "--users", file)[0], 2, text[:40])
        _write(file, whole)
        self.library.write_bytes(_built()["revenant"])
        self.assertIn("not a LIBRARY_USERS.json of this very jar", self.run_it(self.root / "old", "--users", file)[1]["error"])

    def altered(self, jar: bytes, **changed: bytes | None) -> bytes:
        """`jar` with some entries replaced, added or (None) left out; `__` stands for `/`."""
        out = io.BytesIO()
        new = {name.replace("__", "/") + ".class": data for name, data in changed.items()}
        with zipfile.ZipFile(io.BytesIO(jar)) as source, zipfile.ZipFile(out, "w") as into:
            for entry in source.namelist():
                if entry not in new:
                    into.writestr(entry, source.read(entry))
            for entry, data in new.items():
                if data is not None:
                    into.writestr(entry, data)
        return out.getvalue()

    def entry(self, jar: str, name: str) -> bytes:
        with zipfile.ZipFile(io.BytesIO(_built()[jar])) as source:
            return source.read(name)

    def test_what_cannot_be_read_whole_is_not_fine(self) -> None:
        self.library.write_bytes(self.altered(_built()["lib"], bf__Drones=self.entry("lib", "bf/Drones.class")[:60]))
        code, result = self.run_it(self.root / "new")
        self.assertEqual(code, 2)
        self.assertIn("bf/Drones", result["error"])
        whole = _built()["lib"]
        with zipfile.ZipFile(io.BytesIO(whole)) as source:
            at = source.getinfo("bf/Fine.class").header_offset + 60
        self.library.write_bytes(whole[:at] + bytes([whole[at] ^ 255]) + whole[at + 1:])
        code, result = self.run_it(self.root / "new")
        self.assertEqual((code, "cannot be read whole" in result["error"], "Fine" in result["error"]), (2, True, True))
        self.library.write_bytes(self.altered(b"PK\x05\x06" + bytes(18)))
        self.assertEqual(self.run_it(self.root / "new")[0], 2)
        self.library.write_bytes(_built()["lib"])
        self.core("half", self.altered(_built()["old"], com__fs__starfarer__api__Hull=self.entry("old", "com/fs/starfarer/api/Hull.class")[:60]))
        self.core("empty", self.altered(b"PK\x05\x06" + bytes(18)))
        for name, why in (("half", "com/fs/starfarer/api/Hull first"), ("empty", "no class of the game")):
            code, result = self.run_it(self.root / name)
            self.assertEqual((code, result["builds"][0]["status"]), (3, lb.NOT_CHECKED))
            self.assertIn(why, result["builds"][0]["why"])

    def test_a_fixer_call_the_library_does_not_offer_is_broken(self) -> None:
        self.library.write_bytes(self.altered(_built()["revenant"], bf__legacyworld__LegacyWorld=None))
        code, result = self.run_it(self.root / "old")
        self.assertEqual((code, [one["state"] for one in result["builds"][0]["consumers"].values()]), (1, [lb.OK, lb.BROKEN, lb.BROKEN]))
        self.assertEqual(len(CONTRACT), 3)

    def test_the_build_has_a_class_of_the_library_itself(self) -> None:
        self.core("own", self.altered(_built()["old"], bf__Fine=self.entry("lib", "bf/Fine.class")))
        result = self.run_it(self.root / "own")[1]["builds"][0]
        self.assertEqual(result["classes"], {"bf.Fine": ["the game has a class of this name and takes its own"]})

    def test_a_project_whose_use_is_not_recorded_is_hit_by_any_break(self) -> None:
        from bridgeforge.suite_graph import BRIDGEFORGE, REVENANTLIB, SPW, Edge

        self.library.write_bytes(_built()["revenant"])
        with mock.patch("bridgeforge.suite_graph.EDGES", (Edge("x", REVENANTLIB, SPW, (), (), ()), Edge("y", REVENANTLIB, BRIDGEFORGE, (), (), ()))):
            old, new = self.run_it(self.root / "old", self.root / "new")[1]["builds"]
        self.assertEqual((old["consumers"][SPW]["state"], new["consumers"][SPW]["state"]), (lb.OK, lb.BROKEN))
        self.assertNotIn(BRIDGEFORGE, new["consumers"])  # its calls are named one by one

    def test_without_a_folder_every_recorded_build_is_asked(self) -> None:
        state = self.root / "bridgeforge-state/targets"
        good = {"build": "0.1-old", "core": str(self.root / "old")}
        self.core("other", _built()["old"])
        records = {"0.1-old": good, "0.1-was": {"build": "0.1-was", "core": str(self.root / "new")}, "0.1-lost": {"build": "0.1-lost", "core": str(self.root / "lost")},
                   "0.1-other": {"build": "0.1-other", "core": str(self.root / "other"), "core_fingerprint": {"starfarer.api.jar": "x"}}, "0.1-null": None, "0.1-list": []}
        for build, record in records.items():
            _write(state / build / "build.json", json.dumps(record))
        _write(state / "0.1-cut/build.json", '{"build": ')
        with mock.patch("bridgeforge.paths.data_root", return_value=self.root):
            code, result = self.run_it()
        self.assertEqual({build["build"]: build["status"] for build in result["builds"]}, {**dict.fromkeys([*records, "0.1-cut"], lb.NOT_CHECKED), "0.1-old": lb.OK})
        self.assertEqual(code, 3)
        with mock.patch("bridgeforge.paths.data_root", return_value=self.root / "nothing"):
            self.assertEqual(self.run_it()[0], 2)

    def test_a_break_is_followed_through_any_number_of_classes(self) -> None:
        uses = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"e"}, "e": set()}
        self.assertEqual(lb.closure(uses, {"c"}), {"c": None, "b": "c", "a": "c"})

    def test_what_a_person_reads(self) -> None:
        folder = made_there._mod(self.root / "lib!mod", "thelib", "jars/li!b.jar", modPlugin="bf.Uses")
        (folder / "jars").mkdir()
        (folder / "jars/li!b.jar").write_bytes(_built()["lib"])
        users = json.loads(self.users().read_text(encoding="utf-8"))
        text = lb.render(lb.library_builds(folder, [self.root / "new", {"build": "0.1-lost", "core": str(self.root / "lost")}], users))
        for line in ("0.1-new: BROKEN", "  bf.Drones: com.fs.starfarer.api.Ship.launch", "its own mod plugin among them", "0.1-lost: NOT CHECKED (", "  BROKEN: mods/Low (uses bf.Uses)", "  OK: mods/Good"):
            self.assertIn(line, text)
        self.assertNotIn("No mod was looked at", text)
        self.assertIn("No mod was looked at", lb.render(lb.library_builds(self.library, [self.root / "old"])))


if __name__ == "__main__":
    unittest.main()
