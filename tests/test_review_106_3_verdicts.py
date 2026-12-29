"""ROADMAP-3 106.3, review area 7 (2026-12-29): verdicts against a game build. A result that did not look says so, and a break that
keeps its name and descriptor is seen."""
from __future__ import annotations

import json
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from bridgeforge.api_diff import diff_api_jars
from bridgeforge.api_sources import _declarations, parameter_renames
from bridgeforge.linkage import missing_interface_methods, reference_text, unresolved_references
from bridgeforge.target_delta import changed_api
from bridgeforge.target_impact import discover_with_skips, mod_impact, target_impact
from tests.support import javac_path, resolved_temp_dir, stub_core
from tests.support import write_text as _write
from tests.test_jar_linkage import _compile, _jar

_DIR = "com/fs/starfarer/api/"
_PKG = "package com.fs.starfarer.api; "
OLD = {
    _DIR + "Api.java": _PKG + "public class Api { public int size; public static int count; public float cost() { return 1; } public static void all() {}\n"
                       "  public void hidden() {} public void inner() {} public void shut() {} public void kept() {} public static void keptStatic() {} }",
    _DIR + "Face.java": _PKG + "public interface Face { void go(); }",
    _DIR + "Kind.java": _PKG + "public class Kind { public void act() {} }",
}
NEW = {
    _DIR + "Api.java": _PKG + "public class Api { public static int size; public int count; public static float cost() { return 1; } public void all() {}\n"
                       "  private void hidden() {} void inner() {} protected void shut() {} public void kept() {} public static void keptStatic() {} }",
    _DIR + "Face.java": _PKG + "public class Face { public void go() {} }",
    _DIR + "Kind.java": _PKG + "public interface Kind { void act(); }",
}
USES = {
    "mod/Uses.java": "package mod; import com.fs.starfarer.api.*; public class Uses {\n"
                     "  int fields(Api a) { return a.size + Api.count; } void write(Api a) { a.size = 2; }\n"
                     "  void calls(Api a) { a.cost(); Api.all(); a.hidden(); a.inner(); a.shut(); a.kept(); Api.keptStatic(); }\n"
                     "  void kinds(Face f, Kind k) { f.go(); k.act(); } }",
    "mod/Handle.java": "package mod; import com.fs.starfarer.api.*; public class Handle { Runnable r(Api a) { return a::cost; } }",
    "mod/Child.java": "package mod; public class Child extends com.fs.starfarer.api.Api { void go() { shut(); cost(); kept(); } }",
    "mod/Fine.java": "package mod; import com.fs.starfarer.api.*; public class Fine { void go(Api a) { a.kept(); Api.keptStatic(); } }",
}


