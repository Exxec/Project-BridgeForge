"""The repairs of the ninth review of the package root (106.3, 2027-01-01): one test per fault the two reviewers found."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import auto_open, check_impact, mods_compat
from bridgeforge.hullmod_state import used_only_in
from bridgeforge.interface import export_patch
from bridgeforge.library_registry import load_library_registry
from bridgeforge.migrate import build_plan
from bridgeforge.models import TargetProfile
from bridgeforge.new_game_generic import run_pages
from bridgeforge.saved_object_scan import entity_fields, saved_object_findings
from bridgeforge.scan.scanner import scan_mod
from bridgeforge.standing_acceptance import accepts
from bridgeforge.workspace import checkpoint, create_workspace, rollback, workspace_paths
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_new_game_generic import DARK, bmp

LIBRARY = "undeclared-library-dependency"
INFO = '{"id": "m", "name": "M", "version": "1", "gameVersion": "0.98.5a-RC10"}'


class LibraryUseTests(unittest.TestCase):
    """Which mods the owner's rule for safely checked libraries (SA-104.72) covers."""
    PLUGIN = 'package p; public class Plugin extends BaseModPlugin {{ static boolean on = Global.getSettings().getModManager().isModEnabled("{0}"); {1} }}\n'
    USER = "package p;\nimport org.dark.shaders.distortion.DistortionShader;\npublic class User { void a() { DistortionShader.addDistortion(null); } }\n"
    CALLER = "package p; class Caller {{ void b() {{ {} new User().a(); }} }}\n"

    def _finding(self, files: dict[str, str]):
        with resolved_temp_dir() as root:
            for name, text in {"mod_info.json": INFO, **files}.items():
                _write(root / name, text)
            return next(f for f in scan_mod(root).findings if f.id == LIBRARY)

    def _accepted(self, finding) -> bool:
        return accepts({"id": finding.id, "classification": finding.classification, "evidence": finding.evidence})

    def test_a_use_only_checked_callers_lead_to_is_accepted(self) -> None:
        found = self._finding({"src/p/Plugin.java": self.PLUGIN.format("shaderLib", ""), "src/p/User.java": self.USER,
                               "src/p/Caller.java": self.CALLER.format("if (hasShaderLib)")})
        self.assertEqual([e for e in found.evidence if e.startswith(("guard", "unchecked"))], ["guard:present"])
        self.assertTrue(self._accepted(found))

    def test_a_use_one_unchecked_way_leads_to_is_named_and_asked_about(self) -> None:
        ways = {"an unchecked caller": {"src/p/Caller.java": self.CALLER.format("")}, "nobody": {},
                "the game, by a table": {"src/p/Caller.java": self.CALLER.format("if (hasShaderLib)"),
                                         "data/hullmods/hull_mods.csv": "name,id,script\nX,x,p.User\n"}}
        for name, files in ways.items():
            with self.subTest(name):
                found = self._finding({"src/p/Plugin.java": self.PLUGIN.format("shaderLib", ""), "src/p/User.java": self.USER, **files})
                self.assertIn("unchecked-use:src/p/User.java", found.evidence)
                self.assertIn("read src/p/User.java", found.explanation)
                self.assertFalse(self._accepted(found))

    def test_a_guard_covers_only_what_stands_behind_it(self) -> None:
        plugin, guarded = self.PLUGIN.format("shaderLib", ""), "if (hasShaderLib)"
        user = self.USER
        twice = self.CALLER.format("if (hasShaderLib)").replace("class Caller {", "class Caller { void c() { new User().a(); }")
        unchecked = {
            "another method of a checked file": {"Caller": twice},
            "another method of the plugin": {"Plugin": self.PLUGIN.format("shaderLib", "public void onNewGame() { new User().a(); }")},
            "two classes that only name each other": {"User": user.replace("void a()", "Helper h; void a()"), "Helper": "package p; class Helper { User u; }\n"},
            "an import": {"Plugin": plugin.replace("p; ", "p;\nimport p.User;\n", 1)},
            "a string": {"Plugin": self.PLUGIN.format("shaderLib", 'String s = "User";')},
            "a catch around something else": {"User": user.replace("{ Dist", "{ try { foo(); } catch (Throwable t) { } Dist")}}
        checked = {
            "every call": {"Caller": self.CALLER.format(guarded)},
            "a helper method called behind it": {"Caller": "package p; class Caller { void b() { if (hasShaderLib) { go(); } } void go() { new User().a(); } }\n"},
            "an early return": {"Caller": self.CALLER.format("if (!hasShaderLib) return;")},
            "a catch around the call": {"User": user.replace("{ Dist", "{ try { Dist").replace("null);", "null); } catch (NoClassDefFoundError t) { }")},
            "a catch around the caller": {"Caller": "package p; class Caller { void b() { try { new User().a(); } catch (Throwable t) { } } }\n"}}
        for accepted, cases in ((False, unchecked), (True, checked)):
            for name, files in cases.items():
                with self.subTest(name):
                    found = self._finding({f"src/p/{one}.java": text for one, text in {"Plugin": plugin, "User": user, **files}.items()})
                    self.assertEqual(self._accepted(found), accepted, found.evidence)

    def test_nexerelins_older_name_is_a_flag_for_it(self) -> None:
        plugin = 'package p; public class Plugin { static boolean isExerelin = Global.getSettings().getModManager().isModEnabled("nexerelin"); void a() { new User().a(); } }\n'
        for condition, accepted in (("Plugin.isExerelin && ", True), ("", False)):
            user = f"package p;\nimport exerelin.campaign.SectorManager;\npublic class User {{ void a() {{ if ({condition}SectorManager.getCorvusMode()) b(); }} }}\n"
            self.assertEqual(self._accepted(self._finding({"src/p/Plugin.java": plugin, "src/p/User.java": user})), accepted)

    def test_either_of_two_files_of_one_class_may_be_the_user(self) -> None:
        found = self._finding({"src/p/Plugin.java": self.PLUGIN.format("shaderLib", ""), "data/p/User.java": self.USER,
                               "src/p/User.java": "package p; public class User { void a() { } }\n"})
        self.assertIn("unchecked-use:data/p/User.java", found.evidence)

    def test_what_only_the_library_loads_is_no_unchecked_use(self) -> None:
        listener = "package p;\nimport org.dark.shaders.util.ShaderAPI;\npublic class User implements ShaderAPI { }\n"
        found = self._finding({"src/p/Plugin.java": self.PLUGIN.format("shaderLib", ""), "src/p/User.java": listener})
        self.assertTrue(self._accepted(found), found.evidence)

    def test_a_mod_plugin_is_started_by_the_game_whoever_names_it(self) -> None:
        plugin = "package p;\nimport org.dark.shaders.util.ShaderLib;\npublic class Main extends BaseModPlugin { void x() { ShaderLib.init(); } }\n"
        found = self._finding({"src/p/Plugin.java": self.PLUGIN.format("shaderLib", "Main m;"), "src/p/Main.java": plugin})
        self.assertIn("unchecked-use:src/p/Main.java", found.evidence)

    def test_a_console_command_runs_only_with_the_console(self) -> None:
        command = "package p;\nimport org.lazywizard.console.Console;\npublic class {} {{ void a() {{ Console.showMessage(1); }} }}\n"
        found = self._finding({"src/p/Plugin.java": self.PLUGIN.format("lw_console", ""), "src/p/Cmd.java": command.format("Cmd"),
                               "src/p/Other.java": command.format("Other"), "data/console/commands.csv": "command,class,tags,syntax,help\nc,p.Cmd,,,\n"})
        self.assertEqual([e for e in found.evidence if e.startswith("unchecked")], ["unchecked-use:src/p/Other.java"])

    def test_a_method_that_hands_the_answer_on_keeps_the_library_undeclared(self) -> None:
        helper = 'package p; class Mods { static boolean shader() { return Global.getSettings().getModManager().isModEnabled("shaderLib"); } }\n'
        found = self._finding({"src/p/Mods.java": helper, "src/p/User.java": self.USER.replace("{ Dist", "{ if (!Mods.shader()) return; Dist")})
        self.assertIn("guard:present", found.evidence)

    def test_a_check_for_another_mod_is_no_check_for_this_library(self) -> None:
        user = self.USER.replace("void a() {", 'void a() { if (Global.getSettings().getModManager().isModEnabled("nexerelin")) return;')
        for text in (user, user.replace('"nexerelin"', "SHADER_ID")):
            found = self._finding({"src/p/User.java": text})
            self.assertIn("guard:present", found.evidence)  # not a case for the automatic fixer either
            self.assertIn("unchecked-use:src/p/User.java", found.evidence)
            self.assertFalse(self._accepted(found))

    def test_the_plugins_own_unchecked_call_is_named(self) -> None:
        plugin = self.PLUGIN.format("shaderLib", "public void onApplicationLoad() { ShaderLib.init(); }").replace("p; ", "p;\nimport org.dark.shaders.util.ShaderLib;\n", 1)
        found = self._finding({"src/p/Plugin.java": plugin, "src/p/User.java": self.USER, "src/p/Caller.java": self.CALLER.format("if (hasShaderLib)")})
        self.assertIn("unchecked-use:src/p/Plugin.java", found.evidence)


