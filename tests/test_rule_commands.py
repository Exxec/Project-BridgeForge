"""rule-command-not-provided: rules.csv commands no loaded class provides (ROADMAP-3 item 100.9, RC8-71).

CTB 0.5.8a called Nexerelin's Nex_RebellionActions and Nex_StabilizePackage in 14 rows without declaring Nexerelin, and
0.98.5a-RC10 stopped at load with "Command [Nex_RebellionActions] not found" (RC10-CTB1-0985a-20261217)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from bridgeforge.models import ScanResult, TargetProfile
from bridgeforge.scan.scan_rule_commands import FINDING_ID, _rule_commands, _scan_rule_command_not_provided
from tests.support import resolved_temp_dir
from tests.support import write_text as _write

HEADER = "id,trigger,conditions,script,text,options,notes\n"
VANILLA_PACKAGES = ["com.fs.starfarer.api.impl.campaign.rulecmd", "com.fs.starfarer.api.impl.campaign.rulecmd.salvage"]

# The CTB shape: two Nexerelin commands over several rows, a `Nex_` name in the trigger column (not a command), a vanilla
# command in a sub-package vanilla's settings list, and `unset` lines.
CTB_RULES = (HEADER
             + 'ctbRebel1,DialogOptionSelected,$option == ctbRebel,"Nex_RebellionActions main\nNex_RebellionActions printPriceMult",,,\n'
             + 'ctbRebel2,DialogOptionSelected,$option == ctbRebel2,"Nex_RebellionActions main\nunset $ctbFlag",,,\n'
             + 'ctbStab1,DialogOptionSelected,"$option == ctbStab\n$isCTBAlpha score:100","Nex_StabilizePackage init",,,\n'
             + 'ctbStab2,DialogOptionSelected,$option == ctbStab2,"Nex_StabilizePackage proceed\nAddBarEvent",,,\n'
             + "nex_CBHeg_CTB,Nex_CBHegInspectorOfferDesc,$isCTBAlpha score:100,unsetAll $x,text,,\n")


def _core(root: Path, packages: list[str] | None = VANILLA_PACKAGES) -> Path:
    core = root / "core"
    _write(core / "data" / "campaign" / "rulecmd" / "salvage" / "AddBarEvent.java",
           "package com.fs.starfarer.api.impl.campaign.rulecmd.salvage;\npublic class AddBarEvent {}\n")
    if packages is not None:
        _write(core / "data" / "config" / "settings.json", json.dumps({"ruleCommandPackages": packages}))
    return core


def _mod(root: Path, rules: str, dependencies: list[str] | None = None, settings: dict | None = None) -> Path:
    mod = root / "mod"
    _write(mod / "mod_info.json", json.dumps({"id": "user", "dependencies": [{"id": dep} for dep in dependencies or []]}))
    _write(mod / "data" / "campaign" / "rules.csv", rules)
    if settings is not None:
        _write(mod / "data" / "config" / "settings.json", json.dumps(settings))
    return mod


def _run(mod: Path, core: Path | None, compiled: set[str] = frozenset(), providers: list[Path] | None = None) -> list:
    result = ScanResult(input_path=mod, target=TargetProfile())
    result.compiled_class_names.update(compiled)
    _scan_rule_command_not_provided(mod, result, core, providers)
    return [f for f in result.findings if f.id == FINDING_ID]


def _commands(findings: list) -> list[str]:
    return sorted(e.split(":", 1)[1] for f in findings for e in f.evidence if e.startswith("command:"))


class RuleCommandNotProvidedTests(unittest.TestCase):
    def test_undeclared_nexerelin_commands_are_review_naming_the_dependency(self) -> None:
        with resolved_temp_dir() as root:
            found = _run(_mod(root, CTB_RULES, ["lw_lazylib"]), _core(root))
        self.assertEqual(_commands(found), ["Nex_RebellionActions", "Nex_StabilizePackage"])
        for finding in found:
            self.assertEqual((finding.classification, finding.severity, finding.confidence), ("REVIEW", "critical", "MEDIUM"))
            self.assertIn("provider:nexerelin", finding.evidence)
            self.assertIn("Declare 'nexerelin'", finding.explanation)
            self.assertEqual(finding.file, "data/campaign/rules.csv")
        by_command = {e: f for f in found for e in f.evidence if e.startswith("command:")}
        self.assertEqual(by_command["command:Nex_RebellionActions"].evidence[1:4], ["rows:2", "rule:ctbRebel1", "rule:ctbRebel2"])

    def test_a_declared_nexerelin_resolves_its_commands(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(_run(_mod(root, CTB_RULES, ["nexerelin"]), _core(root)), [])

    def test_a_declared_nexerelin_that_lacks_the_command_is_manual(self) -> None:
        with resolved_temp_dir() as root:
            providers = root / "rig" / "mods"
            _write(providers / "Nexerelin" / "mod_info.json", json.dumps({"id": "nexerelin"}))
            found = _run(_mod(root, CTB_RULES, ["nexerelin"]), _core(root), providers=[providers])
        self.assertEqual(_commands(found), ["Nex_RebellionActions", "Nex_StabilizePackage"])
        self.assertEqual({f.classification for f in found}, {"MANUAL"})

    def test_parser_reads_script_and_condition_commands_only(self) -> None:
        rules = (CTB_RULES + '#ctbOff,T,,DisabledCmd,,,\n' + '"#kept",T,,KeptCmd,,,\n'
                 + 'ctbCond,T,"!$flag\n!Nex_Commission hasFactionCommission\n#CommentedCmd",,,,\n')
        with resolved_temp_dir() as root:
            path = root / "rules.csv"
            _write(path, rules)
            commands = _rule_commands(path)
        self.assertEqual(sorted(commands), ["AddBarEvent", "KeptCmd", "Nex_Commission", "Nex_RebellionActions", "Nex_StabilizePackage"])
        self.assertEqual(commands["Nex_StabilizePackage"], ["ctbStab1", "ctbStab2"])
        self.assertEqual(commands["Nex_RebellionActions"], ["ctbRebel1", "ctbRebel2"])

    def test_a_mod_class_counts_only_inside_a_listed_package(self) -> None:
        rules = HEADER + "r1,T,,ModCmd go,,,\n"
        with resolved_temp_dir() as root:
            core = _core(root)
            listed = _mod(root, rules, settings={"ruleCommandPackages": ["mod.rulecmd"]})
            self.assertEqual(_run(listed, core, {"mod.rulecmd.ModCmd"}), [])
            elsewhere = _run(listed, core, {"mod.other.ModCmd"})
        self.assertEqual(_commands(elsewhere), ["ModCmd"])
        self.assertEqual(elsewhere[0].classification, "MANUAL")
        self.assertEqual(elsewhere[0].confidence, "HIGH")

    def test_a_mod_loose_script_in_a_listed_package_resolves(self) -> None:
        rules = HEADER + "r1,T,,LooseCmd go,,,\n"
        with resolved_temp_dir() as root:
            mod = _mod(root, rules, settings={"ruleCommandPackages": ["mod.rulecmd"]})
            core = _core(root)
            self.assertEqual(_commands(_run(mod, core)), ["LooseCmd"])
            # By its path (no package line) or by its package line: which one the game's loader uses is unverified.
            _write(mod / "mod" / "rulecmd" / "LooseCmd.java", "public class LooseCmd {}\n")
            self.assertEqual(_run(mod, core), [])
            (mod / "mod" / "rulecmd" / "LooseCmd.java").unlink()
            _write(mod / "data" / "scripts" / "LooseCmd.java", "package mod.rulecmd;\npublic class LooseCmd {}\n")
            self.assertEqual(_run(mod, core), [])

    def test_rule_ids_are_listed_once_each(self) -> None:
        rules = HEADER + 'a,T,,"Cmd x\nCmd y",,,\nb,T,,Cmd z,,,\na,T,,Cmd w,,,\n,T,,Cmd v,,,\n'
        with resolved_temp_dir() as root:
            found = _run(_mod(root, rules), _core(root))
        self.assertEqual(found[0].evidence[:4], ["command:Cmd", "rows:3", "rule:a", "rule:b"])
        self.assertNotIn("rule:", found[0].evidence)

    def test_an_unknown_command_with_an_unseen_dependency_is_unknown(self) -> None:
        rules = HEADER + "r1,T,,LibCmd go,,,\n"
        with resolved_temp_dir() as root:
            found = _run(_mod(root, rules, ["the_lib"]), _core(root))
        self.assertEqual([(f.classification, f.confidence) for f in found], [("UNKNOWN", "LOW")])
        self.assertIn("unseen-dependency:the_lib", found[0].evidence)

    def test_only_dependencies_the_providers_lack_are_unseen(self) -> None:
        rules = HEADER + "r1,T,,LibCmd go,,,\n"
        with resolved_temp_dir() as root:
            providers = root / "rig" / "mods"
            _write(providers / "Lib" / "mod_info.json", json.dumps({"id": "the_lib"}))
            found = _run(_mod(root, rules, ["the_lib", "other_lib"]), _core(root), providers=[providers])
            self.assertEqual([e for e in found[0].evidence if e.startswith("unseen-dependency:")], ["unseen-dependency:other_lib"])
            seen_only = _run(_mod(root, rules, ["the_lib"]), _core(root), providers=[providers])
        self.assertEqual([f.classification for f in seen_only], ["MANUAL"])

    def test_a_dependency_loose_script_in_a_listed_package_resolves(self) -> None:
        rules = HEADER + "r1,T,,LibCmd go,,,\n"
        with resolved_temp_dir() as root:
            providers = root / "rig" / "mods"
            lib = providers / "Lib"
            _write(lib / "mod_info.json", json.dumps({"id": "the_lib"}))
            _write(lib / "data" / "config" / "settings.json", json.dumps({"ruleCommandPackages": ["lib.rulecmd"]}))
            _write(lib / "lib" / "rulecmd" / "LibCmd.java", "package lib.rulecmd;\npublic class LibCmd {}\n")
            mod = _mod(root, rules, ["the_lib"])
            self.assertEqual(_run(mod, _core(root), providers=[providers]), [])

    def test_without_vanilla_settings_any_vanilla_rulecmd_class_resolves(self) -> None:
        rules = HEADER + "r1,T,,AddBarEvent,,,\nr2,T,,TotallyMissingCmd,,,\n"
        with resolved_temp_dir() as root:
            found = _run(_mod(root, rules), _core(root, packages=None))
        self.assertEqual(_commands(found), ["TotallyMissingCmd"])

    def test_a_sub_package_vanilla_does_not_list_is_not_searched(self) -> None:
        rules = HEADER + "r1,T,,AddBarEvent,,,\n"
        with resolved_temp_dir() as root:
            found = _run(_mod(root, rules), _core(root, packages=VANILLA_PACKAGES[:1]))
        self.assertEqual(_commands(found), ["AddBarEvent"])

    def test_no_vanilla_core_reports_nothing(self) -> None:
        with resolved_temp_dir() as root:
            self.assertEqual(_run(_mod(root, CTB_RULES), None), [])

    def test_a_rules_csv_that_is_not_utf8_is_still_read(self) -> None:
        with resolved_temp_dir() as root:
            mod = _mod(root, HEADER)
            (mod / "data" / "campaign" / "rules.csv").write_bytes((HEADER + 'r1,T,,"Nex_RebellionActions main",caf\u2019,,\n').encode("cp1252"))
            found = _run(mod, _core(root))
        self.assertEqual(_commands(found), ["Nex_RebellionActions"])


if __name__ == "__main__":
    unittest.main()