class _NeedsJavac(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")


class MemberFitTests(_NeedsJavac):
    """B1: getDeployCost became static in 0.98.5a. A jar calling it on an object links by name and still throws."""

    def _cores(self, root: Path) -> tuple[Path, Path, Path]:
        old = _compile(self.javac, root / "a", OLD)
        _jar(old, root / "old" / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "b", NEW), root / "new" / "starfarer.api.jar")
        jar = root / "mod" / "jars" / "m.jar"
        _jar(_compile(self.javac, root / "c", USES, classpath=old), jar)
        _write(root / "mod" / "mod_info.json", '{"id": "m", "version": "1", "jars": ["jars/m.jar"]}')
        return root / "old", root / "new", jar

    def test_a_member_that_no_longer_fits_its_use_is_named(self) -> None:
        with resolved_temp_dir() as root:
            old, new, jar = self._cores(root)
            before, after = unresolved_references([jar], old), unresolved_references([jar], new)
        self.assertEqual(before, {})
        self.assertEqual(sorted(after), ["m.jar!mod/Child.class", "m.jar!mod/Handle.class", "m.jar!mod/Uses.class"])
        found = {p["name"]: p["misfit"] for p in after["m.jar!mod/Uses.class"]}
        self.assertEqual(found, {
            "size": "static in the game, used on an object", "count": "not static in the game, used without an object",
            "cost": "static in the game, used on an object", "all": "not static in the game, used without an object",
            "hidden": "private in the game", "inner": "open only to its own package in the game",
            "shut": "protected in the game, and this class does not extend it",
            "go": "called on an interface, a class in the game", "act": "called on a class, an interface in the game"})
        self.assertFalse(any(p["return_type_only"] for p in after["m.jar!mod/Uses.class"]))
        # A subclass may call the protected one; what it inherits is judged too.
        self.assertEqual([p["name"] for p in after["m.jar!mod/Child.class"]], ["cost"])
        self.assertIn("Child.cost()F [static in the game", reference_text(after["m.jar!mod/Child.class"][0]))

    def test_target_impact_and_api_diff_name_the_change(self) -> None:
        with resolved_temp_dir() as root:
            old, new, _built = self._cores(root)
            impact, same = mod_impact(root / "mod", old, new, []), mod_impact(root / "mod", old, old, [])
            diff = diff_api_jars(old, new)
            changed = changed_api(str(old), str(new))["classes"]
        self.assertEqual((impact["verdict"], same["verdict"]), ("BREAKS", "CLEAN"))
        self.assertIn("com.fs.starfarer.api.Api.cost", impact["touches"]["members"])
        self.assertNotIn("com.fs.starfarer.api.Api.kept", impact["touches"]["members"])
        rows = diff["changed_classes"]["com.fs.starfarer.api.Api"]["modifiers_changed"]
        self.assertEqual({r["signature"]: (r["was"], r["now"]) for r in rows},
                         {"float cost()": ("public", "public static"), "void all()": ("public static", "public"),
                          "void shut()": ("public", "protected"), "int size": ("public", "public static"), "int count": ("public static", "public")})
        self.assertEqual([r["was"] for r in diff["changed_classes"]["com.fs.starfarer.api.Kind"]["modifiers_changed"] if r["kind"] == "class"], ["public class"])
        self.assertEqual(changed["com/fs/starfarer/api/Api"], {"cost", "all", "size", "count", "hidden", "inner", "shut"})


class CoreClassWinsTests(_NeedsJavac):
    """B6: the game loads its own class, never a mod's copy (RC8-107)."""

    def test_a_bundled_old_api_class_hides_nothing_and_is_not_judged(self) -> None:
        face = _DIR + "Hook.java"
        lib = _DIR + "Tool.java"
        old = {face: _PKG + "public interface Hook { void x(); }", lib: _PKG + "public class Tool { public static void gone() {} }",
               _DIR + "Impl.java": _PKG + "public class Impl implements Hook { public void x() {} }"}
        new = {**old, face: _PKG + "public interface Hook { void x(); void y(); }", lib: _PKG + "public class Tool { }",
               _DIR + "Impl.java": _PKG + "public class Impl implements Hook { public void x() {} public void y() {} }"}
        mine = {"mod/Mine.java": "package mod; import com.fs.starfarer.api.*; public class Mine implements Hook { public void x() { Tool.gone(); } }"}
        with resolved_temp_dir() as root:
            built = _compile(self.javac, root / "a", old)
            _jar(_compile(self.javac, root / "b", new), root / "core" / "starfarer.api.jar")
            plain = _compile(self.javac, root / "c", mine, classpath=built)
            _jar(plain, root / "plain.jar")
            _jar(_compile(self.javac, root / "d", {**mine, **old}), root / "bundling.jar")
            interfaces = [missing_interface_methods([root / name], root / "core") for name in ("plain.jar", "bundling.jar")]
            references = [unresolved_references([root / name], root / "core") for name in ("plain.jar", "bundling.jar")]
        self.assertEqual([list(found.values()) for found in interfaces], [[["com/fs/starfarer/api/Hook.y()V"]]] * 2)
        self.assertEqual(list(interfaces[1]), ["bundling.jar!mod/Mine.class"])  # not the bundled Impl, which never loads
        self.assertEqual([[p["name"] for ps in found.values() for p in ps] for found in references], [["gone"], ["gone"]])


