"""`probe-group links`: whether the mods one run enables link against each other (ROADMAP-3 item 95.11 follow-up, owner
2026-12-20: "yes to all"). Group 30 of the RC10 smoke runs died with IllegalAccessError: Roider Union 2.3.2 reads RetroLib
1.1.1's private `RetrofitsKeeper.CONVERTORS` (public in 1.1.2; javap -p of both, 2026-12-20)."""
from __future__ import annotations

import contextlib
import io
import json
import struct
import unittest
import zipfile
from pathlib import Path

from bridgeforge.cli import main
from bridgeforge.linkage import parse_class
from bridgeforge.probe.probe_group import ProbeGroupError
from bridgeforge.probe.provider_links import (
    LEAVES_SET,
    OWNER_IN_CORE,
    OWNER_IN_NO_MOD,
    OWNER_IN_TWO_MODS,
    REFERRER_IN_TWO_MODS,
    check_links,
    enabled_rig_mods,
    render_lines,
)
from bridgeforge.probe.revalidate_plan import plan_revalidation, render
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_revalidate_plan import FixtureMixin, _group_of, _record
from tests.test_revalidate_plan_followups import _rc10_archive

PUBLIC, PRIVATE, STATIC = 0x0001, 0x0002, 0x0008


def class_file(name: str, super_name: str = "java/lang/Object", interfaces: tuple[str, ...] = (),
               fields: tuple[tuple[str, str, int], ...] = (), methods: tuple[tuple[str, str, int], ...] = (),
               refs: tuple[tuple[str, str, str, str], ...] = ()) -> bytes:
    """A class file with these members ((name, descriptor, flags)) and constant-pool references ((kind, owner, name, desc))."""
    pool: list[bytes] = []
    utf8: dict[str, int] = {}
    classes: dict[str, int] = {}

    def u(text: str) -> int:
        if text not in utf8:
            data = text.encode("utf-8")
            pool.append(b"\x01" + struct.pack(">H", len(data)) + data)
            utf8[text] = len(pool)
        return utf8[text]

    def c(text: str) -> int:
        if text not in classes:
            pool.append(b"\x07" + struct.pack(">H", u(text)))
            classes[text] = len(pool)
        return classes[text]

    this, sup = c(name), c(super_name)
    ifaces = [c(i) for i in interfaces]
    for kind, owner, member, descriptor in refs:
        owner_index = c(owner)
        pool.append(b"\x0c" + struct.pack(">HH", u(member), u(descriptor)))
        pool.append((b"\x09" if kind == "field" else b"\x0a") + struct.pack(">HH", owner_index, len(pool)))
    members = b""
    for group in (fields, methods):
        members += struct.pack(">H", len(group)) + b"".join(struct.pack(">HHHH", flags, u(n), u(d), 0) for n, d, flags in group)
    return (b"\xca\xfe\xba\xbe" + struct.pack(">HHH", 0, 52, len(pool) + 1) + b"".join(pool)
            + struct.pack(">HHH", 0x0021, this, sup) + struct.pack(">H", len(ifaces)) + b"".join(struct.pack(">H", i) for i in ifaces)
            + members + struct.pack(">H", 0))


def mod(root: Path, folder: str, mod_id: str, classes: dict[str, bytes], jar: str = "jars/m.jar") -> Path:
    path = root / folder
    _write(path / "mod_info.json", json.dumps({"id": mod_id, "jars": [jar]}))
    (path / jar).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path / jar, "w") as archive:
        for name, data in classes.items():
            archive.writestr(f"{name}.class", data)
    return path


LIST = "Ljava/util/List;"
READ_CONVERTORS = (("field", "retroLib/RetrofitsKeeper", "CONVERTORS", LIST),)


def roider(root: Path) -> Path:
    return mod(root, "Roider", "roider", {"roiderUnion/ModPlugin": class_file("roiderUnion/ModPlugin", refs=READ_CONVERTORS)})


