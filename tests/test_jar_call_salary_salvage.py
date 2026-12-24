"""jar-call-signature-changed, ROADMAP-3 item 100.22 (owner 2026-12-19): Misc.getOfficerSalary's two drifts and
BaseSalvageSpecial.setExtraSalvage's rename, rewritten in a jar's bytecode and run under the verifier on the new core."""
from __future__ import annotations

import json
import subprocess
import unittest
import zipfile
from pathlib import Path

from bridgeforge.fixers import FixerError, apply_fix, compute_fix
from bridgeforge.scanner import scan_mod
from tests.support import javac_path, resolved_temp_dir
from tests.test_jar_linkage import _compile, _jar

_API = "com/fs/starfarer/api/"
_PERSON = {_API + "characters/PersonAPI.java": "package com.fs.starfarer.api.characters; public interface PersonAPI { boolean merc(); }"}
_MISC_HEAD = "package com.fs.starfarer.api.util; import com.fs.starfarer.api.characters.PersonAPI; public class Misc {\n"
_MISC_MERC = "  public static boolean isMercenary(PersonAPI p) { return p.merc(); }\n"
OLD_SALARY = {**_PERSON, _API + "util/Misc.java": _MISC_HEAD + _MISC_MERC
              + "  public static float getOfficerSalary(PersonAPI officer) { return getOfficerSalary(officer, isMercenary(officer)); }\n"
              + "  public static float getOfficerSalary(PersonAPI officer, boolean mercenary) { return mercenary ? 20f : 1f; } }"}
# RC10's shapes (Misc.java 4511-4515): the two-argument boolean is checkIfInPopulatedSystem; the four-argument form records its
# arguments so the run can show what each rewritten call passed.
NEW_MISC = (_MISC_HEAD + _MISC_MERC + "  public static String got = \"\";\n"
            "  public static float getOfficerSalary(PersonAPI officer, boolean checkIfInPopulatedSystem) {\n"
            "    return getOfficerSalary(officer, isMercenary(officer), checkIfInPopulatedSystem, true); }\n"
            "  public static float getOfficerSalary(PersonAPI officer, boolean mercenary, boolean checkIfInPopulatedSystem,\n"
            "      boolean checkActive) { got += mercenary + \",\" + checkIfInPopulatedSystem + \",\" + checkActive + \";\"; return 0f; } }")
NEW_SALARY = {**_PERSON, _API + "util/Misc.java": NEW_MISC}
SALARY_MOD = {"mod/Pay.java": ("package mod; import com.fs.starfarer.api.characters.PersonAPI; import com.fs.starfarer.api.util.Misc;\n"
                               "public class Pay { public static void main(String[] x) throws Exception {\n"
                               "    PersonAPI merc = () -> true;\n"
                               "    Misc.getOfficerSalary(merc);\n"           # RC8: (merc, isMercenary(merc))
                               "    Misc.getOfficerSalary(merc, false);\n"    # RC8: mercenary = false
                               "    System.out.println(Misc.class.getField(\"got\").get(null)); } }")}

_SALVAGE = _API + "impl/campaign/rulecmd/salvage/special/BaseSalvageSpecial.java"
_CARGO = {_API + "campaign/CargoAPI.java": "package com.fs.starfarer.api.campaign; public interface CargoAPI {}",
          _API + "campaign/rules/MemoryAPI.java": "package com.fs.starfarer.api.campaign.rules; public interface MemoryAPI {}"}
_SALVAGE_HEAD = ("package com.fs.starfarer.api.impl.campaign.rulecmd.salvage.special; import com.fs.starfarer.api.campaign.CargoAPI;"
                 " import com.fs.starfarer.api.campaign.rules.MemoryAPI; public class BaseSalvageSpecial {\n")
# 0.9.1a (jaghaimo/starsector-api 12408ff): a static setExtraSalvage(cargo, memory, expire) and an instance one (protected there).
OLD_SALVAGE = {**_CARGO, _SALVAGE: _SALVAGE_HEAD + "  public static void setExtraSalvage(CargoAPI c, MemoryAPI m, float e) {}\n"
                                                  "  public void setExtraSalvage(CargoAPI c) {} }"}