class InterfaceSourceTests(unittest.TestCase):
    """B12: an interface's methods carry no `public`, so their renamed parameters were not compared."""

    SOURCE = ("package com.fs; public interface Ui {{ /** x */\n  Object bar(String text, float {0}, float {1});\n"
              "  @Deprecated List<String> names(int row) throws Exception;\n  default void run(int n) {{ try {{ go(n); }} catch (Exception e) {{ }} }}\n"
              "  private void own(int secret) {{ }}\n  String BRACE = \"{{\";\n  void last(int z); }}\n"
              "class Other {{ void packaged(int hidden) {{ }} public void open(int seen) {{ }} }}\n")

    def test_an_interface_method_without_public_is_compared(self) -> None:
        with resolved_temp_dir() as root:
            for name, pair in (("old", ("minimum", "maximum")), ("new", ("maximum", "minimum"))):
                with zipfile.ZipFile(root / f"{name}.zip", "w") as archive:
                    archive.writestr("com/fs/Ui.java", self.SOURCE.format(*pair))
            found = _declarations(root / "old.zip")
            renames = parameter_renames(str(root / "old.zip"), str(root / "new.zip"))
        self.assertEqual({method for _owner, method, _types in found}, {"bar", "names", "run", "last", "open"})
        self.assertEqual([r["method"] for r in renames], ["bar"])


class DoneAuditVerdictTests(unittest.TestCase):
    """B2: `jar-interface-method-missing` is an AbstractMethodError, and done-audit said CLEAN without a word."""

    def _run(self, root: Path, core: Path | None, *findings: tuple, accepted: list[str] | None = None) -> dict:
        from bridgeforge import done_audit as audit
        from bridgeforge.models import ScanResult, TargetProfile

        mod = root / "Done" / "Mod" / "Mod"
        _write(mod / "mod_info.json", '{"id": "m", "version": "1"}')
        with zipfile.ZipFile(root / "Done" / "Mod" / "Mod-1.zip", "w") as archive:
            archive.write(mod / "mod_info.json", "Mod/mod_info.json")
        if accepted:
            _write(mod / "reports" / "baseline.json", json.dumps({"findings": accepted}))
        scan = ScanResult(str(mod), TargetProfile())
        for finding_id, severity, classification in findings:
            scan.add(id=finding_id, category="x", severity=severity, classification=classification, confidence="DETERMINISTIC", explanation="x", file="a")
        with mock.patch("bridgeforge.scan.scanner.scan_mod", return_value=scan):
            return audit.done_audit(root / "Done", root / "queue", vanilla_core=core, quiet=True)

    def test_a_grave_review_finding_keeps_an_archive_from_clean(self) -> None:
        with resolved_temp_dir() as root:
            core = stub_core(root / "core")
            grave = self._run(root, core, ("jar-interface-method-missing", "high", "REVIEW"))["mods"][0]
            minor = self._run(root, core, ("trailing-comma", "low", "REVIEW"), ("csv", "high", "SAFE"))
            report = (root / "Done" / "DONE_AUDIT.md").read_text(encoding="utf-8")
            accepted = self._run(root, core, ("jar-interface-method-missing", "high", "REVIEW"), accepted=["jar-interface-method-missing|a|"])["mods"][0]
        self.assertEqual((grave["status"], [h["id"] for h in grave["findings"]]), ("FINDINGS", ["jar-interface-method-missing"]))
        self.assertEqual((minor["mods"][0]["status"], minor["mods"][0]["other_findings"]), ("CLEAN", 2))
        self.assertIn("other unaccepted findings (`--all-findings` lists them): Mod 2.", report)
        self.assertEqual((accepted["status"], accepted["other_findings"]), ("CLEAN", 0))

    def test_what_the_owner_accepted_for_every_mod_stays_out(self) -> None:
        with resolved_temp_dir() as root, mock.patch("bridgeforge.standing_acceptance.accepts", return_value=True):
            record = self._run(root, stub_core(root / "core"), ("any", "high", "REVIEW"))["mods"][0]
        self.assertEqual((record["status"], record["other_findings"]), ("CLEAN", 1))

    def test_without_a_core_nothing_is_clean(self) -> None:
        with resolved_temp_dir() as root:
            result = self._run(root, None)
            report = (root / "Done" / "DONE_AUDIT.md").read_text(encoding="utf-8")
            named = self._run(root, stub_core(root / "core"))
        self.assertEqual((result["mods"][0]["status"], result["core"]), ("NO_CORE", None))
        self.assertIn("Checked without a game core", report)
        self.assertEqual((named["mods"][0]["status"], list(named["core"]["fingerprint"])), ("CLEAN", ["starfarer.api.jar"]))


