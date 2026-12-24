"""ROADMAP-3 95.8: which indexed mods a new game version touches, looked up in the atlas, agrees with `target-impact`'s linkage."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import unittest
from pathlib import Path

from bridgeforge.atlas import atlas
from bridgeforge.atlas.atlas_links import version_impact
from bridgeforge.cli import main
from bridgeforge.target_impact import target_impact
from tests.support import javac_path, resolved_temp_dir
from tests.test_target_impact import _PKG, _compile, _jar, _mod

OLD = {
    _PKG + "ShipAPI.java": "package com.fs.starfarer.api.combat; public interface ShipAPI { boolean isIgnored(); }",
    _PKG + "Config.java": "package com.fs.starfarer.api.combat; public class Config { public Config() {} public int size; }",
    _PKG + "Tip.java": "package com.fs.starfarer.api.combat; public interface Tip { void table(); void same(); }",
    _PKG + "SubTip.java": "package com.fs.starfarer.api.combat; public interface SubTip extends Tip { }",
    _PKG + "Plugin.java": "package com.fs.starfarer.api.combat; public interface Plugin { void run(); }",
    _PKG + "BasePlugin.java": "package com.fs.starfarer.api.combat; public class BasePlugin implements Plugin { public void run() {} }",
    _PKG + "Gone.java": "package com.fs.starfarer.api.combat; public class Gone { public static void go() {} }",
    _PKG + "Util.java": "package com.fs.starfarer.api.combat; public class Util { public static void old() {} public static void kept() {} }",
}
NEW = {
    **{k: v for k, v in OLD.items() if not k.endswith("Gone.java")},
    _PKG + "Config.java": "package com.fs.starfarer.api.combat; public class Config { public Config(int n) {} public long size; }",
    _PKG + "Tip.java": "package com.fs.starfarer.api.combat; public interface Tip { Object table(); void same(); }",
    _PKG + "Plugin.java": "package com.fs.starfarer.api.combat; public interface Plugin { void run(); int cost(); }",
    _PKG + "BasePlugin.java": "package com.fs.starfarer.api.combat; public class BasePlugin implements Plugin { public void run() {} public int cost() { return 1; } }",
    _PKG + "Util.java": "package com.fs.starfarer.api.combat; public class Util { public static void kept() {} public static void kept(int n) {} }",
}
IMPORT = "import com.fs.starfarer.api.combat.*;\n"
MODS = {
    "breaker": {"b/B.java": f"package b; {IMPORT}public class B {{ int m(SubTip t) {{ t.table(); Gone.go(); return new Config().size; }} }}"},
    "fine": {"f/F.java": f"package f; {IMPORT}public class F extends BasePlugin {{ void m(Tip t) {{ t.same(); Util.kept(); }} }}"},
    "plugs": {"p/Base.java": f"package p; {IMPORT}public abstract class Base implements Plugin {{ }}",
              "p/P.java": "package p; public class P extends Base { public void run() {} }"},
    "heir": {"h/H.java": f"package h; {IMPORT}public class H extends Gone {{ }}"},
}


class VersionImpactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.javac = javac_path()
        if self.javac is None:
            self.skipTest("no JDK found")

    def _built(self, root: Path) -> tuple[Path, Path, Path, Path]:
        old_classes = _compile(self.javac, root / "oldbuild", OLD)
        old, new = root / "old" / "starsector-core", root / "new" / "starsector-core"
        _jar(old_classes, old / "starfarer.api.jar")
        _jar(_compile(self.javac, root / "newbuild", NEW), new / "starfarer.api.jar")
        for name, sources in MODS.items():
            _mod(root / "mods", name, {"id": name}, _compile(self.javac, root / "build" / name, sources, classpath=old_classes))
        script = _mod(root / "mods", "script", {"id": "script"}, None)
        (script / "data/scripts").mkdir(parents=True)
        (script / "data/scripts/S.java").write_text(
            "package data.scripts;\nimport com.fs.starfarer.api.combat.Util;\nclass S { void m() { Util.old(); Util.kept(); } }\n", encoding="utf-8")
        db = root / "atlas.sqlite"
        atlas.build_atlas([root / "mods"], db, quiet=True)
        return old, new, root / "mods", db

    def test_the_lookup_agrees_with_target_impact(self) -> None:
        with resolved_temp_dir() as root:
            old, new, mods, db = self._built(root)
            exact = target_impact([mods], old, new)
            shutil.rmtree(mods)  # a lookup: the mods themselves are not read again
            with contextlib.closing(atlas.connect(db)) as conn:
                found = version_impact(conn, old, new)
                back = version_impact(conn, new, new)
        self.assertEqual({m["mod"] for m in found["mods"] if m["BREAKS"]},
                         {r["mod"].split("/")[1] for r in exact["records"] if r["linkage"]})
        changes = {m["change"].removeprefix(_PKG.replace("/", ".")): [u["mod"] for u in m["mods"]] for m in found["members"] if m["level"] == "BREAKS"}
        api = _PKG.replace("/", ".")
        self.assertEqual(changes, {f"{api}SubTip.table()V".removeprefix(api): ["breaker"], f"class {api}Gone is gone": ["breaker", "heir"],
                                   "Config.<init>()V": ["breaker"], "Config.size": ["breaker"]})
        checks = {m["change"]: [u["mod"] for u in m["mods"]] for m in found["members"] if m["level"] == "CHECK"}
        self.assertEqual(checks, {f"implement {api}Plugin.cost()I": ["plugs"], f"loose script: {api}Util.old": ["script"]})
        self.assertEqual((found["indexed"], back["members"], back["mods"]), (5, [], []))

    def test_the_command_prints_and_an_older_atlas_is_refused(self) -> None:
        with resolved_temp_dir() as root:
            old, new, _mods, db = self._built(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db)]), 0)
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db), "--json", "--limit", "1"]), 0)
            text, data = out.getvalue().split("\n{", 1)
            self.assertIn("5 mod(s) indexed: 2 use something that is gone, 2 more to check", text)
            self.assertEqual(len(json.loads("{" + data)["mods"]), 4)  # --json is never cut
            with contextlib.closing(atlas.connect(db)) as conn, conn:
                conn.execute("DELETE FROM census WHERE area = 'link'")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(main(["atlas", "version-impact", str(old), str(new), "--db", str(db)]), 2)
            self.assertIn("atlas build", err.getvalue())


if __name__ == "__main__":
    unittest.main()