# RC10: the static one is addExtraSalvage with the same descriptor; the instance one became addTempExtraSalvage.
NEW_SALVAGE = {**_CARGO, _SALVAGE: _SALVAGE_HEAD + "  public static String got = \"\";\n"
                                                  "  public static void addExtraSalvage(CargoAPI c, MemoryAPI m, float e) { got = \"add \" + e; }\n"
                                                  "  public void addTempExtraSalvage(CargoAPI c) {} }"}
SALVAGE_MOD = {"mod/World.java": ("package mod; import com.fs.starfarer.api.impl.campaign.rulecmd.salvage.special.BaseSalvageSpecial;\n"
                                  "public class World { public static void main(String[] x) throws Exception {\n"
                                  "    BaseSalvageSpecial.setExtraSalvage(null, null, -1);\n"
                                  "    System.out.println(BaseSalvageSpecial.class.getField(\"got\").get(null)); } }"),
               "mod/Special.java": ("package mod; import com.fs.starfarer.api.impl.campaign.rulecmd.salvage.special.BaseSalvageSpecial;\n"
                                    "public class Special { void give() { new BaseSalvageSpecial().setExtraSalvage(null); } }")}


def _api_source_zip(core: Path, sources: dict[str, str]) -> None:
    with zipfile.ZipFile(core / "starfarer.api.zip", "w") as archive:
        for name, text in sources.items():
            archive.writestr(name, text)


class SalarySalvageRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _setup(self, root: Path, old: dict, new: dict, mod_source: dict, *, zip_sources: dict | None = None,
               game_version: str = "0.95.1a-RC6") -> tuple[Path, Path, Path]:
        old_classes = _compile(self.javac, root / "oldbuild", old)
        new_classes = _compile(self.javac, root / "newbuild", new)
        _jar(old_classes, root / "old" / "starfarer.api.jar")
        _jar(new_classes, root / "new" / "starfarer.api.jar")
        if zip_sources is not None:
            _api_source_zip(root / "new", zip_sources)
        mod = root / "mod"
        _jar(_compile(self.javac, root / "modbuild", mod_source, classpath=old_classes), mod / "jars" / "m.jar")
        (mod / "mod_info.json").write_text(json.dumps({"id": "m", "name": "m", "version": "1", "gameVersion": game_version,
                                                       "jars": ["jars/m.jar"]}), encoding="utf-8")
        return mod, new_classes, old_classes

    def _run(self, mod: Path, new_classes: Path, main: str) -> subprocess.CompletedProcess:
        java = Path(self.javac).with_name("java.exe" if Path(self.javac).suffix else "java")
        sep = ";" if Path(self.javac).suffix else ":"
        return subprocess.run([str(java), "-Xverify:all", "-cp", f"{mod / 'jars' / 'm.jar'}{sep}{new_classes}", main],
                              capture_output=True, text=True, check=False)

    def test_officer_salary_both_forms_keep_rc8_meaning_and_a_rescan_is_clean(self) -> None:
        """getOfficerSalary (P)F and (P,Z)F both become the four-argument form with RC8's values; neither rewrite feeds the other."""
        with resolved_temp_dir() as root:
            mod, new_classes, _ = self._setup(root, OLD_SALARY, NEW_SALARY, SALARY_MOD, zip_sources={_API + "util/Misc.java": NEW_MISC})
            before = [f for f in scan_mod(mod, vanilla_core=root / "new").findings if f.id.startswith("jar-")]
            on_rc8 = [f.id for f in scan_mod(mod, vanilla_core=root / "old").findings if f.id.startswith("jar-")]
            apply_fix(compute_fix(mod, "jar-call-signature-changed", {"vanilla_core": root / "new"}))
            after = [f.id for f in scan_mod(mod, vanilla_core=root / "new").findings if f.id.startswith("jar-")]
            with self.assertRaises(FixerError):  # a second apply has nothing left to change
                compute_fix(mod, "jar-call-signature-changed", {"vanilla_core": root / "new"})
            run = self._run(mod, new_classes, "mod.Pay")
        self.assertEqual([f.id for f in before], ["jar-call-signature-changed"])
        self.assertEqual(len(before[0].evidence), 2)
        self.assertEqual(on_rc8, [])
        self.assertEqual(after, [])
        self.assertEqual(run.returncode, 0, run.stderr)
        # (merc) -> mercenary from isMercenary, no populated-system or inactive multiplier; (merc, false) -> mercenary false.
        self.assertEqual(run.stdout.strip(), "true,false,false;false,false,false;")

    def test_a_mod_made_for_the_new_build_keeps_its_two_argument_call(self) -> None:
        """A mod whose author declared 0.98.5a means checkIfInPopulatedSystem: only the removed one-argument call is rewritten."""
        with resolved_temp_dir() as root:
            mod, new_classes, _ = self._setup(root, OLD_SALARY, NEW_SALARY, SALARY_MOD, zip_sources={_API + "util/Misc.java": NEW_MISC},
                                              game_version="0.98.5a-RC9")
            before = [f for f in scan_mod(mod, vanilla_core=root / "new").findings if f.id == "jar-call-signature-changed"]
            apply_fix(compute_fix(mod, "jar-call-signature-changed", {"vanilla_core": root / "new"}))
            run = self._run(mod, new_classes, "mod.Pay")
        self.assertEqual(len(before), 1)
        self.assertEqual(len(before[0].evidence), 1)
        self.assertNotIn("changed meaning", before[0].evidence[0])
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "true,false,false;true,false,true;")  # the second call is RC10's own forward

    def test_the_source_twin_asks_the_same_question_of_the_mods_build(self) -> None:
        from unittest import mock

        from bridgeforge.signature_rewrites import rewrite, suspects

        text = "class E { float f(PersonAPI p) { return Misc.getOfficerSalary(p, true) + Misc.getOfficerSalary(p); } }"
        with resolved_temp_dir() as root, mock.patch("bridgeforge.signature_rewrites._gate_open", return_value=True):
            for name, version, calls in (("old", "0.98a-RC8", 2), ("new", "0.98.5a-RC9", 1), ("bare", None, 1)):
                with self.subTest(version=version):
                    (root / name).mkdir()
                    (root / name / "mod_info.json").write_text(json.dumps({"id": "m", **({"gameVersion": version} if version else {})}), encoding="utf-8")
                    self.assertEqual([rule for _l, rule, _s, _e in suspects(text, root, root / name)], ["getOfficerSalary"] * calls)
                    made = rewrite(text, text, root, root / name)[0]
                    self.assertEqual("getOfficerSalary(p, true, false, false)" in made, calls == 2)
            self.assertEqual(len(suspects(text, root)), 1)  # no mod given: a changed meaning is never assumed

    def test_target_impact_names_the_fixer_for_a_call_that_only_changed_meaning(self) -> None:
        from bridgeforge.target_impact import gated_fixers, mod_impact

        only_meaning = {"mod/Pay.java": "package mod; import com.fs.starfarer.api.util.Misc; public class Pay { "
                                        "public static float pay(com.fs.starfarer.api.characters.PersonAPI p) { return Misc.getOfficerSalary(p, false); } }"}
        with resolved_temp_dir() as root:
            mod, _new, _old = self._setup(root, OLD_SALARY, NEW_SALARY, only_meaning, zip_sources={_API + "util/Misc.java": NEW_MISC})
            _api_source_zip(root / "old", {_API + "util/Misc.java": OLD_SALARY[_API + "util/Misc.java"]})
            record = mod_impact(mod, root / "old", root / "new", [])
            self.assertEqual((record["verdict"], record["linkage"], record["fixers_only"]), ("REVIEW", [], False))
            self.assertEqual([call["class"] for call in record["meaning_calls"]], ["m.jar!mod/Pay.class"])
            # A static import in source or a method reference in a jar is beyond the fixers, so the review line stays.
            self.assertEqual(len(record["next"]), 2)
            self.assertIn("jar-call-signature-changed", record["next"][0])
            self.assertTrue(record["next"][1].startswith("after the fixers, review parameter-meaning-changed"))
            self.assertEqual(mod_impact(mod, root / "new", root / "new", [])["verdict"], "CLEAN")  # no difference between these two
            self.assertEqual(gated_fixers(mod, record, root / "new"), ["jar-call-signature-changed"])
            info = json.loads((mod / "mod_info.json").read_text(encoding="utf-8"))
            (mod / "mod_info.json").write_text(json.dumps({**info, "gameVersion": "0.98.5a-RC9"}), encoding="utf-8")
            newer = mod_impact(mod, root / "old", root / "new", [])
        self.assertEqual(newer["meaning_calls"], [])
        self.assertTrue(newer["next"][0].startswith("review parameter-meaning-changed"))

    def test_the_author_version_comes_from_original_before_a_stamped_working_copy(self) -> None:
        from bridgeforge.jar_call_rewrites import mod_made_before

        with resolved_temp_dir() as root:
            working, original = root / "ws" / "working", root / "ws" / "original" / "Mod"
            for folder, version in ((working, "0.98.5a-RC10"), (original, "0.95.1a-RC6")):
                folder.mkdir(parents=True)
                (folder / "mod_info.json").write_text(json.dumps({"id": "m", "gameVersion": version}), encoding="utf-8")
            (root / "plain").mkdir()
            (root / "plain" / "mod_info.json").write_text(json.dumps({"id": "m", "gameVersion": "0.98a-RC8"}), encoding="utf-8")
            (root / "bare").mkdir()
            (root / "bare" / "mod_info.json").write_text(json.dumps({"id": "m"}), encoding="utf-8")
            self.assertTrue(mod_made_before(working, "0.98.5a"))
            sandbox = root / "ws" / "scratch" / "escalations" / "p" / "attempt-1" / "working"
            archived, kept = root / "Done" / "Mod" / "Mod", root / "Done" / "Mod" / "original" / "Mod"
            for folder, version in ((sandbox, "0.98.5a-RC10"), (archived, "0.98.5a-RC10"), (kept, "0.95.1a-RC6")):
                folder.mkdir(parents=True)
                (folder / "mod_info.json").write_text(json.dumps({"id": "m", "gameVersion": version}), encoding="utf-8")
            self.assertTrue(mod_made_before(sandbox, "0.98.5a"))
            self.assertTrue(mod_made_before(archived, "0.98.5a"))
            from bridgeforge.recipe_trial import _private_copy

            self.assertTrue(mod_made_before(_private_copy(working, root / "trial", "slot"), "0.98.5a"))
            self.assertTrue(mod_made_before(root / "plain", "0.98.5a"))
            self.assertFalse(mod_made_before(root / "plain", "0.98a"))
            self.assertFalse(mod_made_before(root / "bare", "0.98.5a"))  # nothing declared: the rule stays closed

    def test_an_unreadable_jar_does_not_stop_the_scan_with_the_meaning_gate_open(self) -> None:
        with resolved_temp_dir() as root:
            mod, _, _ = self._setup(root, OLD_SALARY, NEW_SALARY, SALARY_MOD, zip_sources={_API + "util/Misc.java": NEW_MISC})
            (mod / "jars" / "bad.jar").write_bytes(b"PK\x03\x04 not a jar")
            info = json.loads((mod / "mod_info.json").read_text(encoding="utf-8"))
            (mod / "mod_info.json").write_text(json.dumps({**info, "jars": ["jars/bad.jar", "jars/m.jar"]}), encoding="utf-8")
            found = [f.id for f in scan_mod(mod, vanilla_core=root / "new").findings if f.id == "jar-call-signature-changed"]
        self.assertEqual(found, ["jar-call-signature-changed"])

    def test_the_meaning_gate_needs_the_targets_source_to_rename_the_boolean(self) -> None:
        """The (P,Z)F descriptor exists on both cores, so only the target's starfarer.api.zip can open the meaning gate."""
        from bridgeforge.jar_call_rewrites import active_rules

        renamed_back = NEW_MISC.replace("boolean checkIfInPopulatedSystem) {", "boolean mercenary) {")
        for label, zip_sources, expected in (("no source zip", None, False),
                                             ("boolean still named mercenary", {_API + "util/Misc.java": renamed_back}, False),
                                             ("boolean renamed", {_API + "util/Misc.java": NEW_MISC}, True)):
            with self.subTest(label), resolved_temp_dir() as root:
                self._setup(root, OLD_SALARY, NEW_SALARY, SALARY_MOD, zip_sources=zip_sources)
                names = [r.name for r in active_rules(root / "new")]
                on_old = [r.name for r in active_rules(root / "old")]
            self.assertEqual("getOfficerSalaryMeaning" in names, expected)
            self.assertIn("getOfficerSalary", names)  # the one-argument form is gated on descriptors alone
            self.assertEqual([n for n in on_old if n.startswith("getOfficerSalary")], [])

    def test_set_extra_salvage_is_renamed_only_for_the_static_descriptor(self) -> None:
        with resolved_temp_dir() as root:
            mod, new_classes, _ = self._setup(root, OLD_SALVAGE, NEW_SALVAGE, SALVAGE_MOD)
            before = {(f.id, f.file.split("!", 1)[1]) for f in scan_mod(mod, vanilla_core=root / "new").findings if f.id.startswith("jar-")}
            apply_fix(compute_fix(mod, "jar-call-signature-changed", {"vanilla_core": root / "new"}))
            after = {(f.id, f.file.split("!", 1)[1]) for f in scan_mod(mod, vanilla_core=root / "new").findings if f.id.startswith("jar-")}
            run = self._run(mod, new_classes, "mod.World")
        self.assertEqual(before, {("jar-call-signature-changed", "mod/World.class"), ("jar-linkage-unresolved", "mod/Special.class")})
        self.assertEqual(after, {("jar-linkage-unresolved", "mod/Special.class")})  # the instance form is not this rule's
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "add -1.0")

    def test_appended_values_are_checked_before_java_runs(self) -> None:
        from bridgeforge.bytecode.bytecode import append_constant_argument

        with resolved_temp_dir() as root:
            source = root / "A.class"
            source.write_bytes(b"\xca\xfe\xba\xbe")
            for constant in ("false,", ",false", "false,maybe", "false,static:a/B:c:(La/P;)Z", "static:a/B:c:(La/P;)Z;x",
                             "static:a/B::(La/P;)Z", "getter:getLevel:()I:1,false"):
                with self.subTest(constant=constant), self.assertRaises(ValueError):
                    append_constant_argument(source, root / "B.class", "o/O", "m", "(La/P;)V", 184, "(La/P;ZZ)V", constant, 1)