class CompileVerdictTests(_NeedsJavac):
    """B3 and B4: a compile that did not happen is no PASS, neither in compile-check nor in the drafted report."""

    LAMBDA = "package data.scripts; public class L { public void f() { Runnable r = () -> {}; } }\n"

    def _mod(self, root: Path, script: str | None) -> tuple[Path, Path]:
        core = root / "core"
        _jar(_compile(self.javac, root / "a", OLD), core / "starfarer.api.jar")
        _write(root / "m" / "mod_info.json", '{"id": "m", "name": "M", "version": "1", "gameVersion": "0.98a"}')
        if script:
            _write(root / "m" / "data" / "scripts" / "L.java", script)
        return root / "m", core

    def _draft(self, mod: Path, core: Path, *, found=()) -> dict:
        from bridgeforge import revival_report_draft as draft
        from bridgeforge.models import ScanResult, TargetProfile

        scan = ScanResult(str(mod), TargetProfile())
        for finding_id, classification in found:
            scan.add(id=finding_id, category="x", severity="medium", classification=classification, confidence="DETERMINISTIC", explanation="why", file="a")
        with mock.patch.object(draft, "scan_mod", return_value=scan):
            return draft.draft_revival_report(mod, vanilla_core=core, provider_roots=[])

    def test_javac_alone_is_not_a_pass(self) -> None:
        from bridgeforge.compile_check import _status, compile_loose_scripts

        with resolved_temp_dir() as root:
            mod, core = self._mod(root, self.LAMBDA)
            result = compile_loose_scripts(mod, vanilla_core=core, provider_roots=[])
            report = self._draft(mod, core)
        self.assertEqual((result["status"], result["janino"]["status"]), ("JAVAC_ONLY", "UNAVAILABLE"))
        self.assertIn("COMPILE — PARTIAL (javac accepts the 1 loose script(s)", report["report_text"])
        self.assertIn("API SIGNATURE CHECK — PASS (0 errors, 1 loose script(s)", report["report_text"])
        self.assertIn("- [ ] COMPILE", report["plan_text"])
        self.assertEqual(_status([], {"status": "PASS"}, True), "PASS")
        self.assertEqual(_status([], {"status": "UNAVAILABLE", "failures": {"a": "b"}}, True), "FAIL")  # it stopped early, after a failure
        self.assertEqual(_status([], {"status": "UNAVAILABLE"}, False), "PASS")  # a jar holds every class: the game compiles none

    def test_a_janino_that_does_not_finish_is_a_result(self) -> None:
        from bridgeforge import compile_check as check

        with resolved_temp_dir() as root:
            mod, core = self._mod(root, self.LAMBDA)
            for name in check._JANINO_JARS:
                (core / name).write_bytes((core / "starfarer.api.jar").read_bytes())
            with mock.patch.object(check, "_compiled_harness", return_value=root), \
                    mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("java", 5)):
                found = check.janino_compile(Path(self.javac), core, mod, [mod / "data" / "scripts" / "L.java"], "", root, timeout=5)
        self.assertEqual((found["status"], found["reason"]), ("UNAVAILABLE", "Janino did not finish within 5 s"))

    def test_without_a_jdk_no_report_is_drafted(self) -> None:
        """It ended READY_FOR_LIVE_TEST, which the live-test queue takes for a compiled mod."""
        with resolved_temp_dir() as root:
            mod, core = self._mod(root, "package data.scripts; public class L { int x = \"no\"; }\n")
            with mock.patch("bridgeforge.compile_check.find_jdk", return_value=None):
                report = self._draft(mod, core)
                (mod / "data" / "scripts" / "L.java").unlink()
                jar_only = self._draft(mod, core)
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(len(report["blocking"]), 1)
        self.assertIn("compile: not performed (No JDK found", report["blocking"][0])
        self.assertNotIn("report_text", report)
        self.assertEqual(jar_only["status"], "OK")  # nothing to compile, so nothing was left out
        self.assertIn("COMPILE — PASS (no loose script to be compiled against the given core)", jar_only["report_text"])

    def test_what_could_not_be_checked_is_listed(self) -> None:
        with resolved_temp_dir() as root:
            report = self._draft(*self._mod(root, None), found=[("loose-script-compile-unavailable", "UNKNOWN")])
        self.assertIn("STATIC VALIDATION — PARTIAL (0 MANUAL findings; 1 UNKNOWN", report["report_text"])
        self.assertIn("- [loose-script-compile-unavailable] `a` — why", report["report_text"])
        self.assertNotIn("- [x] STATIC VALIDATION", report["plan_text"])

    def test_a_mod_without_scripts_still_passes(self) -> None:
        with resolved_temp_dir() as root:
            report = self._draft(*self._mod(root, None))
        self.assertIn("COMPILE — PASS (no loose script to be compiled against the given core)", report["report_text"])
        self.assertIn("STATIC VALIDATION — PASS (0 MANUAL findings; 0 REVIEW", report["report_text"])
        self.assertIn("- [x] COMPILE", report["plan_text"])


