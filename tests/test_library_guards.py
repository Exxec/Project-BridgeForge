"""How a mod plugin asks for a library before it uses it, and ways that only look like asking (ROADMAP-3 106.3, second review 2026-12-31)."""
from __future__ import annotations

import unittest

from bridgeforge import fixers
from bridgeforge.scan.scan_library_guards import CERTAIN, GUARDED, UNCLEAR, library_calls_outside_guard
from bridgeforge.scan.scan_library_users import LIBRARY_PROBE_MARKERS
from bridgeforge.scan.scanner import scan_mod
from tests.support import resolved_temp_dir, write_text as _write

ON = 'Global.getSettings().getModManager().isModEnabled("shaderLib")'
OTHER = ON.replace("shaderLib", "swp")
USE = "ShaderLib.init();"
FLAG = f"boolean on = {ON};\n"
ASKED = {  # name: (body of onApplicationLoad, other members)
    "helper called in guard": (f"if ({ON}) {{ initShaders(); }}", f"private void initShaders() {{ {USE} }}"),
    "helper of a helper": (f"if ({ON}) a();", f"void a() {{ b(); }}\nvoid b() {{ {USE} }}"),
    "nested class helper": (f"if ({ON}) {{ Shaders.go(); }}", f"static class Shaders {{ static void go() {{ {USE} }} }}"),
    "negated flag leaves": (f"boolean missing = !{ON};\nif (missing) return;\n{USE}", ""),
    "negated flag": (f"boolean missing = !{ON};\nif (!missing) {{ {USE} }}", ""),
    "flag set inside the check": (f"if ({ON}) {{ shiny = true; }}\nif (shiny) {{ {USE} }}", "static boolean shiny = false;"),
    "flag and setting": (f"{FLAG}boolean use = on && setting;\nif (use) {{ {USE} }}", ""),
    "copied field": (f"boolean use = this.on;\nif (use) {{ {USE} }}", f"boolean on = {ON};"),
    "field of the class by name": (f"if (MyPlugin.on) {USE}", f"static {FLAG}"),
    "flag compared with null": (f"if (graphicsLib != null) {USE}", ""),
    "null first": (f"if (null == graphicsLib) return;\n{USE}", ""),
    "case": (f"{FLAG}switch (x) {{ case 1: if (on) {USE} break; }}", ""),
    "for each": (f"{FLAG}for (Object o : all) if (on) {USE}", ""),
    "counting loop": (f"{FLAG}for (int i = 0; i < 3; i++) if (on) {USE}", ""),
    "two ifs": (f"{FLAG}if (x) if (on) {USE}", ""),
    "negated choice": (f"{FLAG}x = !on ? null : ShaderLib.a();", ""),
    "choice in an argument": (f"{FLAG}go(1, on ? ShaderLib.a() : null);", ""),
    "asked outside the parentheses": (f"{FLAG}x = on && (a || ShaderLib.a());", ""),
    "else chain": (f"if (!{ON}) {{ log(); }} else if (x) {{ {USE} }} else {{ {USE} }}", ""),
    "else chain without braces": (f"if (!{ON}) log(); else if (x) {USE} else {USE}", ""),
    "not both": (f"if (!(x && {ON})) return;\n{USE}", ""),
    "library named in a string": (f'if (!{ON}) {{ log.info("Get ShaderLib."); }} else {{ {USE} }}', ""),
    "sentence end in a string": (f'if ({ON}) log.info("a; " + ShaderLib.a());', ""),
    "brace in a string": (f'if ({ON}) {{ log.info("}}"); {USE} }}', ""),
    "brace character": (f"if ({ON}) {{ c = '}}'; {USE} }}", ""),
    "lambda": (f"if ({ON}) {{ run(() -> {{ {USE} }}); }}", ""),
    "lambda without braces": (f"if ({ON}) run(() -> ShaderLib.init());", ""),
    "anonymous class": (f"if ({ON}) {{ add(new Runnable() {{ public void run() {{ {USE} }} }}); }}", ""),
    "while": (f"while ({ON}) {{ {USE} break; }}", ""),
    "continue": (f"for (Object o : all) {{ if (!{ON}) continue; {USE} }}", ""),
    "compared with true": (f"if ({ON} == true) {{ {USE} }}", ""),
    "false first": (f"if (false == {ON}) return;\n{USE}", ""),
    "inside an else": (f"if (x) {{ }} else {{ if ({ON}) {{ {USE} }} }}", ""),
    "two errors caught": (f"try {{ {USE} }} catch (RuntimeException | LinkageError e) {{ }}", ""),
    "outer try catches": (f"try {{ try {{ {USE} }} finally {{ x(); }} }} catch (Throwable t) {{ }}", ""),
    "returned": (f"return {ON} && ShaderLib.a();", ""),
    "static block": ("", f"static {{ if ({ON}) {{ {USE} }} }}"),
    "flag given later": (f"boolean on;\non = mods.isModEnabled(\"shaderLib\");\nif (on) {USE}", ""),
    "method that answers": (f"if (shaders()) {USE}", f"private static boolean shaders() {{ if ({ON}) return true; return false; }}"),
}
NOT_FOLLOWED = {  # a person reads these: the library may be needed, or the check may be one this scan does not understand
    "leaves only sometimes": (f"if (!{ON}) {{ if (x) return; }}\n{USE}", ""),
    "wrong side of a choice": (f"{FLAG}x = on ? null : ShaderLib.a();", ""),
    "or": (f"if (x || y && {ON}) {{ {USE} }}", ""),
    "or in a choice": (f"{FLAG}go(on || x ? ShaderLib.a() : null);", ""),
    "and then or": (f"{FLAG}x = on && a || ShaderLib.a();", ""),
    "inverted flag": (f"boolean missing = !{ON};\nif (missing) {{ {USE} }}", ""),
    "flag set again": (f"{FLAG}on = true;\nif (on) {USE}", ""),
    "in a catch": (f"try {{ x(); }} catch (Throwable t) {{ {USE} }}", ""),
    "a lambda that leaves": (f"run(() -> {{ if (!{ON}) return; }});\n{USE}", ""),
    "another way into the switch": (f"switch (x) {{ case 1: if (!{ON}) break; case 2: {USE} }}", ""),
    "another mod": (f"if ({OTHER}) {{ {USE} }}", ""),
    "an unknown condition": (f"if (x) {{ {USE} }}", ""),
    "leaves for a reason unknown": (f"if (!ready()) return;\n{USE}", ""),
    "helper called for a reason unknown": ("if (x) go();", f"void go() {{ {USE} }}"),
    "helper that asks something else": ("go();", f"void go() {{ if (x) {{ {USE} }} }}"),
    "helper no one here calls": ("", f"public static void go() {{ {USE} }}"),
    "a chain that only asks second": (f"if (x) {{ }} else if (!{ON}) {{ return; }}\n{USE}", ""),
    "anonymous class in the plugin": ("", f"Object o = new Runnable() {{ public void run() {{ {USE} }} }};"),
}
UNASKED = {
    "plain": (USE, ""),
    "array": ("Object[] a = { ShaderLib.a() };", ""),
    "after a try": (f"try {{ x(); }} catch (Throwable t) {{ }}\n{USE}", ""),
    "a try that catches something else": (f"try {{ {USE} }} catch (RuntimeException e) {{ }}", ""),
    "in a synchronized block": (f"synchronized (this) {{ {USE} }}", ""),
    "asked in another method": (USE, f"void a() {{ if (!{ON}) return; }}"),
    "leaves the loop": (f"for (;;) {{ if (!{ON}) break; }}\n{USE}", ""),
    "leaves the switch": (f"switch (a) {{ case 1: if (!{ON}) break; }}\n{USE}", ""),
    "helper called": ("go();", f"void go() {{ {USE} }}"),
    "helper called by both": (f"if ({ON}) go();\ngo();", f"void go() {{ {USE} }}"),
    "static block": ("", f"static {{ {USE} }}"),
    "field": ("", "static Object o = ShaderLib.a();"),
    "after the guarded block": (f"if ({ON}) {{ log(); }}\n{USE}", ""),
}


