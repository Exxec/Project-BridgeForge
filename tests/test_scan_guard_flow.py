"""The forms in which mods ask for a library, or only look as if they did, and check what a lookup found (106.3, third review, 2027-01-01)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.models import ScanResult, TargetProfile
from bridgeforge.scan import scan_null_checks
from bridgeforge.scan.scan_libraries import _scan_undeclared_library_dependency
from bridgeforge.scan.scan_null_checks import lookup_null_guarded
from bridgeforge.standing_acceptance import accepts
from tests.support import resolved_temp_dir, write_text as _write

CASES = json.loads((Path(__file__).parent / "fixtures" / "library_checks.json").read_text(encoding="utf-8"))
UNDECLARED = "undeclared-library-dependency"


def _decided(files: dict[str, str], library: str) -> str:
    """What happens without a person: `accepted` (optional, or the owner's rule for safely checked libraries), `declared` or `read`."""
    with resolved_temp_dir() as root:
        _write(root / "mod_info.json", '{"id": "tm", "name": "T", "version": "1", "gameVersion": "0.98a-RC10"}')
        for name, text in files.items():
            _write(root / name, text)
        result = ScanResult(input_path=root, target=TargetProfile())
        _scan_undeclared_library_dependency(root, result)
    (finding,) = [one for one in result.findings if f"library:{library}" in one.evidence]
    if finding.id != UNDECLARED or accepts(finding):
        return "accepted"
    return "read" if "guard:present" in finding.evidence and "required:throws-without" not in finding.evidence else "declared"


class LibraryCheckTests(unittest.TestCase):
    """Each case names the one decision that would do harm: a library that is needed taken for optional, or an optional one made required."""

    def test_no_form_is_decided_the_harmful_way(self) -> None:
        for name, case in CASES.items():
            with self.subTest(name):
                self.assertNotEqual(_decided(case["files"], case["library"]), case["never"])

    def test_both_directions_are_covered(self) -> None:
        directions = [case["never"] for case in CASES.values()]
        self.assertGreater(min(directions.count("accepted"), directions.count("declared")), 40)


class WhoReadsItTests(unittest.TestCase):
    PLUGIN = ("package p;\nimport org.dark.shaders.util.ShaderLib;\npublic class P extends BaseModPlugin { public void onApplicationLoad() {"
              ' if (Global.getSettings().getModManager().isModEnabled("shaderLib")) ShaderLib.init(); } }\n')

    def test_a_script_the_game_compiles_itself_goes_to_a_person_though_it_checks(self) -> None:
        # RC8-125: Janino looks up every class a loose script names, so the check never runs without the library.
        self.assertEqual({folder: _decided({f"{folder}/p/P.java": self.PLUGIN}, "GraphicsLib") for folder in ("src", "data")}, {"src": "accepted", "data": "read"})

    def test_a_file_that_only_has_the_word_in_a_name_uses_nothing(self) -> None:
        # Pearson Exotronics' PSE_WorldGen: a parameter `useNexerelinTariffs`, and nothing of Nexerelin.
        plugin = self.PLUGIN.replace("org.dark.shaders.util.ShaderLib", "exerelin.campaign.SectorManager").replace("ShaderLib.init", "SectorManager.x").replace("shaderLib", "nexerelin")
        world = 'package p;\npublic class World { void tidy(boolean useNexerelinTariffs) { if (useNexerelinTariffs) set("console_nexerelin", data.scripts.exerelin.Own.x()); } }\n'
        self.assertEqual(_decided({"src/p/P.java": plugin, "src/p/World.java": world}, "Nexerelin"), "accepted")

    def test_a_probe_that_leaves_in_its_catch_checks_what_follows(self) -> None:
        probe = 'try { Class.forName("org.dark.shaders.util.ShaderLib"); } catch (ClassNotFoundException e) { return; } ShaderLib.init();'
        self.assertEqual(_decided({"src/p/P.java": self.PLUGIN.replace('if (Global.getSettings().getModManager().isModEnabled("shaderLib")) ShaderLib.init();', probe)}, "GraphicsLib"), "accepted")

    def test_a_condition_too_deep_to_read_says_nothing(self) -> None:
        self.assertEqual(_decided({"src/p/P.java": self.PLUGIN.replace("if (", "if (" + "!" * 3000)}, "GraphicsLib"), "read")

    def test_an_import_on_the_line_of_the_package_is_read(self) -> None:
        one_line = self.PLUGIN.replace("\n", " ")
        self.assertEqual(_decided({"src/p/P.java": one_line}, "GraphicsLib"), "accepted")
        self.assertEqual(_decided({"src/p/P.java": one_line.replace('if (Global.getSettings().getModManager().isModEnabled("shaderLib")) ', "")}, "GraphicsLib"), "declared")


ASKS = 'sector.getEntityById("qq")'
LOOK = f"SectorEntityToken t = {ASKS};"
CHECKED = {
    "and": f"void a() {{ {LOOK} if (t != null && t.x()) t.b(); }}",
    "nested": f"void a() {{ {LOOK} if (t != null) {{ if (t.x()) {{ t.b(); }} }} }}",
    "leaves after a line": f"void a() {{ {LOOK} if (t == null) {{ log(); return; }} t.b(); }}",
    "null first": f"void a() {{ {LOOK} if (null == t) return; t.b(); }}",
    "or, and leaves": f"void a() {{ {LOOK} if (x == null || t == null) return; t.b(); }}",
    "else leaves": f"void a() {{ {LOOK} if (t != null) {{ t.b(); }} else {{ return; }} t.c(); }}",
    "a stored answer": f"void a() {{ {LOOK} boolean ok = t != null; if (ok) t.b(); }}",
    "a choice": f"void a() {{ {LOOK} float x = t == null ? 0 : t.b(); }}",
    "continue": f"void a() {{ for (String s : l) {{ {LOOK} if (t == null) continue; t.b(); }} }}",
    "until it is there": f"void a() {{ {LOOK} while (t == null) {{ t = other(); }} t.b(); }}",
    "another one instead": f"void a() {{ {LOOK} if (t == null) t = other(); t.b(); }}",
    "made instead": f"void a() {{ {LOOK} if (t == null) {{ t = make(); }} t.b(); }}",
    "made by its name": f'void a() {{ if ({ASKS} == null) {{ system.addCustomEntity("qq"); }} {ASKS}.b(); }}',
    "a choice put back": f"void a() {{ {LOOK} t = t == null ? other() : t; t.b(); }}",
    "what comes of it": f"void a() {{ {LOOK} Star s = t == null ? null : t.star(); if (s == null) return; t.b(); }}",
    "what comes of it, the other way": f"void a() {{ {LOOK} Star s = t != null ? t.star() : null; if (s != null) t.b(); }}",
    "Objects": f"void a() {{ {LOOK} if (Objects.nonNull(t)) t.b(); }}",
    "Objects, the other way": f"void a() {{ {LOOK} if (Objects.isNull(t)) return; t.b(); }}",
    "a field": f"SectorEntityToken t; void i() {{ t = {ASKS}; }} void a() {{ if (t != null) t.b(); }}",
    "declared before": f"void a() {{ SectorEntityToken t = null; t = {ASKS}; if (t == null) return; t.b(); }}",
    "a cast": f"void a() {{ PlanetAPI t = (PlanetAPI) {ASKS}; if (t == null) return; t.b(); }}",
    "a method that answers": f"boolean missing() {{ return {ASKS} == null; }} void a() {{ if (missing()) return; {ASKS}.b(); }}",
    "a static method that answers": f"static boolean has() {{ {LOOK} return t != null; }} void a() {{ if (!has()) return; {ASKS}.b(); }}",
    "an else if": f"void a() {{ {LOOK} if (x) log(); else if (t != null) t.b(); }}",
    "not null, negated": f"void a() {{ {LOOK} if (!(t == null)) t.b(); }}",
    "a lambda": f"void a() {{ {LOOK} if (t != null) l.add(() -> t.b()); }}",
    "an instance of something": f"void a() {{ {LOOK} if (t instanceof PlanetAPI) {{ ((PlanetAPI) t).b(); t.c(); }} }}",
    "no instance of it": f"void a() {{ {LOOK} if (!(t instanceof PlanetAPI)) return; t.b(); }}",
    "a field of this": f"SectorEntityToken t; void a() {{ this.t = {ASKS}; if (this.t != null) this.t.b(); }}",
    "another name, checked": f"void a() {{ {LOOK} PlanetAPI u = (PlanetAPI) t; if (u != null) u.b(); }}",
    "handed to a call, in parentheses": f"void a() {{ {LOOK} if (t != null) t.x(); log(t).b(); }}",
    "a brace in a string": f'void a() {{ {LOOK} if (t != null) {{ log("}}"); t.b(); }} }}',
    "a semicolon in a string": f'void a() {{ if ({ASKS} != null) log("a;", {ASKS}.b()); }}',
}
UNCHECKED = {
    "or": f"void a() {{ {LOOK} if (t != null || x) t.b(); }}",
    "leaves only sometimes": f"void a() {{ {LOOK} if (t == null && x) return; t.b(); }}",
    "used where it is null": f"void a() {{ {LOOK} if (t == null && t.x()) log(); }}",
    "something else set": f"void a() {{ {LOOK} if (t == null) {{ x = 1; }} t.b(); }}",
    "something else made": f"void a() {{ {LOOK} if (t == null) {{ log(new Foo()); }} t.b(); }}",
    "only logged": f'void a() {{ {LOOK} if (t == null) {{ logger.info("x"); count++; addLog("missing"); }} t.b(); }}',
    "a word that begins with new": f"void a() {{ if ({ASKS} == null) {{ newsletter(); }} {ASKS}.b(); }}",
    "an answer nobody asks for": f"void a() {{ {LOOK} boolean ok = t != null; t.b(); }}",
    "the else of it": f"void a() {{ {LOOK} if (t != null) {{ }} else {{ t.b(); }} }}",
    "leaves an inner loop": f"void a() {{ {LOOK} if (t == null) {{ for (;;) {{ break; }} }} t.b(); }}",
    "the answer turned round": f"boolean missing() {{ return {ASKS} == null; }} void a() {{ if (missing()) {ASKS}.b(); }}",
    "asked for another line": f"boolean has() {{ return {ASKS} != null; }} void a() {{ if (has()) {{ log(); }} {ASKS}.b(); }}",
    "the next statement": f"void a() {{ {LOOK} if (t != null) log(); t.b(); }}",
    "null, negated": f"void a() {{ {LOOK} if (!(t != null)) t.b(); }}",
    "a way out in a string": f'void a() {{ {LOOK} if (t == null) {{ log("return"); }} t.b(); }}',
    "what comes of something else": f"void a() {{ {LOOK} Star s = u == null ? null : t.star(); if (s == null) return; t.b(); }}",
    "what comes of it is there when it is not": f"void a() {{ {LOOK} Star s = t == null ? other() : t.star(); if (s == null) return; t.b(); }}",
    "no check": f"void a() {{ {LOOK} t.b(); }}",
    "used through a cast": f"void a() {{ {LOOK} if (t != null) t.x(); ((PlanetAPI) t).getSpec(); }}",
    "in parentheses": f"void a() {{ {LOOK} if (t != null) log(); (t).b(); }}",
    "a method of it": f"void a() {{ {LOOK} if (t != null) log(); run(t::b); }}",
    "under another name": f"void a() {{ {LOOK} if (t != null) log(); PlanetAPI u = (PlanetAPI) t; u.b(); }}",
    "a call that makes something else": f"void a() {{ {LOOK} if (t == null) {{ initLogging(); }} t.b(); }}",
    "set to another and used there": f"void a() {{ {LOOK} if (t == null) {{ t = other(); t.b(); }} }}",
}


class NullCheckTests(unittest.TestCase):
    def test_every_use_of_a_lookup_must_stand_behind_its_check(self) -> None:
        for checked, cases in ((True, CHECKED), (False, UNCHECKED)):
            for name, body in cases.items():
                with self.subTest(name):
                    text = f"package p;\npublic class L {{ {body} }}"
                    places = [at for at in range(len(text)) if text.startswith("getEntityById", at)]
                    self.assertEqual(all(lookup_null_guarded(text, "getEntityById", "qq", at) for at in places), checked)

    def test_hundreds_of_lookups_of_one_name_are_answered_at_once(self) -> None:
        text = "class L { void a() { " + "\n".join(f"Token t{at} = {ASKS}; if (t{at} != null) t{at}.b();" for at in range(60)) + " } }"
        places = [at for at in range(len(text)) if text.startswith("getEntityById", at)]
        with mock.patch("bridgeforge.scan.scan_null_checks._checks", wraps=scan_null_checks._checks) as read:
            self.assertEqual([lookup_null_guarded(text, "getEntityById", "qq", at) for at in places], [True] * 60)
        self.assertEqual(read.call_count, 1)

    def test_what_says_nothing_of_a_lookup_is_not_read_for_it(self) -> None:
        # Two hundred different lookups in one generator took 28 s: each one read the whole method through.
        text = "class L { void a() { boolean big = true; " + " ".join(f'Token t{at} = sector.getEntityById("q{at}"); if (t{at} != null && big) t{at}.b();' for at in range(30)) + " } }"
        with mock.patch("bridgeforge.scan.scan_null_checks._Lookup", wraps=scan_null_checks._Lookup) as read:
            self.assertEqual([lookup_null_guarded(text, "getEntityById", f"q{at}", text.index(f'getEntityById("q{at}")')) for at in range(30)], [True] * 30)
        self.assertLess(max(len(call.args[0]) for call in read.call_args_list), 250)

    def test_without_a_place_any_comparison_in_the_file_counts(self) -> None:
        for text, found in ((f"class L {{ {LOOK} x(t != null); }}", True), (f"class L {{ x({ASKS} == null); }}", True), (f"class L {{ {LOOK} t.b(); }}", False)):
            self.assertEqual(lookup_null_guarded(text, "getEntityById", "qq"), found)


if __name__ == "__main__":
    unittest.main()