class TargetStateTests(unittest.TestCase):
    """B7, B9 and the small ones on target-bump."""

    def test_a_core_replaced_in_place_is_refused(self) -> None:
        from bridgeforge.targets import TargetError, set_target, target_core
        from tests.test_target_bump import _core

        with resolved_temp_dir() as root:
            core = _core(root, "a", "0.98.5a-RC7")
            set_target(root / "state", core)
            self.assertEqual(target_core(root / "state"), core)
            with zipfile.ZipFile(core / "starfarer_obf.jar", "w") as jar:
                jar.writestr("com/fs/V.class", b"\xca\xfe\xba\xbe..0.98.5a-RC9..")
            with self.assertRaisesRegex(TargetError, "starfarer_obf.jar changed .it now reports 0.98.5a-RC9"):
                target_core(root / "state")
            (root / "state" / "targets" / "0.98.5a-RC7" / "build.json").unlink()  # an entry made before fingerprints
            with self.assertRaisesRegex(TargetError, "now reports 0.98.5a-RC9, not 0.98.5a-RC7"):
                target_core(root / "state")

    def test_retarget_refuses_an_impact_of_another_build(self) -> None:
        from bridgeforge.target_bump import retarget_plan
        from bridgeforge.targets import TargetError
        from tests.test_target_bump import _core, _mod

        with resolved_temp_dir() as root:
            records = [{"mod": "A", "path": str(_mod(root / "A" / "working")), "verdict": "CLEAN"}]
            rc9 = _core(root, "rc9", "0.98.5a-RC9")
            for impact in ({"new_core_build": "0.98.5a-RC9"}, {"new_core": str(rc9)}, {"new_core": str(root / "gone")}, {}):
                with self.assertRaisesRegex(TargetError, "made against"):
                    retarget_plan({**impact, "records": records}, "0.98.5a-RC10")
            rc8 = _core(root, "rc8", "0.98a-RC8")
            older = retarget_plan({"old_core": str(rc8), "new_core": str(rc9), "records": records}, "0.98.5a-RC9")  # an impact from before: read from the core
        self.assertEqual(older[0]["action"], "retarget")
        self.assertIn("does not record the mod's files", older[0]["note"])

    def test_retarget_skips_a_workspace_changed_since_the_impact(self) -> None:
        from bridgeforge.target_bump import retarget_plan
        from tests.test_target_bump import _core, _mod

        with resolved_temp_dir() as root:
            old, new = _core(root, "old", "0.98a-RC8"), _core(root, "new", "0.98.5a-RC10")
            working = _mod(root / "queue" / "A" / "working")
            impact = target_impact([root / "queue"], old, new)
            _write(working / "reports" / "NOTE.md", "a report is not the mod")
            planned = retarget_plan(impact, "0.98.5a-RC10")
            _write(working / "data" / "scripts" / "New.java", "class New {}")
            again = retarget_plan(impact, "0.98.5a-RC10")
        self.assertEqual((impact["old_core_build"], impact["new_core_build"]), ("0.98a-RC8", "0.98.5a-RC10"))
        self.assertEqual((planned[0]["action"], planned[0].get("note")), ("retarget", None))
        self.assertEqual(again[0]["action"], "skip")
        self.assertIn("changed since target-impact", again[0]["why"])

    def test_the_catalogue_counts_and_lists_an_unreadable_mod(self) -> None:
        from bridgeforge.target_bump import catalogue, render_catalogue

        rows = catalogue({"records": [{"mod": "Done/A/A", "path": "Done/A/A", "verdict": "UNREADABLE", "next": ["jar x could not be read"]}]})
        text = render_catalogue("0.98.5a-RC10", None, rows, False)
        self.assertIn("CLEAN 0, UNREADABLE 1 (a jar could not be read", text)
        self.assertIn("### Done/A/A: UNREADABLE\n- jar x could not be read", text)

    def test_an_archive_of_another_name_is_found_by_the_mods_id(self) -> None:
        from bridgeforge.target_bump import changed_since_archive

        with resolved_temp_dir() as root:
            for base in (root / "queue" / "My-Mod-1.2" / "working", root / "Done" / "My Mod" / "My Mod"):
                _write(base / "mod_info.json", '{"id": "mm", "version": "1"}')
            _write(root / "Done" / "Other" / "Other" / "mod_info.json", '{"id": "other"}')
            _write(root / "queue" / "My-Mod-1.2" / "working" / "data" / "x.csv", "id\n")
            found = changed_since_archive(root / "queue" / "My-Mod-1.2", root / "Done")
        self.assertEqual(found, ["data/x.csv"])

    def test_every_mod_of_a_pack_is_checked(self) -> None:
        with resolved_temp_dir() as root:
            for folder, mod_id in (("Pack/working/A", "a"), ("Pack/working/B", "b"), ("Twice/X", "x"), ("Twice/X-old", "x"), ("One/One", "o")):
                _write(root / "q" / folder / "mod_info.json", json.dumps({"id": mod_id}))
            found, skipped = discover_with_skips([root / "q"])
        self.assertEqual([label for label, _ in found], ["q/One", "q/Pack/A", "q/Pack/B", "q/Twice"])
        self.assertEqual([(label, reason.kind) for label, reason in skipped], [("q/Twice/X-old", "by rule")])