def retrolib(root: Path, flags: int, folder: str = "RetroLib") -> Path:
    return mod(root, folder, "RetroLib", {"retroLib/RetrofitsKeeper": class_file("retroLib/RetrofitsKeeper", fields=(("CONVERTORS", LIST, flags | STATIC),))})


class ParseTests(unittest.TestCase):
    def test_private_members_are_kept_by_kind(self) -> None:
        info = parse_class(class_file("a/B", fields=(("x", "I", PRIVATE), ("y", "I", PUBLIC)), methods=(("m", "()V", PRIVATE | STATIC),)))
        self.assertEqual(info.private_members, {("field", "x", "I"), ("method", "m", "()V")})


class CheckLinksTests(unittest.TestCase):
    def test_a_private_field_another_mod_reads_is_a_problem_and_a_public_one_is_not(self) -> None:
        with resolved_temp_dir() as root:
            before = check_links({"roider": roider(root), "RetroLib": retrolib(root, PRIVATE, "RetroLib-1.1.1")})
            after = check_links({"roider": roider(root), "RetroLib": retrolib(root, PUBLIC, "RetroLib-1.1.2")})
        self.assertEqual(before["problems"], [{"mod": "roider", "class": "roiderUnion.ModPlugin", "reference": "retroLib.RetrofitsKeeper.CONVERTORS",
                                               "provider": "RetroLib", "problem": "private", "declared_in": "retroLib.RetrofitsKeeper",
                                               "declared_by": "RetroLib"}])
        self.assertEqual(before["judged"], 1)
        self.assertIn("IllegalAccessError", "\n".join(render_lines(before)))
        self.assertEqual(after["problems"], [])
        self.assertEqual(after["judged"], 1)

    def test_a_method_the_provider_does_not_declare_is_missing_and_one_its_superclass_declares_is_not(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/Console", "showMessage", "(Ljava/lang/String;)V"),
                                                                                ("method", "lib/Console", "base", "()V")))})
            lib = mod(root, "L", "lib", {"lib/Console": class_file("lib/Console", super_name="lib/Base",
                                                                   methods=(("showMessage", "(Ljava/lang/Object;)V", PUBLIC | STATIC),)),
                                         "lib/Base": class_file("lib/Base", methods=(("base", "()V", PUBLIC),))})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual([(p["reference"], p["problem"]) for p in result["problems"]],
                         [("lib.Console.showMessage(Ljava/lang/String;)V", "missing")])
        self.assertEqual(result["judged"], 2)
        self.assertIn("NoSuchMethodError", "\n".join(render_lines(result)))

    def test_a_private_member_of_a_superclass_resolves_to_it_and_is_a_problem(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/Child", "hidden", "()V"),))})
            lib = mod(root, "L", "lib", {"lib/Child": class_file("lib/Child", super_name="lib/Base"),
                                         "lib/Base": class_file("lib/Base", methods=(("hidden", "()V", PRIVATE),))})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual([(p["problem"], p["declared_in"]) for p in result["problems"]], [("private", "lib.Base")])

    def test_a_field_declared_by_a_provider_interface_resolves(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("field", "lib/Impl", "KEY", "I"),))})
            lib = mod(root, "L", "lib", {"lib/Impl": class_file("lib/Impl", interfaces=("lib/Keys",)),
                                         "lib/Keys": class_file("lib/Keys", fields=(("KEY", "I", PUBLIC | STATIC),))})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual((result["problems"], result["judged"]), ([], 1))

    def test_a_constructor_is_not_inherited(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/Child", "<init>", "(I)V"),))})
            lib = mod(root, "L", "lib", {"lib/Child": class_file("lib/Child", super_name="lib/Base"),
                                         "lib/Base": class_file("lib/Base", methods=(("<init>", "(I)V", PUBLIC),))})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual([p["problem"] for p in result["problems"]], ["missing"])

    def test_a_member_the_game_core_declares_resolves_when_the_core_is_given(self) -> None:
        with resolved_temp_dir() as root:
            core = root / "core"
            mod(root, "core", "unused", {"com/fs/starfarer/api/BaseModPlugin": class_file("com/fs/starfarer/api/BaseModPlugin",
                                                                                        methods=(("onGameLoad", "(Z)V", PUBLIC),))},
                jar="starfarer.api.jar")
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/Plugin", "onGameLoad", "(Z)V"),))})
            lib = mod(root, "L", "lib", {"lib/Plugin": class_file("lib/Plugin", super_name="com/fs/starfarer/api/BaseModPlugin")})
            without = check_links({"a": caller, "lib": lib})
            with_core = check_links({"a": caller, "lib": lib}, core)
        self.assertEqual((without["problems"], without["judged"], without["not_judged"]), ([], 0, {LEAVES_SET: 1}))
        self.assertEqual((with_core["problems"], with_core["judged"]), ([], 1))

    def test_a_hierarchy_that_leaves_the_set_is_not_judged(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/MyList", "size", "()I"),))})
            lib = mod(root, "L", "lib", {"lib/MyList": class_file("lib/MyList", super_name="java/util/ArrayList")})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual((result["problems"], result["not_judged"]), ([], {LEAVES_SET: 1}))

    def test_an_owner_two_mods_define_or_none_defines_is_not_judged(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "dup/Thing", "gone", "()V"),
                                                                                ("method", "nex/Integration", "call", "()V"),
                                                                                ("method", "java/lang/String", "length", "()I")))})
            one = mod(root, "D1", "d1", {"dup/Thing": class_file("dup/Thing")})
            two = mod(root, "D2", "d2", {"dup/Thing": class_file("dup/Thing")})
            result = check_links({"a": caller, "d1": one, "d2": two})
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["not_judged"], {OWNER_IN_NO_MOD: 1, OWNER_IN_TWO_MODS: 1})

    def test_references_inside_one_mod_are_not_judged(self) -> None:
        with resolved_temp_dir() as root:
            only = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("field", "a/Holder", "secret", "I"),)),
                                        "a/Holder": class_file("a/Holder", fields=(("secret", "I", PRIVATE),))})
            result = check_links({"a": only})
        self.assertEqual((result["problems"], result["judged"]), ([], 0))

    def test_a_method_only_a_provider_interface_declares_resolves(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/AbstractThing", "doIt", "()V"),))})
            lib = mod(root, "L", "lib", {"lib/AbstractThing": class_file("lib/AbstractThing", interfaces=("lib/Api",)),
                                         "lib/Api": class_file("lib/Api", methods=(("doIt", "()V", PUBLIC | 0x0400),))})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual((result["problems"], result["judged"]), ([], 1))

    def test_a_private_or_static_interface_method_is_passed_over_for_a_default_one(self) -> None:
        # JVMS 5.4.3.3: only non-private, non-static superinterface methods count (review 2026-12-20).
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/Impl", "helper", "()V"),))})
            lib = mod(root, "L", "lib", {"lib/Impl": class_file("lib/Impl", interfaces=("lib/I1", "lib/I0", "lib/I2")),
                                         "lib/I1": class_file("lib/I1", methods=(("helper", "()V", PRIVATE),)),
                                         "lib/I0": class_file("lib/I0", methods=(("helper", "()V", PUBLIC | STATIC),)),
                                         "lib/I2": class_file("lib/I2", methods=(("helper", "()V", PUBLIC),))})
            only_private = mod(root, "M", "lib2", {"lib2/Impl": class_file("lib2/Impl", interfaces=("lib2/I1",)),
                                                   "lib2/I1": class_file("lib2/I1", methods=(("helper", "()V", PRIVATE),))})
            caller2 = mod(root, "B", "b", {"b/Use": class_file("b/Use", refs=(("method", "lib2/Impl", "helper", "()V"),))})
            result = check_links({"a": caller, "lib": lib})
            hidden = check_links({"b": caller2, "lib2": only_private})
        self.assertEqual(result["problems"], [])
        self.assertEqual([p["problem"] for p in hidden["problems"]], ["missing"])

    def test_an_object_method_on_a_provider_class_resolves(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", "lib/Thing", "toString", "()Ljava/lang/String;"),))})
            lib = mod(root, "L", "lib", {"lib/Thing": class_file("lib/Thing")})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual((result["problems"], result["judged"]), ([], 1))

    def test_a_field_an_interface_and_the_superclass_both_declare_resolves_to_the_interface(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("field", "lib/Impl", "KEY", "I"),))})
            lib = mod(root, "L", "lib", {"lib/Impl": class_file("lib/Impl", super_name="lib/Base", interfaces=("lib/Keys",)),
                                         "lib/Keys": class_file("lib/Keys", fields=(("KEY", "I", PUBLIC | STATIC),)),
                                         "lib/Base": class_file("lib/Base", fields=(("KEY", "I", PRIVATE | STATIC),))})
            result = check_links({"a": caller, "lib": lib})
        self.assertEqual((result["problems"], result["judged"]), ([], 1))

    def test_a_cycle_or_a_deep_chain_ends(self) -> None:
        with resolved_temp_dir() as root:
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("field", "lib/C0", "f", "I"), ("method", "lib/X", "m", "()V")))})
            deep = {f"lib/C{i}": class_file(f"lib/C{i}", interfaces=(f"lib/C{i + 1}",)) for i in range(3000)}
            deep["lib/C3000"] = class_file("lib/C3000", fields=(("f", "I", PUBLIC),))
            deep["lib/X"] = class_file("lib/X", super_name="lib/Y")
            deep["lib/Y"] = class_file("lib/Y", super_name="lib/X")
            result = check_links({"a": caller, "lib": mod(root, "L", "lib", deep)})
        self.assertEqual([(p["reference"], p["problem"]) for p in result["problems"]], [("lib.X.m()V", "missing")])

    def test_a_mod_copy_of_a_core_class_is_not_judged(self) -> None:
        with resolved_temp_dir() as root:
            core = root / "core"
            api = "com/fs/starfarer/api/Global"
            mod(root, "core", "unused", {api: class_file(api, methods=(("getSector", "()V", PUBLIC | STATIC),))}, jar="starfarer.api.jar")
            caller = mod(root, "A", "a", {"a/Use": class_file("a/Use", refs=(("method", api, "getSector", "()V"),))})
            bundler = mod(root, "B", "bundler", {api: class_file(api, methods=(("getSector", "()V", PRIVATE | STATIC),))})
            result = check_links({"a": caller, "bundler": bundler}, core)
        self.assertEqual((result["problems"], result["not_judged"]), ([], {OWNER_IN_CORE: 1}))

    def test_a_referring_class_two_mods_ship_is_not_judged(self) -> None:
        with resolved_temp_dir() as root:
            shaded = class_file("shade/Use", refs=READ_CONVERTORS)
            one = mod(root, "S1", "s1", {"shade/Use": shaded})
            two = mod(root, "S2", "s2", {"shade/Use": shaded})
            result = check_links({"s1": one, "s2": two, "RetroLib": retrolib(root, PRIVATE)})
        self.assertEqual((result["problems"], result["not_judged"]), ([], {REFERRER_IN_TWO_MODS: 2}))

    def test_an_unreadable_jar_is_listed_as_not_read(self) -> None:
        with resolved_temp_dir() as root:
            broken = root / "B"
            _write(broken / "mod_info.json", json.dumps({"id": "b", "jars": ["jars/b.jar"]}))
            _write(broken / "jars" / "b.jar", "not a zip")
            result = check_links({"b": broken, "roider": roider(root)})
        self.assertEqual([(u["mod"], Path(u["jar"]).name) for u in result["unread"]], [("b", "b.jar")])


