"""ROADMAP-3 100.8: revive keeps two kinds of author file it used to rewrite unattended (owner 2026-12-17).

Wide Horizons Content 1.5.1e: `csv-row-extra-columns` trimmed padding from its rules.csv, though the owner accepted the
padding as authored (2026-11-27; RC8-62 a: the game ignores cells past the header). It is now a standing acceptance for the
SAFE (padding) findings only; a spilled row, MANUAL, still comes to the owner.

CJY's Toy Box 0.5.8a: `undeclared-library-dependency` made GraphicsLib, MagicLib and BoxUtil hard dependencies. The author
keeps each library's calls in a wrapper class with no check of its own; the plugin sets `hasShaderLib = isModEnabled(
"shaderLib")` and that flag guards every call into the wrapper. The scanner looked for the check only in the file that uses
the library, so the finding carried no `guard:present` and the fixer declared it. A check anywhere in the mod now marks it
guarded, and the fixer leaves it to a person.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bridgeforge.automation import tier_for
from bridgeforge.fixers import FixerError, compute_fix
from bridgeforge.revive import revive
from bridgeforge.scan.scanner import scan_mod
from bridgeforge.standing_acceptance import acceptance_for, accepted_records, accepts
from tests.support import resolved_temp_dir, write_text as _write

EXTRA, UNDECLARED = "csv-row-extra-columns", "undeclared-library-dependency"
MOD_INFO = '{"id":"demo","name":"Demo","version":"1.0","gameVersion":"0.98a-RC8"}'
CSV = "data/config/demo_strings.csv"


def _workspace(root: Path, rows: str) -> Path:
    workspace = root / "In operation" / "Demo"
    _write(workspace / "working" / "mod_info.json", MOD_INFO)
    _write(workspace / "working" / CSV, "id,text\n" + rows)
    return workspace


class PaddingIsAcceptedAsAuthoredTests(unittest.TestCase):
    def test_only_the_safe_padding_is_covered(self) -> None:
        entry = acceptance_for(EXTRA)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["classifications"], ["SAFE"])
        self.assertEqual(entry["evidence"], ["RC8-62"])
        self.assertEqual(tier_for(EXTRA), "auto")  # the spilled (MANUAL) rows are still work
        self.assertTrue(accepts({"id": EXTRA, "classification": "SAFE"}))
        self.assertFalse(accepts({"id": EXTRA, "classification": "MANUAL"}))

    def test_records_list_the_padding_and_not_a_spilled_row(self) -> None:
        findings = [{"id": EXTRA, "classification": "SAFE", "file": CSV}, {"id": EXTRA, "classification": "MANUAL", "file": "b.csv"}]
        [record] = accepted_records(findings)
        self.assertEqual((record["count"], record["files"]), (1, [CSV]))

    def test_revive_keeps_the_padding_and_asks_nothing(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _workspace(root, "greet,hello,,\n")
            before = (workspace / "working" / CSV).read_bytes()
            result = revive(workspace, apply=True)
            after = (workspace / "working" / CSV).read_bytes()
        self.assertEqual(after, before)
        self.assertEqual(result["status"], "UNATTENDED_DONE")  # nothing left to approve: it can go to the live test
        self.assertNotIn(EXTRA, [entry["finding"] for entry in result["applied"]])
        self.assertEqual([p for p in result["packets"] if p["finding"] == EXTRA], [])
        self.assertIn(EXTRA, [r["finding"] for r in result["standing_acceptances"]])

    def test_a_spilled_row_still_comes_to_the_owner(self) -> None:
        with resolved_temp_dir() as root:
            workspace = _workspace(root, "greet,hello,spilled text\n")
            before = (workspace / "working" / CSV).read_bytes()
            result = revive(workspace, apply=True)
            after = (workspace / "working" / CSV).read_bytes()
        self.assertEqual(after, before)
        self.assertEqual(len([p for p in result["packets"] if p["finding"] == EXTRA]), 1)
        self.assertNotIn(EXTRA, [r["finding"] for r in result["standing_acceptances"]])


class LibraryCheckedInAnotherClassTests(unittest.TestCase):
    PLUGIN = ('public class Plugin { public static boolean hasShaderLib;\n'
              '  public void onApplicationLoad() { hasShaderLib = Global.getSettings().getModManager().isModEnabled("shaderLib"); } }\n')
    WRAPPER = ("import org.dark.shaders.distortion.DistortionShader;\n"
               "public class Wrapper { static void ripple() { DistortionShader.addDistortion(null); } }\n")
    CALLER = "public class Caller { void hit() { if (Plugin.hasShaderLib) { Wrapper.ripple(); } } }\n"

    def _mod(self, directory: str, plugin: str) -> Path:
        mod = Path(directory) / "mod"
        _write(mod / "mod_info.json", MOD_INFO)
        _write(mod / "src" / "Plugin.java", plugin)
        _write(mod / "src" / "Wrapper.java", self.WRAPPER)
        _write(mod / "src" / "Caller.java", self.CALLER)
        return mod

    def _finding(self, mod: Path):
        hits = [f for f in scan_mod(mod).findings if f.id == UNDECLARED and "library:GraphicsLib" in f.evidence]
        self.assertEqual(len(hits), 1)
        return hits[0]

    def test_a_check_in_the_plugin_marks_the_wrapper_use_guarded_and_nothing_is_declared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = self._mod(directory, self.PLUGIN)
            finding = self._finding(mod)
            self.assertIn("guard:present", finding.evidence)
            with self.assertRaisesRegex(FixerError, "guarded"):
                compute_fix(mod, UNDECLARED)

    def test_a_plugin_that_throws_without_the_library_still_gets_it_declared(self) -> None:
        # Review of 100.8: a fail-fast check is a requirement, not a guard, even in a class that does not use the library.
        plugin = ('public class Plugin { public void onApplicationLoad() {\n'
                  '  if (!Global.getSettings().getModManager().isModEnabled("shaderLib")) { throw new RuntimeException("needs GraphicsLib"); } } }\n')
        with tempfile.TemporaryDirectory() as directory:
            mod = self._mod(directory, plugin)
            finding = self._finding(mod)
            self.assertIn("required:throws-without", finding.evidence)
            plan = compute_fix(mod, UNDECLARED)
        self.assertIn("shaderLib", b"".join(change.after for change in plan.changes).decode("utf-8"))

    def test_a_check_that_only_logs_is_not_a_guard(self) -> None:
        plugin = ('public class Plugin { public static boolean hasShaderLib = true; public void onApplicationLoad() {\n'
                  '  log.info("GraphicsLib: " + Global.getSettings().getModManager().isModEnabled("shaderLib")); } }\n')
        with tempfile.TemporaryDirectory() as directory:
            finding = self._finding(self._mod(directory, plugin))
        self.assertIn("unchecked-use:src/Wrapper.java", finding.evidence)  # a person reads it
        self.assertFalse(accepts(finding))

    def test_without_any_check_the_library_is_still_declared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            mod = self._mod(directory, "public class Plugin { public static boolean hasShaderLib = true; }\n")
            finding = self._finding(mod)
            self.assertNotIn("guard:present", finding.evidence)
            plan = compute_fix(mod, UNDECLARED)
        self.assertIn("shaderLib", b"".join(change.after for change in plan.changes).decode("utf-8"))



class AcceptedSourceCoversItsJarClassTests(unittest.TestCase):
    """CJY's Toy Box: accepting `hullmod-instance-state` on the shipped source surfaced the same finding on the jar class
    compiled from it as a new packet, because revive drops accepted findings before it pairs jar classes with sources."""

    SOURCE = {"id": "hullmod-instance-state", "file": "src/data/hullmods/CTBMotherProductCenter.java"}
    JAR = {"id": "hullmod-instance-state", "file": "jars/CjyToyBox.jar!data/hullmods/CTBMotherProductCenter.class"}
    INNER = {"id": "saved-object-holds-market-ref", "file": "jars/CjyToyBox.jar!data/hullmods/CTBMotherProductCenter$Inner.class"}

    def test_an_accepted_source_finding_covers_its_jar_class(self) -> None:
        from bridgeforge.source_coverage import drop_covered_jar_findings

        left = drop_covered_jar_findings([self.JAR, self.INNER], sources=[self.SOURCE, self.JAR, self.INNER])
        self.assertEqual(left, [self.INNER])  # another finding id on the class is still its own

    def test_without_the_source_finding_the_jar_finding_stays(self) -> None:
        from bridgeforge.source_coverage import drop_covered_jar_findings

        self.assertEqual(drop_covered_jar_findings([self.JAR]), [self.JAR])
        self.assertEqual(drop_covered_jar_findings([self.SOURCE, self.JAR]), [self.SOURCE])

    def test_revive_scan_passes_the_whole_scan_as_sources(self) -> None:
        import bridgeforge.revive as revive_module
        from unittest import mock

        working = Path("unused")
        with mock.patch.object(revive_module, "_provider_roots", return_value=[]), \
             mock.patch("bridgeforge.scan.scanner.scan_mod") as scan, \
             mock.patch.object(revive_module, "_record_settings_baseline"), \
             mock.patch("bridgeforge.baseline.mod_baseline_keys", return_value={"hullmod-instance-state|src/data/hullmods/CTBMotherProductCenter.java|"}):
            scan.return_value = mock.Mock(findings=[])
            with mock.patch.object(revive_module, "asdict", side_effect=lambda f: f):
                scan.return_value.findings = [dict(self.SOURCE, evidence=[]), dict(self.JAR, evidence=[])]
                left = revive_module._scan(working, None)
        self.assertEqual(left, [])

    def test_revive_scan_keeps_an_open_source_finding_and_its_jar_twin_for_build_packets(self) -> None:
        import bridgeforge.revive as revive_module
        from unittest import mock

        findings = [dict(self.SOURCE, evidence=[]), dict(self.JAR, evidence=[])]
        with mock.patch.object(revive_module, "_provider_roots", return_value=[]), \
             mock.patch("bridgeforge.scan.scanner.scan_mod", return_value=mock.Mock(findings=findings)), \
             mock.patch.object(revive_module, "_record_settings_baseline"), \
             mock.patch.object(revive_module, "asdict", side_effect=lambda f: f), \
             mock.patch("bridgeforge.baseline.mod_baseline_keys", return_value=set()):
            left = revive_module._scan(Path("unused"), None)
        self.assertEqual(left, findings)  # a classification differing on the jar still reaches _try_fixers


if __name__ == "__main__":
    unittest.main()
