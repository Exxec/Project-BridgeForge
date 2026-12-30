"""`library-users` (ROADMAP-3 128.4): who uses what of a library, and whom a new version of it breaks.

One library in two versions and one small mod per way to break; most ways are from the review of 2026-12-29, run on a JVM there."""
from __future__ import annotations

import functools
import io
import json
import subprocess
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from bridgeforge.cli import main
from bridgeforge.library_users import CHECKPOINT_NAME, LibraryUsersError, library_jar, library_users
from tests.support import javac_path, resolved_temp_dir
from tests.support import write_text as _write

# class: (its body in the old version, in the new one). `%` stands for the class's own name; None: it is not there.
LIBRARY: dict[str, tuple[str | None, str | None]] = {
    "Tools": ("class % { public static int make(String a) { return 1; } public static int make(int a) { return 1; } public static int spare() { return 1; } }",
              "class % { public static int make(int a) { return 1; } }"),
    "Base": ("abstract class % { public void tick(float t) { } public int size() { return 1; } protected int kept; }",) * 2,
    "Flip": ("class % { public int size() { return 1; } }", "class % { public static int size() { return 1; } }"),
    "Child": ("class % extends Base { }", "class % { }"),
    "Role": ("interface % { }",) * 2,
    "Actor": ("class % implements Role { }", "class % { }"),
    "Concrete": ("abstract class % { public void tick() { } }", "abstract class % { public abstract void tick(); }"),
    "Defaults": ("interface % { default void t() { } }", "interface % { void t(); }"),
    "Needs": ("interface % { void need(); }",) * 2,
    "Grown": ("interface % { }", "interface % extends Needs { }"),
    "Call": ("interface % { int call(); }", "interface % { int invoke(); }"),
    "Run": ("class % { public static void go(Call c) { } }",) * 2,
    "Gone": ("class % { }", None),
    "Final": ("class % { }", "class % { public final void foo() { } }"),
    "Moved": ("class % extends Parent { public int size() { return 2; } }", "class % extends Parent { }"),
    "Parent": ("class % { public int size() { return 1; } }",) * 2,
    "Field": ("class % { public static int V = 1; public static int other = 1; }", "class % { public static int other = 1; }"),
    "Made": ("class % { public Made(int a) { } }", "class % { public Made(String a) { } }"),
    "Outer": ("class % { public static class In { public void go() { } } public interface Face { } }",
              "class % { public static class In { } public interface Face { void duty(); } }"),
    "Maker": ("class % { public static Thing get() { return null; } }",) * 2,
    "Thing": ("class % { public void work() { } }", "class % { }"),
    "Mid": ("abstract class % extends Low { }",) * 2,
    "Low": ("abstract class % { }", "abstract class % { public abstract void lowDuty(); }"),
    "Widened": ("abstract class % { protected void t() { } }", "abstract class % { public void t() { } }"),
    "Same": ("class % { public static int fine() { return 1; } }",) * 2,
}
# mod: (its class, what the new version breaks of it)
COMPILED: dict[str, tuple[str, list[str]]] = {
    "Caller": ('int x = lib.Tools.make("a");', ["lib.Tools.make(String) is gone"]),
    "Other": ("int x = lib.Tools.make(3);", []),
    "MethodRef": ("java.util.function.IntSupplier f() { return lib.Tools::spare; }", ["lib.Tools.spare() is gone"]),
    "Static": ("int x = new lib.Flip().size();", ["lib.Flip.size() is now static"]),
    "LostParent": ("int x = new lib.Child().size();", ["lib.Base.size() is gone", "lib.Child is no longer a lib.Base"]),
    "LostRole": ("lib.Role x(Object o) { return (lib.Role) (Object) new lib.Actor(); }", ["lib.Actor is no longer a lib.Role"]),
    "NowAbstract": ("extends lib.Concrete", ["lib.Concrete.tick() must be implemented"]),
    "NowNoDefault": ("implements lib.Defaults", ["lib.Defaults.t() must be implemented"]),
    "HasIt": ("implements lib.Defaults { public void t() { } }", []),
    "NewParent": ("implements lib.Grown", ["lib.Needs.need() must be implemented"]),
    "Lambda": ("void f() { lib.Run.go(() -> 1); }", ["lib.Call.call() is gone", "lib.Call.invoke() must be implemented"]),
    "Array": ("Object f(Object o) { return (lib.Gone[]) o; }", ["lib.Gone is gone"]),
    "ByName": ('Object f() throws Exception { return Class.forName("lib.Gone"); }', ["lib.Gone is gone"]),
    "Overrides": ("extends lib.Final { public void foo() { } }", ["lib.Final.foo() is final and cannot be overridden"]),
    "MovedUp": ("int x = new lib.Moved().size();", []),
    "Narrow": ("extends lib.Widened { protected void t() { } }", []),
    "Heir": ("extends lib.Base { public void tick(float t) { kept = 2; } }", []),
    "Nobody": ('String s = "see lib.Tools"; int size() { return 1; } int y = size();', []),
}
LOOSE: dict[str, tuple[dict[str, str], list[str]]] = {
    "LCall": ({"A": "import lib.*;\npublic class A { char q = '\"'; int x = Tools.make(1); String s = \"a\"; }"}, ["lib.Tools.make(String) is gone"]),
    "LStatic": ({"A": "import static lib.Tools.*;\npublic class A { int x = spare(); }"}, ["lib.Tools.spare() is gone"]),
    "LField": ({"A": "public class A { int x = lib.Field.V; }"}, ["lib.Field.V is gone"]),
    "LNew": ({"A": "public class A { Object x = new lib.Made(1); }"}, ["lib.Made.new Made(int) is gone"]),
    "LNested": ({"A": "import lib.Outer;\npublic class A { void f() { new Outer.In().go(); } }"}, ["lib.Outer$In.go() is gone"]),
    "LFace": ({"A": "public class A implements lib.Outer.Face { }"}, ["lib.Outer$Face.duty() must be implemented"]),
    "LMid": ({"A": "public class A extends lib.Mid { }"}, ["lib.Low.lowDuty() must be implemented"]),
    "LChain": ({"A": "public class A { void f() { lib.Maker.get().work(); } }"}, ["lib.Thing.work() is gone"]),
    "LOwn": ({"A": "public class A extends lib.Child { }", "B": "public class B { int x = new A().size(); }"}, ["lib.Base.size() is gone", "lib.Child is no longer a lib.Base"]),
    "LFine": ({"A": "public class A { int x = lib.Same.fine(); }"}, []),
    "LComment": ({"A": '// lib.Tools.make(1)\npublic class A { String s = "see lib.Tools"; /* new lib.Gone() */ }'}, []),
}