class CommandTests(unittest.TestCase):
    def _run(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["probe-group", "links", *argv])
        return code, out.getvalue()

    def test_given_folders_exit_1_on_a_problem_and_0_without(self) -> None:
        with resolved_temp_dir() as root:
            bad = self._run("--mod", str(roider(root)), "--mod", str(retrolib(root, PRIVATE, "R1")))
            good = self._run("--mod", str(roider(root)), "--mod", str(retrolib(root, PUBLIC, "R2")), "--json")
        self.assertEqual(bad[0], 1)
        self.assertIn("private to retroLib.RetrofitsKeeper", bad[1])
        self.assertEqual(good[0], 0)
        self.assertEqual(json.loads(good[1])["problems"], [])

    def test_the_rig_s_enabled_mods_are_checked_and_a_disabled_one_is_not(self) -> None:
        with resolved_temp_dir() as root:
            rig = root / "rig"
            roider(rig / "mods")
            retrolib(rig / "mods", PRIVATE)
            mod(rig / "mods", "Off", "off", {"off/X": class_file("off/X", refs=(("method", "roiderUnion/ModPlugin", "nope", "()V"),))})
            _write(rig / "mods" / "enabled_mods.json", json.dumps({"enabledMods": ["roider", "RetroLib", "not_installed"]}))
            self.assertEqual(sorted(enabled_rig_mods(rig)), ["RetroLib", "roider"])
            code, text = self._run("--rig", str(rig), "--queue", str(root))
        self.assertEqual(code, 1)
        self.assertIn("links: 2 mod(s)", text)

    def test_an_unreadable_jar_exits_1(self) -> None:
        with resolved_temp_dir() as root:
            broken = root / "B"
            _write(broken / "mod_info.json", json.dumps({"id": "b", "jars": ["jars/b.jar"]}))
            _write(broken / "jars" / "b.jar", "not a zip")
            code, text = self._run("--mod", str(broken), "--mod", str(retrolib(root, PUBLIC)))
        self.assertEqual(code, 1)
        self.assertIn("not read: b", text)

    def test_two_folders_of_one_mod_or_a_core_without_the_api_jar_refuse(self) -> None:
        with resolved_temp_dir() as root:
            both = self._run("--mod", str(retrolib(root, PRIVATE, "R1")), "--mod", str(retrolib(root, PUBLIC, "R2")))
            (root / "notcore").mkdir()
            core = self._run("--mod", str(roider(root)), "--core", str(root / "notcore"))
        self.assertEqual((both[0], core[0]), (2, 2))

    def test_a_rig_with_nothing_enabled_refuses(self) -> None:
        with resolved_temp_dir() as root:
            (root / "rig" / "mods").mkdir(parents=True)
            with self.assertRaises(ProbeGroupError):
                enabled_rig_mods(root / "rig")
            self.assertEqual(self._run("--rig", str(root / "rig"), "--queue", str(root))[0], 2)



class PlanTests(FixtureMixin, unittest.TestCase):
    def test_each_smoked_group_gets_a_link_check_that_does_not_gate_the_smoke_and_an_exempt_group_none(self) -> None:
        with resolved_temp_dir() as root:
            done, queue, impact = self.corpus(root)
            _rc10_archive(done, "Theta", "theta", "RC10-T1-0985a-20261218")
            impact["records"].append(_record("Theta", "theta"))
            plan = plan_revalidation(impact, done, queue, rig=root / "rig", target_build="0.98.5a-RC10")
        smoked = _group_of(plan, "Alpha")
        self.assertEqual(smoked["link_check"], f'bridgeforge probe-group links --queue "{queue}" --rig "{root / "rig"}"')
        self.assertFalse(any("links" in c for c in smoked["commands"]))  # never a step the smoke waits on
        self.assertIsNone(_group_of(plan, "Theta")["link_check"])
        lines = render(plan).splitlines()
        check = next(i for i, line in enumerate(lines) if smoked["link_check"] in line)
        self.assertIn("does not gate the smoke", lines[check])
        self.assertTrue(lines[check - 1].startswith("- `bridgeforge probe-group install "))  # straight after install

if __name__ == "__main__":
    unittest.main()