class CoreNamedInResultsTests(unittest.TestCase):
    """The small ones: two results made on different game builds say so, and a wrong core is no "0 conflicts"."""

    def test_findings_diff_refuses_to_blame_the_code_for_another_core(self) -> None:
        from bridgeforge.findings_diff import diff, problems, render

        def audit(path: Path, head: str, **core) -> Path:
            _write(path, json.dumps({"mode": "DONE_AUDIT", "all_findings": True, "code": {"checkout": "c", "head": head * 12}, **core,
                                     "mods": [{"mod": "M", "status": "CLEAN", "all_findings": []}]}))
            return path

        rc9, rc10 = ({"core": {"core": "c", "build": build, "fingerprint": {"a": build}}} for build in ("RC9", "RC10"))
        with resolved_temp_dir() as root:
            moved = diff(audit(root / "a.json", "a", **rc9), audit(root / "b.json", "b", **rc10))
            same = diff(root / "a.json", audit(root / "c.json", "c", **rc9))
            older = diff(root / "a.json", audit(root / "d.json", "d"))
        self.assertIn("different cores (RC9 -> RC10)", problems(moved)[0])
        self.assertEqual(problems(same), [])
        self.assertEqual(problems(older), [])
        self.assertIn("The core is not recorded in after", render(older))

    def test_finding_stats_delta_names_a_change_of_core(self) -> None:
        from bridgeforge.finding_stats import delta, render_delta

        rc9, rc10 = ({"core": {"core": "c", "build": build, "fingerprint": {"a": build}}} for build in ("RC9", "RC10"))
        self.assertIn("Core: RC9 -> RC10.", render_delta(delta(rc9, rc10)))
        self.assertNotIn("Core:", render_delta(delta(rc9, rc9)))
        self.assertIn("Core: not recorded in the last run", render_delta(delta({}, rc9)))

    def test_mods_compat_refuses_a_wrong_core_and_names_what_it_could_not_read(self) -> None:
        from bridgeforge.mods_compat import ModsCompatError, mods_compat

        with resolved_temp_dir() as root:
            _write(root / "mods" / "A" / "mod_info.json", '{"id": "a", "jars": ["a.jar"]}')
            _write(root / "mods" / "A" / "a.jar", "not a jar")
            with self.assertRaises(ModsCompatError):
                mods_compat(root / "mods", root / "nowhere", root / "out", quiet=True)
            _write(root / "core" / "data" / "campaign" / "industries.csv", "id,plugin\n")
            result = mods_compat(root / "mods", root / "core", root / "out", quiet=True)
            report = (root / "out" / "MODS_COMPAT.md").read_text(encoding="utf-8")
        self.assertIn("a.jar", result["records"][0]["unread"][0])
        self.assertIn("Could not be read, so their hooks are not all known: A (a.jar", report)


if __name__ == "__main__":
    unittest.main()