class RenamedMethodTests(unittest.TestCase):
    def test_a_descriptor_keyed_rename_matches_only_its_descriptor(self) -> None:
        from bridgeforge.bytecode.jar_batch import renamed_method

        owner = _API + "impl/campaign/rulecmd/salvage/special/BaseSalvageSpecial"
        static = f"(L{_API}campaign/CargoAPI;L{_API}campaign/rules/MemoryAPI;F)V"
        self.assertEqual(renamed_method(owner, "setExtraSalvage", static), "addExtraSalvage")
        self.assertIsNone(renamed_method(owner, "setExtraSalvage", f"(L{_API}campaign/CargoAPI;)V"))
        # A name-only entry still matches any descriptor.
        portrait = _API + "impl/campaign/events/OfficerManagerEvent"
        self.assertEqual(renamed_method(portrait, "pickPortrait", "(La;Lb;)Ljava/lang/String;"), "pickPortraitPreferNonDuplicate")

    def test_the_source_rename_counts_arguments_for_a_descriptor_keyed_entry(self) -> None:
        from bridgeforge.bytecode.jar_batch import rename_source_calls

        owner = _API + "impl/campaign/rulecmd/salvage/special/BaseSalvageSpecial"
        static = f"(L{_API}campaign/CargoAPI;L{_API}campaign/rules/MemoryAPI;F)V"
        text = ("BaseSalvageSpecial.setExtraSalvage(cargo, e.getMemoryWithoutUpdate(), -1);\n"
                "BaseSalvageSpecial.setExtraSalvage(cargo);\n")
        renamed = rename_source_calls(text, {(owner, "setExtraSalvage", static): "addExtraSalvage"})
        self.assertEqual(renamed, ("BaseSalvageSpecial.addExtraSalvage(cargo, e.getMemoryWithoutUpdate(), -1);\n"
                                   "BaseSalvageSpecial.setExtraSalvage(cargo);\n"))


if __name__ == "__main__":
    unittest.main()