def _source(name: str, body: str) -> str:
    if not body.startswith(("extends", "implements")):
        body = f"{{ {body} }}"
    return f"package m; public class {name} {body if '{' in body else body + ' { }'}"


def _javac(folder: Path, sources: dict[str, str], classpath: Path | None = None) -> Path:
    for name, text in sources.items():
        _write(folder / name, text)
    options = ["-cp", str(classpath)] if classpath else []
    done = subprocess.run([str(javac_path()), "-encoding", "UTF-8", "--release", "17", "-proc:none", *options, "-d", str(folder / "out"), *(str(folder / name) for name in sources)],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return folder / "out"


def _pack(classes: list[Path], root: Path, jar: Path) -> None:
    jar.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(jar, "w") as archive:
        for made in sorted(classes):
            archive.write(made, made.relative_to(root).as_posix())


def _mod(folder: Path, mod_id: str, *jars: str, **more: object) -> Path:
    _write(folder / "mod_info.json", json.dumps({"id": mod_id, "name": mod_id, "version": "1", "jars": list(jars), **more}))
    return folder


@functools.cache
def _built() -> bytes:
    """Both versions of the library and the compiled mods as a zip: three javac runs for all of the tests."""
    with resolved_temp_dir() as root:
        for number, folder in enumerate(("lib", "new")):
            sources = {f"lib/{name}.java": f"package lib; public {bodies[number]}".replace("%", name) for name, bodies in LIBRARY.items() if bodies[number]}
            out = _javac(root / f"{folder}-build", sources)
            _pack(list(out.rglob("*.class")), out, _mod(root / folder, "thelib", "jars/lib.jar") / "jars/lib.jar")
        out = _javac(root / "mods-build", {f"m/{name}.java": _source(name, body) for name, (body, _) in COMPILED.items()}, root / "lib/jars/lib.jar")
        for name in COMPILED:
            _pack([out / f"m/{name}.class"], out, _mod(root / "Done" / name / name, name.lower(), "jars/m.jar") / "jars/m.jar")
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            for folder in ("lib", "new", "Done"):
                for path in sorted((root / folder).rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(root).as_posix())
    return packed.getvalue()


def _world(root: Path) -> tuple[Path, Path, Path]:
    """(the library's folder, a new version's folder, Done/)."""
    with zipfile.ZipFile(io.BytesIO(_built())) as archive:
        archive.extractall(root)
    return root / "lib", root / "new", root / "Done"


def _scripts(done: Path, name: str, scripts: dict[str, str]) -> None:
    folder = _mod(done / name / name, name.lower())
    for script, text in scripts.items():
        _write(folder / f"data/scripts/{script}.java", f"package data.scripts;\n{text}")


def _run(*arguments: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(argument) for argument in arguments])
    return code, out.getvalue(), err.getvalue()


