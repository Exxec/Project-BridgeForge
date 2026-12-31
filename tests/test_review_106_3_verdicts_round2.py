"""ROADMAP-3 106.3, area 7, the second review (2026-12-29): what the first round reported falsely, or did not see."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from bridgeforge.api_diff import diff_api_jars
from bridgeforge.linkage import missing_interface_methods, reference_text, unresolved_references
from bridgeforge.linkage_fit import class_closed
from bridgeforge.target_delta import changed_api
from bridgeforge.target_impact import _linkage_line, _obf_relink_ready, mod_impact
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_jar_linkage import _compile, _jar
from tests.test_review_106_3_verdicts import _NeedsJavac

_DIR = "com/fs/starfarer/api/"
_PKG = "package com.fs.starfarer.api; "


def _api(**classes: str) -> dict[str, str]:
    return {f"{_DIR}{name}.java": _PKG + text for name, text in classes.items()}


def _mod(**classes: str) -> dict[str, str]:
    return {f"mod/{name}.java": "package mod; import com.fs.starfarer.api.*; " + text for name, text in classes.items()}


class _Cores(_NeedsJavac):
    def build(self, root: Path, old: dict[str, str], new: dict[str, str], mod: dict[str, str], bundled: bool = False) -> tuple[Path, Path, Path]:
        """(old core, new core, mod jar): the mod compiled against the old API, with its own copy of it when `bundled`."""
        built = _compile(self.javac, root / "a", old)
        _jar(built, root / "old" / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "b", new), root / "new" / "starfarer.api.jar")
        jar = root / "mod" / "jars" / "m.jar"
        _jar(_compile(self.javac, root / "c", {**mod, **old} if bundled else mod, classpath=None if bundled else built), jar)
        _write(root / "mod" / "mod_info.json", '{"id": "m", "version": "1", "jars": ["jars/m.jar"]}')
        return root / "old", root / "new", jar

    def texts(self, jar: Path, core: Path) -> dict[str, list[str]]:
        """{class: ["kind text", ...]} of the unresolved references."""
        return {entry.partition("!")[2].removesuffix(".class"): [f"{p['kind']} {reference_text(p, descriptor=False)}" for p in problems]
                for entry, problems in unresolved_references([jar], core).items()}


class BundledLeftoverTests(_Cores):
    """Finding 1: Salvage Everything bundles an older API; 29 problems were named in nested classes that never load."""

    OLD = _api(Tool="public class Tool { public static void gone() {} }", Hook="public interface Hook { void x(); }",
               Base="public class Base implements Hook { public void x() { Tool.gone(); }\n"
                    "  Runnable r = new Runnable() { public void run() { Tool.gone(); } };\n"
                    "  public static class Only implements Hook { public void x() { Tool.gone(); new Deep(); } }\n"
                    "  public static class Deep { Deep() { Tool.gone(); } } }")
    NEW = _api(Tool="public class Tool { }", Hook="public interface Hook { void x(); void y(); }",
               Base="public class Base implements Hook { public void x() {} public void y() {} }")

    def test_a_nested_leftover_of_a_copied_game_class_is_judged_only_when_used(self) -> None:
        for call, expected in (("new Base();", []), ("new Base.Only();", [_DIR + "Base$Deep", _DIR + "Base$Only"])):
            with resolved_temp_dir() as root:
                _old, new, jar = self.build(root, self.OLD, self.NEW, _mod(Mine=f"public class Mine {{ void go() {{ {call} }} }}"), bundled=True)
                self.assertEqual(sorted(self.texts(jar, new)), expected, call)
                self.assertEqual(list(missing_interface_methods([jar], new)), [f"m.jar!{_DIR}Base$Only.class"] if expected else [], call)

    def test_a_leftover_the_mod_extends_is_judged(self) -> None:
        with resolved_temp_dir() as root:
            _old, new, jar = self.build(root, self.OLD, self.NEW, _mod(Mine="public class Mine extends Base.Only { }"), bundled=True)
            self.assertIn(_DIR + "Base$Only", self.texts(jar, new))

    def test_a_nested_class_of_the_mods_own_in_a_game_package_is_judged(self) -> None:
        own = {f"{_DIR}Own.java": _PKG + "public class Own { static class In { void go() { Tool.gone(); } } }"}
        with resolved_temp_dir() as root:
            _old, new, jar = self.build(root, self.OLD, self.NEW, own)
            self.assertEqual(self.texts(jar, new), {_DIR + "Own$In": ["method com.fs.starfarer.api.Tool.gone"]})


class ClassFitTests(_Cores):
    """Finding 2: what the JVM refuses about a class, a final member and an abstract class (each run on JDK 25)."""

    OLD = _api(Shut="public class Shut { public static void all() {} public int f; }", Face="public class Face { }",
               Wide="public interface Wide { }", Last="public class Last { }", Part="public class Part { public Part() {} }",
               Meth="public class Meth { public void end() {} public void open() {} public static void st() {} }",
               Fix="public class Fix { public int f; public static int s; public int kept; }", Kept="public class Kept { protected Kept() {} }")
    NEW = _api(Shut="class Shut { public static void all() {} public int f; }", Face="public interface Face { }",
               Wide="public class Wide { }", Last="public final class Last { }", Part="public abstract class Part { public Part() {} }",
               Meth="public class Meth { public final void end() {} public void open() {} public static final void st() {} }",
               Fix="public class Fix { public final int f = 1; public static final int s = 2; public int kept; }",
               Kept="public abstract class Kept { protected Kept() {} }")
    MOD = _mod(Call="public class Call { void go() { Shut.all(); } }", Is="public class Is { boolean go(Object o) { return o instanceof Shut; } }",
               Lit="public class Lit { Object go() { return Shut.class; } }", LitArray="public class LitArray { Object go() { return Shut[].class; } }",
               One="public class One { Object go() { return new Shut[1]; } }", Two="public class Two { Object go() { return new Shut[2][3]; } }",
               ExtShut="public class ExtShut extends Shut { }", ExtFace="public class ExtFace extends Face { }", Impl="public class Impl implements Wide { }",
               ExtLast="public class ExtLast extends Last { }", Make="public class Make { Object go() { return new Part(); } }",
               ExtPart="public class ExtPart extends Part { }", Over="public class Over extends Meth { public void end() {} public void open() {} }",
               Between="public class Between extends Meth { }", Below="public class Below extends Between { public void end() {} }",
               Hides="public class Hides extends Meth { private void end(int x) {} public static void st() {} }",
               Write="public class Write { void go(Fix x) { x.f = 1; Fix.s = 2; x.kept = 3; } }",
               Read="public class Read { int go(Fix x) { return x.f + Fix.s; } Object o() { return new Object().toString(); } }",
               ExtKept="public class ExtKept extends Kept { }")

    def test_each_break_is_named_and_the_legal_uses_are_not(self) -> None:
        mod = {k: v for k, v in self.MOD.items() if k != "mod/Hides.java"}
        with resolved_temp_dir() as root:
            old, new, jar = self.build(root, self.OLD, self.NEW, mod)
            before, after = self.texts(jar, old), self.texts(jar, new)
        api = "com.fs.starfarer.api."
        shut = "[a class open only to its own package in the game]"
        self.assertEqual(before, {})
        self.assertEqual({name.removeprefix("mod/"): found for name, found in after.items()}, {
            "Call": [f"method {api}Shut.all {shut}"], "Is": [f"class {api}Shut {shut}"], **{name: [f"class {api}Shut {shut}"] for name in ("Lit", "LitArray", "One", "Two")},
            "ExtShut": [f"method {api}Shut.<init> {shut}", f"supertype {api}Shut {shut}"],
            "ExtFace": [f"method {api}Face.<init>", f"supertype {api}Face [an interface in the game, extended as a class here]"],
            "Impl": [f"supertype {api}Wide [a class in the game, implemented as an interface here]"],
            "ExtLast": [f"supertype {api}Last [final in the game, extended here]"],
            "Make": [f"class {api}Part [abstract in the game, created with new here]"],
            "Over": [f"method {api}Meth.end [final in the game, overridden here]"],
            "Below": [f"method {api}Meth.end [final in the game, overridden here]"],
            "Write": [f"field {api}Fix.f [final in the game, written here]", f"field {api}Fix.s [final in the game, written here]"]})

    def test_a_private_or_static_method_overrides_nothing(self) -> None:
        old = _api(Meth="public class Meth { static void st() {} public static void flipped() {} public void turned() {} private void own() {} void near() {} }")
        new = _api(Meth="public class Meth { public static final void st() {} public final void flipped() {} public static final void turned() {} private final void own() {} final void near() {} }")
        with resolved_temp_dir() as root:
            _old, new_core, jar = self.build(root, old, new, _mod(
                Hides="public class Hides extends Meth { public static void st() {} public static void flipped() {} public void own() {} public void near() {} public void turned() {} }"))
            self.assertEqual(self.texts(jar, new_core), {})

    def test_target_impact_and_api_diff_name_the_class_changes(self) -> None:
        with resolved_temp_dir() as root:
            old, new, _jar_path = self.build(root, self.OLD, self.NEW, self.MOD)
            impact, diff = mod_impact(root / "mod", old, new, []), diff_api_jars(old, new)
            changed = changed_api(str(old), str(new))["classes"]
        self.assertEqual(impact["verdict"], "BREAKS")
        rows = {(name.rsplit(".", 1)[-1], r["signature"].rsplit(".", 1)[-1]): (r["was"], r["now"])
                for name, entry in diff["changed_classes"].items() for r in entry["modifiers_changed"]}
        self.assertEqual(rows, {
            ("Shut", "Shut"): ("public class", "package-private class"), ("Face", "Face"): ("public class", "public interface"),
            ("Wide", "Wide"): ("public interface", "public class"), ("Last", "Last"): ("public class", "public final class"),
            ("Part", "Part"): ("public class", "public abstract class"), ("Kept", "Kept"): ("public class", "public abstract class"),
            ("Meth", "void end()"): ("public", "public final"), ("Meth", "void st()"): ("public static", "public static final"),
            ("Fix", "int f"): ("public", "public final"), ("Fix", "int s"): ("public static", "public static final")})
        self.assertEqual({_DIR + n for n in ("Shut", "Face", "Wide", "Last", "Part", "Kept", "Meth", "Fix")}, set(changed))
        self.assertEqual((changed[_DIR + "Meth"], changed[_DIR + "Fix"]), ({"end", "st"}, {"f", "s"}))

    def test_an_opened_class_or_an_enum_with_bodies_is_no_change(self) -> None:
        public, final, abstract, enum = 0x1, 0x10, 0x400, 0x4000
        self.assertFalse(class_closed(public | final, public))
        self.assertFalse(class_closed(public | final | enum, public | abstract | enum))
        self.assertFalse(class_closed(0, public))
        self.assertTrue(class_closed(public, public | abstract))


class ApiDiffOneChangeTests(_Cores):
    """Finding 7: a class whose only change is that a method became static, as FleetEncounterContext was."""

    def test_a_class_with_no_other_change_is_listed(self) -> None:
        with resolved_temp_dir() as root:
            old, new, _built = self.build(root, _api(One="public class One { public void cost() {} }"),
                                          _api(One="public class One { public static void cost() {} }"), _mod(Mine="public class Mine { }"))
            diff = diff_api_jars(old, new)
        self.assertEqual([r["now"] for r in diff["changed_classes"]["com.fs.starfarer.api.One"]["modifiers_changed"]], ["public static"])


class JdkSupertypeTests(_Cores):
    """Finding 4: a class with a JDK superclass was never judged, so a removed enum constant was no fault."""

    OLD = _api(Hue="public enum Hue { KEPT, GONE; public static Hue pick(int i) { return KEPT; } }",
               Bag="public class Bag extends java.util.ArrayList<Hue> { public void drop(Hue h) {} public void plain(int i) {} public Hue first; }")
    NEW = _api(Hue="public enum Hue { KEPT; }", Bag="public class Bag extends java.util.ArrayList<Hue> { }")
    MOD = _mod(Uses="public class Uses { Object go(Bag b) { b.drop(Hue.KEPT); b.first = null; b.add(Hue.KEPT); b.size(); Hue.KEPT.name(); Hue.pick(1); "
                    "return Hue.GONE; } void maybe(Bag b) { b.plain(1); } }",
               Own="public class Own extends Bag { void go() { drop(null); size(); plain(2); } }")

    def test_a_removed_member_naming_a_game_type_is_reported(self) -> None:
        with resolved_temp_dir() as root:
            old, new, jar = self.build(root, self.OLD, self.NEW, self.MOD)
            before, after = self.texts(jar, old), self.texts(jar, new)
        self.assertEqual(before, {})
        # `plain(int)` could be ArrayList's own, as far as this check knows: unknown is not a fault.
        api = "com.fs.starfarer.api."
        self.assertEqual({k: sorted(v) for k, v in after.items()}, {
            "mod/Uses": [f"field {api}Bag.first", f"field {api}Hue.GONE", f"method {api}Bag.drop", f"method {api}Hue.pick"],
            "mod/Own": [f"method mod.Own.drop inherited from {api}Bag"]})


class MisfitReportTests(_Cores):
    """Findings 5 and 7: how a misfit is worded, and that it is neither a missing member nor one `obf-relink` renames."""

    def test_an_unknown_superclass_is_no_fault(self) -> None:
        old = _api(Api="public class Api { public static void hush() {} }")
        new = _api(Api="public class Api { protected static void hush() {} }")
        lib = {"lib/Mid.java": "package lib; public class Mid extends com.fs.starfarer.api.Api { }"}
        for mine, flagged in (("public class Mine extends lib.Mid { void go() { Api.hush(); } }", False),
                              ("public class Mine { void go() { Api.hush(); } }", True)):
            with resolved_temp_dir() as root:
                _old, core, jar = self.build(root, {**old, **lib}, new, _mod(Mine=mine))
                self.assertEqual(bool(self.texts(jar, core)), flagged, mine)

    def test_a_reference_broken_in_two_ways_is_new_and_not_resolved(self) -> None:
        old, new = _api(Api="public class Api { public int other; }"), _api(Api="public class Api { public static void cost() {} }")
        built = _api(Api="public class Api { public void cost() {} }")
        with resolved_temp_dir() as root:
            _b, _n, jar = self.build(root, built, new, _mod(Mine="public class Mine { void go(Api a) { a.cost(); } }"))
            _jar(_compile(self.javac, root / "d", old), root / "older" / "starfarer.api.jar")
            impact = mod_impact(root / "mod", root / "older", root / "new", [])
        self.assertEqual([p["misfit"] for p in impact["linkage"]], ["static in the game, used on an object"])
        self.assertEqual(impact["resolved_on_new"], [])  # it is found there, but still fails

    def test_the_report_line_does_not_call_it_missing(self) -> None:
        problem = {"class": "m.jar!A.class", "kind": "supertype", "owner": "com/fs/B", "name": "", "descriptor": "", "candidates": []}
        self.assertEqual(_linkage_line(problem), "- jar `m.jar!A.class` extends or implements `com.fs.B`, which the new core lacks")
        self.assertEqual(_linkage_line({**problem, "misfit": "final"}), "- jar `m.jar!A.class` extends or implements `com.fs.B [final]`")
        method = {**problem, "kind": "method", "name": "m", "descriptor": "()V", "candidates": ["()V"]}
        self.assertEqual(_linkage_line({**method, "misfit": "static"}), "- jar `m.jar!A.class` uses `com.fs.B.m()V [static]`")
        self.assertIn("(new core: ()V)", _linkage_line(method))

    def test_obf_relink_is_not_offered_for_a_misfit(self) -> None:
        problem = {"owner": "com/fs/starfarer/combat/entities/Ship", "kind": "method", "name": "a", "descriptor": "()V"}
        with mock.patch("bridgeforge.target_impact._obf_plan_ready", return_value=True), \
                mock.patch("bridgeforge.obfuscated_members.is_internal", return_value=True):
            self.assertTrue(_obf_relink_ready(Path("m"), Path("o"), Path("n"), problem))
            self.assertFalse(_obf_relink_ready(Path("m"), Path("o"), Path("n"), {**problem, "misfit": "static in the game"}))

    def test_the_scan_words_a_misfit_apart(self) -> None:
        from bridgeforge.models import ScanResult, TargetProfile
        from bridgeforge.scan.scan_jarchecks import _scan_jar_linkage

        def explained(problems: list[dict]) -> str:
            result = ScanResult(".", TargetProfile())
            with mock.patch("bridgeforge.scan.scan_jarchecks.jar_files", return_value=[Path("m.jar").resolve()]), \
                    mock.patch("bridgeforge.scan.scan_jarchecks.other_mod_jars", return_value=[]), \
                    mock.patch("bridgeforge.jar_call_rewrites.meaning_changed_calls", return_value={}), \
                    mock.patch("bridgeforge.jar_call_rewrites.matching_rule", return_value=None), \
                    mock.patch("bridgeforge.linkage.unresolved_references", return_value={"m.jar!A.class": problems}):
                _scan_jar_linkage(Path(".").resolve(), result, Path("core"))
            return result.findings[0].explanation

        gone = {"kind": "method", "owner": "com/fs/A", "name": "m", "descriptor": "()V"}
        returns, misfit = {**gone, "return_type_only": True}, {**gone, "misfit": "x"}
        only = explained([misfit])
        self.assertNotIn("does not have", only)
        self.assertIn("the target core has, but not in the way it uses them", only)
        self.assertIn("`relink` may not settle it", only)
        self.assertIn("RC8 does not have", explained([gone, returns]))
        self.assertNotIn("not in the way", explained([gone]))
        both = explained([returns, misfit])
        self.assertIn("differs only in return type", both)
        self.assertIn("not in the way it uses them", both)

    def test_the_finding_lists_the_misfit_without_a_candidate(self) -> None:
        from bridgeforge.models import ScanResult, TargetProfile
        from bridgeforge.scan.scan_jarchecks import _scan_jar_linkage

        with resolved_temp_dir() as root:
            _old, new, _built = self.build(root, _api(One="public class One { public void cost() {} }"),
                                           _api(One="public class One { public static void cost() {} }"),
                                           _mod(Mine="public class Mine { void go(One o) { o.cost(); } }"))
            result = ScanResult(str(root / "mod"), TargetProfile())
            result.metadata = {"id": "m", "jars": ["jars/m.jar"]}
            _scan_jar_linkage(root / "mod", result, new)
        self.assertEqual([(f.id, f.evidence) for f in result.findings], [
            ("jar-linkage-unresolved", ["com.fs.starfarer.api.One.cost()V [static in the game, used on an object]"])])


class RetargetStartTests(unittest.TestCase):
    """Finding 3: a workspace on RC8 was retargeted by the CLEAN of an RC9 to RC10 impact."""

    def _plan(self, root: Path, declared: str | None, **impact: object) -> dict:
        from bridgeforge.target_bump import retarget_plan
        from tests.test_target_bump import _mod as _workspace

        working = _workspace(root / "A" / "working", declared) if declared else root / "A" / "working"
        if declared is None:
            _write(working / "mod_info.json", '{"id": "a", "version": "1"}')
        record = {"mod": "A", "path": str(working), "verdict": "CLEAN"}
        return retarget_plan({"new_core_build": "0.98.5a-RC10", "records": [record], **impact}, "0.98.5a-RC10")[0]

    def test_a_workspace_on_another_build_is_skipped(self) -> None:
        for declared, words in (("0.98a-RC8", "declares 0.98a-RC8, the impact compared from 0.98.5a-RC9"), (None, "declares no gameVersion")):
            with resolved_temp_dir() as root:
                row = self._plan(root, declared, old_core_build="0.98.5a-RC9")
            self.assertEqual(row["action"], "skip")
            self.assertIn(words, row["why"])

    def test_the_impacts_own_start_is_retargeted(self) -> None:
        for declared, old, assumed in (("0.98.5a-RC9", "0.98.5a-RC9", False), ("0.98a", "0.98a-RC8", False), ("0.98.5a", "0.98.5a-RC9", True)):
            with resolved_temp_dir() as root:
                row = self._plan(root, declared, old_core_build=old)
            self.assertEqual((row["action"], "assumed" in row), ("retarget", assumed), declared)

    def test_an_older_impact_reads_its_old_core_or_is_no_pass(self) -> None:
        from tests.test_target_bump import _core

        with resolved_temp_dir() as root:
            core = _core(root, "rc9", "0.98.5a-RC9")
            rows = [self._plan(root / name, "0.98.5a-RC9", **impact) for name, impact in
                    (("a", {"old_core": str(core)}), ("b", {"old_core": str(root / "gone")}), ("c", {}))]
        self.assertEqual([r["action"] for r in rows], ["retarget", "skip", "skip"])
        self.assertIn("does not say which build it compared from", rows[1]["why"])


if __name__ == "__main__":
    unittest.main()
