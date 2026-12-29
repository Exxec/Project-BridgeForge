"""ROADMAP-3 106.3, review area 3 (2026-12-28): inherited game members and JDK interfaces in the linkage checks."""
from __future__ import annotations

import unittest
from pathlib import Path

from bridgeforge.linkage import missing_interface_methods, reference_text, unresolved_references
from tests.support import javac_path, resolved_temp_dir
from tests.test_jar_linkage import _compile, _jar

_BASE = "com/fs/starfarer/api/combat/BaseMod.java"
_HOOK = "com/fs/starfarer/api/combat/Hook.java"
_PKG = "package com.fs.starfarer.api.combat; "
OLD = {_BASE: _PKG + "public class BaseMod { public int flag; public void gone() {} public void table(int w) {} public void kept() {} }",
       _HOOK: _PKG + "public interface Hook { void hit(int a, BaseMod b); boolean isIt(); }"}
NEW = {_BASE: _PKG + "public class BaseMod { public Object table(int w) { return null; } public void kept() {} }",
       _HOOK: _PKG + "public interface Hook { void hit(int a, Object result, BaseMod b); boolean isIt(); }"}
LIB = {"lib/LibBase.java": "package lib; public class LibBase { public void fromLib() {} }"}
MOD = {
    "data/Mid.java": "package data; public class Mid extends com.fs.starfarer.api.combat.BaseMod { public void own() {} }",
    "data/Calls.java": "package data; public class Calls extends Mid implements java.io.Serializable {\n"
                       "  void go() { gone(); table(1); kept(); own(); toString(); flag = 2; } }",
    "data/ViaLib.java": "package data; public class ViaLib extends lib.LibBase { void go() { fromLib(); } }",
    "data/ViaJdk.java": "package data; public class ViaJdk extends Thread { void go() { interrupt(); } }",
    "data/MaybeJdk.java": "package data; public abstract class MaybeJdk extends Mid implements java.util.Collection<String> { void go() { stream(); } }",
    "data/OnlyMod.java": "package data; public class OnlyMod { static void help() {} void go() { help(); } }",
}
HOOKS = {
    "data/Plain.java": "package data; import com.fs.starfarer.api.combat.*; public class Plain implements Hook {\n"
                       "  public void hit(int a, BaseMod b) {} public boolean isIt() { return true; } }",
    "data/Saved.java": "package data; import com.fs.starfarer.api.combat.*; public class Saved implements Hook, java.io.Serializable, Runnable {\n"
                       "  public void run() {} public void hit(int a, BaseMod b) {} public boolean isIt() { return true; } }",
    "data/FromLib.java": "package data; import com.fs.starfarer.api.combat.*; public class FromLib extends lib.LibBase implements Hook {\n"
                         "  public void hit(int a, BaseMod b) {} public boolean isIt() { return true; } }",
}


class LinkageReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _build(self, root: Path, sources: dict[str, str]) -> tuple[Path, Path, Path]:
        """(the old core, the new core, the mod's jar), the mod built against the old core and the library."""
        old = _compile(self.javac, root / "a", {**OLD, **LIB})
        _jar(_compile(self.javac, root / "o", OLD), root / "oldcore" / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "b", NEW), root / "newcore" / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "c", sources, classpath=old), root / "m.jar")
        return root / "oldcore", root / "newcore", root / "m.jar"

    def test_an_inherited_game_member_called_on_this_is_judged(self) -> None:
        with resolved_temp_dir() as root:
            old, new, jar = self._build(root, MOD)
            before, after = unresolved_references([jar], old), unresolved_references([jar], new)
        self.assertEqual(before, {})
        # Not kept(), own() or toString(), and nothing whose hierarchy leaves the mod and the core or never reaches it.
        self.assertEqual(list(after), ["m.jar!data/Calls.class"])
        problems = {p["name"]: p for p in after["m.jar!data/Calls.class"]}
        self.assertEqual(sorted(problems), ["flag", "gone", "table"])
        self.assertEqual(reference_text(problems["gone"]), "data.Calls.gone()V inherited from com.fs.starfarer.api.combat.BaseMod")
        self.assertTrue(problems["table"]["return_type_only"])
        self.assertEqual(problems["table"]["candidates"], ["(I)Ljava/lang/Object;"])

    def test_a_class_two_jars_hold_has_the_members_of_both(self) -> None:
        kept = {"data/Own.java": "package data; public class Own extends com.fs.starfarer.api.combat.BaseMod { static void left() {} }",
                "data/Uses.java": "package data; class Uses { void go() { Own.left(); } }"}
        changed = {"data/Own.java": "package data; public class Own extends com.fs.starfarer.api.combat.BaseMod { }"}
        with resolved_temp_dir() as root:
            _old, new, jar = self._build(root, kept)
            _jar(_compile(self.javac, root / "d", changed, classpath=root / "a" / "classes"), root / "first.jar")
            self.assertEqual(unresolved_references([root / "first.jar", jar], new), {})

    def test_a_jdk_interface_beside_the_games_does_not_stop_the_check(self) -> None:
        with resolved_temp_dir() as root:
            old, new, jar = self._build(root, HOOKS)
            before, after = missing_interface_methods([jar], old), missing_interface_methods([jar], new)
        self.assertEqual(before, {})
        missing = ["com/fs/starfarer/api/combat/Hook.hit(ILjava/lang/Object;Lcom/fs/starfarer/api/combat/BaseMod;)V"]
        # FromLib's library superclass could supply the method: unknown, so not named.
        self.assertEqual(after, {"m.jar!data/Plain.class": missing, "m.jar!data/Saved.class": missing})


if __name__ == "__main__":
    unittest.main()