def _broken(result: dict) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for row in result["affected"]:
        for mod in row["mods"]:
            found.setdefault(mod.split("/")[1], []).append(row["what"])
    return found


@unittest.skipIf(javac_path() is None, "no javac")
class LibraryUsersTests(unittest.TestCase):
    maxDiff = None

    def test_every_way_a_new_version_breaks_a_compiled_mod(self) -> None:
        with resolved_temp_dir() as root:
            library, new, done = _world(root)
            result = library_users(library, [done], new)
            code, text, _ = _run("library-users", library, done, "--against", new, "--quiet", "--jobs", "1")
            same, _, _ = _run("library-users", library, done, "--against", library, "--quiet", "--jobs", "1")
        self.assertEqual(_broken(result), {name: broken for name, (_, broken) in COMPILED.items() if broken})
        self.assertIn("lib.Outer$In.go() is gone", result["changes"])  # said, though nobody uses it
        self.assertEqual((code, same), (1, 0))
        self.assertIn("lib.Tools.make(String) is gone: test Done/Caller again", text)
        self.assertNotIn("Done/Nobody", [mod["mod"] for mod in result["users"]])

    def test_every_way_a_new_version_breaks_a_loose_script(self) -> None:
        with resolved_temp_dir() as root:
            library, new, _ = _world(root)
            for name, (scripts, _broken_by) in LOOSE.items():
                _scripts(root / "Loose", name, scripts)
            _write(_mod(root / "Loose/Src/Src", "src") / "src/data/scripts/C.java", "package data.scripts;\npublic class C { int x = lib.Tools.spare(); }")
            result = library_users(library, [root / "Loose"], new)
        self.assertEqual(_broken(result), {name: broken for name, (_, broken) in LOOSE.items() if broken})
        self.assertEqual({mod["mod"].split("/")[1] for mod in result["users"]}, set(LOOSE) - {"LComment"})

    def test_each_use_is_filed_under_the_class_that_declares_it(self) -> None:
        with resolved_temp_dir() as root:
            library, _, done = _world(root)
            result = library_users(library, [done])
        by_mod = {mod["mod"].split("/")[1]: mod for mod in result["users"]}
        self.assertEqual(list(by_mod["Caller"]["members"]), ["lib.Tools.make(String)"])
        self.assertIn("lib.Base.size()", by_mod["LostParent"]["members"])  # called on Child, declared in Base
        self.assertEqual(list(by_mod["Heir"]["extends"]), ["lib.Base"])
        self.assertEqual(by_mod["Heir"]["members"]["lib.Base.tick(float)"], ["m.jar!m/Heir (overrides)"])
        self.assertIn("lib.Base.kept", by_mod["Heir"]["members"])
        self.assertIsNone(result["affected"])

    def test_data_two_jars_and_a_call_this_version_already_lacks(self) -> None:
        with resolved_temp_dir() as root:
            library, new, done = _world(root)
            _write(_mod(done / "Data/Data", "data") / "data/config/settings.json", '{"plugins":{"hook":"lib.Gone"}}')
            two = _mod(done / "Two/Two", "two", "jars/z.jar", "jars/a.jar")
            for jar, name in (("z", "Caller"), ("a", "MethodRef")):  # whichever is read first, both count
                _write(two / f"jars/{jar}.txt", "")
                (two / f"jars/{jar}.jar").write_bytes((done / name / name / "jars/m.jar").read_bytes())
            addon = _mod(done / "Addon/Addon", "addon", dependencies=[{"id": "heir"}])
            result = library_users(library, [done], new)
            back = library_users(new, [done])
            self.assertTrue(addon.is_dir())
        broken = _broken(result)
        self.assertEqual(broken["Data"], ["lib.Gone is gone"])
        self.assertEqual(broken["Two"], ["lib.Tools.make(String) is gone", "lib.Tools.spare() is gone"])
        self.assertEqual(result["depend_on_a_user"], {"Done/Addon": ["Done/Heir"]})
        missing = {mod["mod"]: list(mod["missing"]) for mod in back["users"] if mod["missing"]}
        self.assertEqual(missing["Done/Caller"], ["lib.Tools.make(String)"])

    def test_the_library_is_not_its_own_user_and_a_mod_with_a_copy_still_is_one(self) -> None:
        with resolved_temp_dir() as root:
            library, new, done = _world(root)
            old_jar = (library / "jars/lib.jar").read_bytes()
            _write(_mod(done / "TheLib/TheLib", "thelib", "jars/lib.jar") / "jars/x.txt", "")
            (done / "TheLib/TheLib/jars/lib.jar").write_bytes((new / "jars/lib.jar").read_bytes())  # another version
            _write(_mod(done / "Bundler/Bundler", "bundler", "jars/m.jar", "jars/lib.jar") / "jars/x.txt", "")
            (done / "Bundler/Bundler/jars/lib.jar").write_bytes(old_jar)
            (done / "Bundler/Bundler/jars/m.jar").write_bytes((done / "Caller/Caller/jars/m.jar").read_bytes())
            script = _mod(done / "Script/Script", "script")
            _write(script / "lib/Tools.java", "package lib;\npublic class Tools { public static int spare() { return Same.fine(); } }")  # as Xenoargh-FX-Core
            result = library_users(library, [done], new)
            alone = root / "alone/lib.jar"
            alone.parent.mkdir()
            alone.write_bytes(old_jar)
            by_jar = library_users(alone, [done / "Bundler"], new)
        self.assertEqual(result["the_library_itself"], ["Done/TheLib"])
        self.assertEqual(sorted(result["own_copies"]), ["Done/Bundler", "Done/Script"])
        self.assertEqual(_broken(result)["Bundler"], ["lib.Tools.make(String) is gone"])
        self.assertNotIn("Script", _broken(result))
        self.assertEqual((by_jar["the_library_itself"], len(by_jar["affected"])), ([], 1))

    def test_what_cannot_be_read_is_named_and_never_reads_as_no_use(self) -> None:
        with resolved_temp_dir() as root:
            library, new, done = _world(root)
            (done / "Other/Other/jars/m.jar").write_bytes(b"not a jar")
            (done / "Array/Array/jars/m.jar").unlink()
            _write(_mod(done / "Data/Data", "data") / "data/config/settings.json", '{"plugins":{"h":"lib.Gone"} ]]{{')
            few = [done / name for name in ("Other", "MovedUp", "Array", "Data")]
            code, text, err = _run("library-users", library, *few, "--quiet", "--jobs", "1")
            clean, _, _ = _run("library-users", library, *few, "--against", new, "--quiet", "--jobs", "1", "--max-unread-share", "1")
            _write(root / "bad.jar", "not a jar")
            refused, _, why = _run("library-users", root / "bad.jar", done, "--quiet")
            (root / "empty").mkdir()
            empty, _, _ = _run("library-users", library, root / "empty", "--quiet")
            with self.assertRaises(LibraryUsersError):
                library_jar(_mod(root / "none", "none"))
        for name in ("Other", "Array", "Data"):
            self.assertRegex(text, f"NOT READ in .*{name}")
        self.assertIn("coverage: read 1 of 4", err)
        self.assertEqual((code, clean, refused, empty), (3, 3, 2, 2))
        self.assertIn("bridgeforge:", why)

    def test_an_interrupted_run_goes_on_but_not_with_what_a_mod_was_before(self) -> None:
        with resolved_temp_dir() as root:
            library, new, done = _world(root)
            for name in ("P", "Q"):
                _scripts(root / name / "Done", "Twin", {"A": f"public class A {{ int x = {'lib.Same.fine()' if name == 'P' else 1}; }}"})
            roots = [root / "P/Done", root / "Q/Done", done]
            whole = library_users(library, roots, new)
            self.assertEqual(sum("Twin" in mod["mod"] for mod in whole["users"]), 1)  # two folders of one name are two mods
            seen: list[tuple[str, bool]] = []

            def stop(count, _total, _label, _record, _seconds):
                if count == 2:
                    raise KeyboardInterrupt

            with self.assertRaises(KeyboardInterrupt):
                library_users(library, roots, new, checkpoint=root / CHECKPOINT_NAME, progress=stop)
            _scripts(root / "Q/Done", "Twin", {"A": "public class A { int xy = lib.Tools.spare(); }"})
            again = library_users(library, roots, new, checkpoint=root / CHECKPOINT_NAME, progress=lambda _d, _t, label, _r, seconds: seen.append((label, seconds is None)))
            self.assertEqual(sum(kept for _, kept in seen), 1)
            fresh = library_users(library, roots, new)
            self.assertNotEqual(fresh, whole)
            self.assertEqual(again, fresh)
            self.assertEqual(library_users(library, roots, new, jobs=3), fresh)
            _run("library-users", library, done, "--write", root / "out", "--quiet", "--jobs", "1")
            self.assertEqual(sorted(path.name for path in (root / "out").iterdir()), ["LIBRARY_USERS.json", "LIBRARY_USERS.md"])


if __name__ == "__main__":
    unittest.main()