class RepairTests(unittest.TestCase):
    def setUp(self) -> None:
        context = resolved_temp_dir()
        self.root = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def test_a_field_a_listener_reads_every_frame_is_shared_state(self) -> None:
        for name, body in (("direct", "x += 1;"), ("listener", "s.addListener(new AdvanceableListener() { public void advance(float t) { x += t; } });"),
                           ("lambda", "s.run(t -> x += t);"), ("braces", "s.run(t -> { x += t; });"),
                           ("direct", "s.each(v -> v.go()); x += 1;"), ("direct", "s.each(v -> { v.go(); }); x += 1;"), ("direct", "log(\"a -> b\"); x += 1;"),
                           ("direct", "if (a) { } else if (b) { x += 1; }"), ("direct", "switch (1) { case 1 -> x += 1; default -> x += 2; }")):
            with self.subTest(name):
                self.assertEqual(used_only_in("class H {\n float x = 0;\n public void apply(S s) { " + body + " } }", "x", "apply"), name == "direct")

    def test_a_wildcard_target_is_never_written(self) -> None:
        _write(self.root / "source" / "mod_info.json", json.dumps({"id": "m", "gameVersion": "0.95a"}))
        for target, planned in (("0.98.x", 0), ("0.98.5a-RC10", 1)):
            with self.subTest(target):
                plan = build_plan(create_workspace(self.root / "source", self.root / target), TargetProfile(target, 17))
                self.assertEqual(len(plan["migrations"]), planned)
                self.assertEqual(any("wildcard" in c["reason"] for c in plan["conflicts"]), not planned)

    def test_an_exported_patch_shows_the_working_copy_as_it_is_now(self) -> None:
        _write(self.root / "source" / "mod_info.json", "one\n")
        (self.root / "source" / "my file.txt").write_bytes(b"a\x0cb\r\nc\r\n")
        (self.root / "source" / "a.png").write_bytes(b"\xff\x00")
        workspace = create_workspace(self.root / "source", self.root / "ws")
        working = workspace_paths(workspace)[1]
        checkpoint(workspace, "before", "test")
        _write(working / "mod_info.json", "two")
        (working / "a.png").write_bytes(b"\xff\x01")
        _write(working / "new.txt", "n")
        _write(working / "reports" / "r.md", "ours")
        (working / "my file.txt").write_bytes(b"a\x0cb\r\nd\r\n")
        output = export_patch(workspace, self.root / "patch")
        self.assertIn("-one\n+two\n\\ No newline at end of file\n", (output / "modernization.diff").read_text(encoding="utf-8"))
        self.assertIn(b"+++ b/my file.txt\t\n@@ -1,2 +1,2 @@\n a\x0cb\r\n-c\r\n+d\r\n", (output / "modernization.diff").read_bytes())
        readme = (output / "README.md").read_text(encoding="utf-8")
        self.assertIn("- changed, not UTF-8 text: a.png\n- added: new.txt\n", readme)
        self.assertNotIn("r.md", readme)
        _write(workspace / "patches" / "modernization.diff", "what was applied once\n")
        rollback(workspace, "before")
        with self.assertRaisesRegex(ValueError, "Nothing to export"):
            export_patch(workspace, self.root / "patch2")

    def test_a_library_registry_that_is_a_list_is_refused(self) -> None:
        _write(self.root / "r.json", "[]")
        with self.assertRaisesRegex(ValueError, "Unsupported library registry"):
            load_library_registry(self.root / "r.json")

    def _mods(self) -> Path:
        _write(self.root / "core" / "data" / "campaign" / "industries.csv", "id,plugin\n")
        _write(self.root / "mods" / "A" / "mod_info.json", INFO)
        return self.root / "mods"

    def test_mods_compat_names_json_it_could_not_read(self) -> None:
        mods = self._mods()
        _write(mods / "A" / "data" / "config" / "settings.json", "{ not json ]")
        record = mods_compat.mod_hooks(mods / "A", {}, set())
        self.assertEqual(record["unread"], ["data/config/settings.json: not readable as the game's JSON"])
        _write(mods / "A" / "mod_info.json", "[1]")
        self.assertIn("mod_info.json: not readable as the game's JSON", mods_compat.mod_hooks(mods / "A", {}, set())["unread"])

    def test_mods_compat_reads_everything_again_with_other_checks_or_another_core(self) -> None:
        mods, headers = self._mods(), []
        real = mods_compat.Checkpoint
        with mock.patch.object(mods_compat, "Checkpoint", lambda path, header: headers.append(header) or real(path, header)):
            for checks, core in (("a", "1"), ("b", "1"), ("b", "2")):
                with mock.patch.object(mods_compat, "scanner_identity", return_value=checks), mock.patch.object(mods_compat, "core_game_version", return_value=core):
                    mods_compat.mods_compat(mods, self.root / "core", self.root / "out", quiet=True)
        self.assertEqual(len({json.dumps(header) for header in headers}), 3)

    def test_mods_compat_goes_on_past_a_folder_it_cannot_list(self) -> None:
        with mock.patch.object(mods_compat, "mod_stamp", side_effect=PermissionError("locked")), \
                mock.patch.object(mods_compat, "mod_hooks", side_effect=PermissionError("locked")):
            result = mods_compat.mods_compat(self._mods(), self.root / "core", self.root / "out", quiet=True)
        self.assertIn("locked", json.dumps(result))

    def test_mods_compat_reads_a_mod_again_when_it_changed_since_the_stop(self) -> None:
        mods, read = self._mods(), []
        _write(mods / "B" / "mod_info.json", INFO)
        real = mods_compat.mod_hooks

        def hooks(mod: Path, *rest):
            read.append(mod.name)
            if stop and mod.name == "B":
                raise KeyboardInterrupt
            return real(mod, *rest)

        with mock.patch.object(mods_compat, "mod_hooks", hooks):
            stop = True
            with self.assertRaises(KeyboardInterrupt):
                mods_compat.mods_compat(mods, self.root / "core", self.root / "out", quiet=True)
            read.clear()
            with self.assertRaises(KeyboardInterrupt):
                mods_compat.mods_compat(mods, self.root / "core", self.root / "out", quiet=True)
            self.assertEqual(read, ["B"])  # A did not change: taken over
            _write(mods / "A" / "mod_info.json", INFO.replace('"1"', '"22"'))
            stop = False
            read.clear()
            mods_compat.mods_compat(mods, self.root / "core", self.root / "out", quiet=True)
        self.assertEqual(read, ["A", "B"])

    def test_a_themed_confirm_button_is_clicked(self) -> None:
        purple = (90, 20, 110)
        page, clicks = bmp([(0.6, 0.8, 0.75, 0.84, purple)], DARK), []
        for fills in ((), (purple,)):
            clicks.clear()
            run_pages(lambda x, y: clicks.append((round(x, 2), round(y, 2))), lambda _s: None, lambda: page, lambda: False, max_pages=1, fills=fills)
            self.assertEqual((0.67, 0.82) in clicks or (0.68, 0.82) in clicks, bool(fills), clicks)

    def test_a_drawable_string_is_known_by_its_own_import(self) -> None:
        text = "import org.lazywizard.lazylib.ui.{};\nclass F {{ void t(DrawableString s) {{ s.appendText(\"x\"); }} }}"
        for imported, found in (("LazyFont.DrawableString", 1), ("LazyFont.*", 1), ("LazyFont", 0)):
            _write(self.root / "m" / "mod_info.json", INFO)
            _write(self.root / "m" / "src" / "F.java", text.format(imported))
            self.assertEqual(sum(f.id == "lazylib-drawable-string-appendText" for f in scan_mod(self.root / "m").findings), found, imported)

    def test_a_script_that_keeps_another_fleet_is_reported(self) -> None:
        use = "class U { void a(CampaignFleetAPI fleet) { fleet.addScript(new Hunt(fleet, l.get(0))); } }\n"
        for other, reported in (("String s", 0), ("MarketAPI m", 0), ("CampaignFleetAPI prey", 1), ("SectorEntityToken prey", 1)):
            with self.subTest(other):
                script = f"class Hunt implements EveryFrameScript {{ CampaignFleetAPI target; Hunt(CampaignFleetAPI f, {other}) {{ }} }}\n"
                self.assertEqual(len(saved_object_findings({"U.java": use + script})), reported)
        body = "class A { private CampaignFleetAPI fleet = find(1, 2), prey = null; Map<String, MarketAPI> held; int a, b; }"
        self.assertEqual(entity_fields(body, body.index("{"), len(body)), ["CampaignFleetAPI fleet", "CampaignFleetAPI prey", "Map<String MarketAPI> held"])

    def test_check_impact_counts_only_what_revive_would_ask(self) -> None:
        found = [{"id": LIBRARY, "classification": "REVIEW", "evidence": ["library:X", "guard:present"]},
                 {"id": LIBRARY, "classification": "REVIEW", "evidence": ["library:X"]},
                 {"id": check_impact.COMPILE_NOT_RUN[0] if isinstance(check_impact.COMPILE_NOT_RUN, (tuple, list)) else next(iter(check_impact.COMPILE_NOT_RUN)),
                  "classification": "UNKNOWN", "evidence": []}]
        with mock.patch("bridgeforge.revive._scan", return_value=found):
            self.assertEqual(check_impact._open_ids(self.root, LIBRARY, None), [LIBRARY, found[2]["id"]])

    def test_auto_open_leaves_out_what_a_standing_rule_or_the_source_finding_covers(self) -> None:
        rows = [{"id": LIBRARY, "classification": "REVIEW", "file": "mod_info.json", "evidence": ["library:X", *more]} for more in (["guard:present"], [])]
        rows += [{"id": LIBRARY, "classification": "REVIEW", "file": name, "evidence": ["library:Y"]} for name in ("jars/src/p/A.java", "jars/m.jar!p/A.class")]
        _write(self.root / "scan.json", json.dumps({"findings": rows}))
        self.assertEqual(auto_open.open_auto_findings(self.root, self.root / "scan.json"), rows[1:3])

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "Windows PowerShell only")
    def test_the_kit_launcher_passes_every_argument_on(self) -> None:
        script = Path(check_impact.__file__).parent / "kit_resources" / "BridgeForge.ps1"
        shutil.copy2(script, self.root / "BridgeForge.ps1")
        _write(self.root / "python.cmd", "@echo ARGS %*\r\n@exit /b 0\r\n")
        _write(self.root / "other.cmd", "@echo OTHER %*\r\n@exit /b 0\r\n")
        environment = {**os.environ, "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"}
        for said, before in (("ARGS", []), ("OTHER", ["-Python", str(self.root / "other.cmd")])):
            run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.root / "BridgeForge.ps1"), *before,
                                  "scan", "X", "-o", "out", "--json"], capture_output=True, text=True, env=environment, timeout=60)
            self.assertIn(f"{said} -m bridgeforge scan X -o out --json", run.stdout, run.stderr)


if __name__ == "__main__":
    unittest.main()