def _plugin(body: str, more: str) -> str:
    return ("package p;\nimport org.dark.shaders.util.ShaderLib;\npublic class MyPlugin extends BaseModPlugin {\n"
            f"{more}\npublic void onApplicationLoad() {{\n{body}\n}}\n}}\n")


class AnswerTests(unittest.TestCase):
    def test_each_way_of_asking(self) -> None:
        for answer, shapes in ((GUARDED, ASKED), (UNCLEAR, NOT_FOLLOWED), (CERTAIN, UNASKED)):
            for name, shape in shapes.items():
                with self.subTest(name):
                    self.assertEqual(library_calls_outside_guard(_plugin(*shape), "GraphicsLib", "shaderLib", LIBRARY_PROBE_MARKERS["GraphicsLib"]), answer)

    def test_only_a_method_the_game_calls_is_certain(self) -> None:
        text = _plugin(USE, "").replace("onApplicationLoad", "onSomething")
        self.assertEqual(library_calls_outside_guard(text, "GraphicsLib", "shaderLib", LIBRARY_PROBE_MARKERS["GraphicsLib"]), UNCLEAR)

    def test_an_if_left_open_does_not_end_the_scan(self) -> None:
        for body in ("if (x", "}}}} if (on) {", "x = a ? b : c : ShaderLib.a();", "foo(ShaderLib.a("):
            with self.subTest(body):
                self.assertIn(library_calls_outside_guard(_plugin(body, ""), "GraphicsLib", "shaderLib", ()), (GUARDED, UNCLEAR, CERTAIN))


class FixerTests(unittest.TestCase):
    def test_the_fixer_requires_the_library_only_when_a_call_is_plainly_unasked(self) -> None:
        asks = f"if ({ON}) {{ log(); }}\n"
        cases = ((ASKED["helper called in guard"], "optional-library-integration", []),
                 ((asks + NOT_FOLLOWED["an unknown condition"][0], ""), "undeclared-library-dependency", ["guard:present", "guard-not-followed:src/p/MyPlugin.java"]),
                 ((asks + USE, ""), "undeclared-library-dependency", ["probe-present-but-unguarded-use:src/p/MyPlugin.java"]))
        with resolved_temp_dir() as root:
            for index, (shape, finding, evidence) in enumerate(cases):
                with self.subTest(finding=finding, evidence=evidence):
                    mod = root / str(index)
                    _write(mod / "mod_info.json", '{"id":"m","name":"M","version":"1","gameVersion":"0.98.5a-RC10"}')
                    _write(mod / "src" / "p" / "MyPlugin.java", _plugin(*shape))
                    found = [f for f in scan_mod(mod).findings if f.id in ("optional-library-integration", "undeclared-library-dependency")]
                    self.assertEqual([f.id for f in found], [finding])
                    self.assertEqual([e for e in found[0].evidence if e.startswith(("guard", "probe"))], evidence)
                    if index < 2:
                        with self.assertRaises(fixers.FixerError):
                            fixers._fix_undeclared_library_dependency(mod, {})
                    else:
                        self.assertEqual(len(fixers._fix_undeclared_library_dependency(mod, {})), 1)


if __name__ == "__main__":
    unittest.main()
