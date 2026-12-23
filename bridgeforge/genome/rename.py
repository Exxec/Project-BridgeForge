"""`bridgeforge gene rename-class MOD --class OLD=NEW --out DIR`: a class renamed in a copy of a mod, its saves still loadable
(ROADMAP-3 94.G5, guardrail 5: "keep the donor's class names unless a collision forces a change; then generate XStream aliases").

A save names a mod's class by its full name, so a renamed class makes an older save unloadable. The copy gets a generated mod
plugin that registers each old name with the game's XStream (`ModPlugin.configureXStream`) for the renamed class, then does all
the mod's own plugin does. An alias is used for writing too, so the copy's saves keep the old name and load in the original.

- *Renamed:* the class and its nested classes, in every loaded jar (names, descriptors, signatures, and string literals that are
  exactly the class name) and wherever a file under `data/` gives the full class name.
- *Refused, not guessed:* a class that is nested, missing or in two jars; a new name in another package (package-private access),
  or one the mod or the game has; the mod's plugin itself; a class loose scripts name; a rule command, which `rules.csv` calls by
  its simple name; a string literal with the class name inside longer text; a signed jar; a plugin that is not in a jar.
- *Proof:* no loaded class or data file names an old class any more but the generated plugin, no other file changed, and, for
  each `--save`, every class of the mod the save names is still found.
- *Not aliased:* a nested class the plugin cannot name (private, or anonymous). It is reported, and a `--save` holding one fails.
- *Not checked:* another enabled mod that still has the old class. The alias would claim that mod's saved objects too, so the copy
  must not be enabled beside it. Behaviour in the game needs a live load.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

SCHEMA_VERSION = 1
PLUGIN_CLASS = "bfgene.RenamedClassesPlugin"
_NAME = re.compile(r"[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+", re.ASCII)
_SIGNATURE = re.compile(r"META-INF/[^/]+\.(?:SF|RSA|DSA|EC)", re.IGNORECASE)
_KEYWORDS = frozenset("abstract assert boolean break byte case catch char class const continue default do double else enum extends final "
                      "finally float for goto if implements import instanceof int interface long native new package private protected "
                      "public return short static strictfp super switch synchronized this throw throws transient try void volatile "
                      "while true false null _".split())


class RenameError(ValueError):
    """The class cannot be renamed safely; nothing is left written."""


def parse_pair(text: str) -> tuple[str, str]:
    old, sep, new = text.partition("=")
    for name in (old, new):
        if not sep or not _NAME.fullmatch(name) or _KEYWORDS.intersection(name.split(".")):
            raise RenameError(f"{text!r}: name a top-level class with its package on both sides, as a.b.Old=a.b.New")
    if old.rpartition(".")[0] != new.rpartition(".")[0]:
        raise RenameError(f"{text}: the new name must stay in the same package, or its package-private access would break")
    if old == new:
        raise RenameError(f"{text}: both names are the same")
    return old, new


def _internal(old: str) -> re.Pattern:
    """The class or a class nested in it, as a whole constant or inside a descriptor or signature."""
    path = re.escape(old.replace(".", "/"))
    return re.compile(rf"\A{path}(?=\Z|\$)|(?<=L){path}(?=[;$<.])")


def _dotted(old: str) -> re.Pattern:
    return re.compile(rf"(?<![\w.$/]){re.escape(old)}(?!\w)", re.ASCII)


def rewrite_class(data: bytes, pairs: dict[str, str], label: str) -> bytes:
    """The class file with every old name replaced in its constant pool; code and every other constant are untouched."""
    from bridgeforge.translation_formats import _class_string_constants, _class_utf8_table, _rewrite_class_strings

    literals = _class_string_constants(data)
    changed = {}
    for index, text in _class_utf8_table(data)[1].items():
        made = text
        for old, new in pairs.items():
            made = _internal(old).sub(new.replace(".", "/"), made)
            if index in literals and (made == old or made.startswith(old + "$")):
                made = new + made[len(old):]
            elif index in literals and _dotted(old).search(made):
                raise RenameError(f"{label} has {old} inside a longer text, which may build a class name: {made[:80]!r}")
        if made != text:
            changed[index] = made
    return _rewrite_class_strings(data, changed) if changed else data


def _entries(jar: Path) -> dict[str, bytes]:
    from bridgeforge.zipsafe import read_limited

    with zipfile.ZipFile(jar) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        names = [info.filename for info in infos]
        if len(set(names)) != len(names):
            raise RenameError(f"{jar.name} holds an entry twice")
        if any(_SIGNATURE.fullmatch(name) for name in names):
            raise RenameError(f"{jar.name} is signed: changing it would break its signature")
        return {info.filename: read_limited(archive, info) for info in infos}


def _write_jar(jar: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def _belongs(entry: str, old: str) -> bool:
    path = old.replace(".", "/")
    return entry == path + ".class" or (entry.startswith(path + "$") and entry.endswith(".class"))


def _check_names(mod: Path, jars: dict[Path, dict[str, bytes]], core: Path, pairs: dict[str, str], plugin: str | None) -> None:
    from bridgeforge.linkage import _class_names

    held = [entry for entries in jars.values() for entry in entries]
    if not _class_names(core / "starfarer.api.jar"):
        raise RenameError("the core's starfarer.api.jar cannot be read")
    core_entries = {name + ".class" for jar in sorted(core.glob("*.jar")) for name in _class_names(jar)}
    if len(set(pairs.values())) != len(pairs) or set(pairs) & set(pairs.values()):
        raise RenameError("two classes would share a name, or one takes another's old name")
    for old, new in pairs.items():
        count = held.count(old.replace(".", "/") + ".class")
        if count != 1:
            raise RenameError(f"{old} is in {count} of the mod's loaded jars; it must be in exactly one")
        if plugin and (plugin == old or plugin.startswith(old + "$")):
            raise RenameError(f"{old} is the mod's plugin, which mod_info.json names")
        if any(_belongs(entry, new) for entry in [*held, *core_entries]) or (mod / (new.replace(".", "/") + ".java")).exists():
            raise RenameError(f"{new} already exists in the mod or the game")
        if any(_belongs(entry, old) for entry in core_entries):
            raise RenameError(f"the game itself has {old}: an alias would claim the game's own saved objects")


def _rename_in_files(copy: Path, pairs: dict[str, str]) -> tuple[set[str], list[str]]:
    """Every full class name in a file under data/ renamed, byte for byte otherwise. Returns (files changed, files outside data/
    that name an old class and were left)."""
    from bridgeforge.safeio import atomic_write_bytes

    changed, mentions = set(), []
    for path in sorted(p for p in copy.rglob("*") if p.is_file() and p.suffix.lower() != ".jar"):
        rel = path.relative_to(copy).as_posix()
        text = made = path.read_bytes().decode("latin-1")  # one character per byte, so the rest of the file is kept as it is
        for old, new in pairs.items():
            simple = old.rpartition(".")[2]
            named = _dotted(old).search(made) or re.search(rf"(?<!\w){re.escape(old.replace('.', '/'))}(?!\w)", made, re.ASCII)
            if rel.lower() == "data/campaign/rules.csv" and re.search(rf"(?<![\w.$]){re.escape(simple)}(?!\w)", made, re.ASCII):
                raise RenameError(f"rules.csv has {simple}, which may be a rule command called by that name")
            if path.suffix.lower() == ".java" and rel.lower().startswith("data/") and re.search(rf"\b{re.escape(simple)}\b", made, re.ASCII):
                raise RenameError(f"the loose script {rel} names {simple}")
            if not named:
                continue
            if not rel.lower().startswith("data/"):
                mentions.append(rel)
                continue
            made = _dotted(old).sub(new, made)
            if re.search(rf"(?<!\w){re.escape(old.replace('.', '/'))}(?!\w)", made, re.ASCII):
                raise RenameError(f"{rel} names {old} as a path")
        if made != text:
            atomic_write_bytes(path, made.encode("latin-1"))
            changed.add(rel)
    return changed, sorted(set(mentions))


def _alias_line(name: str, target: str) -> str:
    return f'        xstream.alias("{name}", {target.replace("$", ".")}.class);'


def plugin_source(aliases: dict[str, str], base: str | None) -> str:
    """The generated plugin. Its aliases come first, so one the mod's own plugin registers for the same class still decides."""
    lines = "".join(_alias_line(name, target) + "\n" for name, target in aliases.items())
    return (f"package bfgene;\n\n/** Generated by BridgeForge (94.G5): saves made before the classes were renamed still load. */\n"
            f"public class RenamedClassesPlugin extends {(base or 'com.fs.starfarer.api.BaseModPlugin').replace('$', '.')} {{\n    @Override\n"
            f"    public void configureXStream(com.thoughtworks.xstream.XStream xstream) {{\n{lines}"
            f"        super.configureXStream(xstream);\n    }}\n}}\n")


def _compile(copy: Path, core: Path, providers: list[Path], aliases: dict[str, str], base: str | None) -> tuple[bytes, list[str]]:
    """The plugin's class file, and the nested classes it could not name."""
    import os

    from bridgeforge.bytecode.java_toolchain import assemble_classpath, find_jdk, run_javac

    jdk = find_jdk()
    if jdk is None:
        raise RenameError("no JDK found to compile the alias plugin")
    classpath = os.pathsep.join(str(p) for p in assemble_classpath(copy, core, providers).entries())

    def attempt(chosen: dict[str, str]):
        with tempfile.TemporaryDirectory(prefix="bf-gene-rename-") as folder:
            source = Path(folder) / "src" / "bfgene" / "RenamedClassesPlugin.java"
            source.parent.mkdir(parents=True)
            source.write_bytes(plugin_source(chosen, base).encode("utf-8"))
            run = run_javac(jdk.javac, classpath, [source], Path(folder) / "out")
            made = Path(folder) / "out" / "bfgene" / "RenamedClassesPlugin.class"
            return (made.read_bytes() if run.success and made.is_file() else None), run

    data, run = attempt(aliases)
    if data is not None:
        return data, []
    lines = plugin_source(aliases, base).splitlines()
    failed = {lines[line - 1] for error in run.errors if isinstance(line := error.get("line"), int) and 0 < line <= len(lines)}
    kept = {name: target for name, target in aliases.items() if "$" not in target or _alias_line(name, target) not in failed}
    data, run = attempt(kept)
    if data is None:
        raise RenameError(f"javac refused the alias plugin: {run.errors[0].get('message') if run.errors else run.why}")
    return data, sorted(set(aliases) - set(kept))


def _set_plugin(copy: Path, base: str | None) -> None:
    from bridgeforge.genome.insertion import _text_of, _write, add_keys
    from bridgeforge.mod_files import read_mod_info

    path = copy / "mod_info.json"
    text, bom = _text_of(path)
    if base is None:
        _write(path, add_keys(text, {"modPlugin": PLUGIN_CLASS}, "mod_info.json"), bom=bom)
        return
    wanted = {**(read_mod_info(copy) or {}), "modPlugin": PLUGIN_CLASS}
    found = list(re.finditer(rf"([\"']modPlugin[\"']\s*:\s*[\"']){re.escape(base)}(?=[\"'])", text))
    for match in found:
        _write(path, text[:match.start()] + match.group(1) + PLUGIN_CLASS + text[match.end():], bom=bom)
        if read_mod_info(copy) == wanted:  # not one in a comment
            return
    raise RenameError("mod_info.json's modPlugin line could not be changed exactly")


def _check_save(save: Path, mod: Path, copy: Path, pairs: dict[str, str]) -> dict:
    """Every class of the mod that `save` names in the original must still be found in the copy."""
    from bridgeforge.save.save_compat import check_save_compat

    def names(report: dict) -> set[str]:
        return {alias for row in report["referenced"]["classes"] for alias in row["aliases"]}

    before, after = check_save_compat(save, mod), check_save_compat(save, copy)
    lost = sorted((names(before) - names(after)) | ({row["reference"] for row in after["missing"]} - {row["reference"] for row in before["missing"]}))
    if lost:
        raise RenameError(f"{save.name}: the copy would no longer find {', '.join(lost[:5])}")
    held = sorted(row["class"] for row in before["referenced"]["classes"] if any(_belongs(row["class"].replace(".", "/") + ".class", old) for old in pairs))
    return {"save": str(save), "mod_classes": before["referenced"]["count"], "renamed_classes_in_it": held}


def _check_clean(copy: Path, jars: list[Path], pairs: dict[str, str]) -> None:
    from bridgeforge.translation_formats import _class_utf8_table

    for jar in jars:
        for name, data in _entries(jar).items():
            if not name.endswith(".class") or name == PLUGIN_CLASS.replace(".", "/") + ".class":
                continue
            texts = _class_utf8_table(data)[1].values()
            left = next((old for old in pairs if _belongs(name, old) or any(_internal(old).search(t) or _dotted(old).search(t) for t in texts)), None)
            if left:
                raise RenameError(f"{jar.relative_to(copy).as_posix()}: {name} still names {left}")


def _rename(mod: Path, copy: Path, core: Path, pairs: dict[str, str], providers: list[Path]) -> dict:
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.scan.scan_classfile import _loaded_mod_jars

    info = read_mod_info(copy) or {}
    base = str(info.get("modPlugin") or "").strip() or None
    jars = {jar: _entries(jar) for jar in _loaded_mod_jars(copy)}
    if not jars:
        raise RenameError("the mod loads no jar")
    plugin_jar = next((jar for jar, held in jars.items() if base and base.replace(".", "/") + ".class" in held), None)
    if base and plugin_jar is None:
        raise RenameError(f"the mod's plugin {base} is not in a loaded jar")
    if any(PLUGIN_CLASS.replace(".", "/") + ".class" in held for held in jars.values()):
        raise RenameError(f"the mod already has {PLUGIN_CLASS}: rename from its original instead, all classes at once")
    _check_names(copy, jars, core, pairs, base)

    aliases, written = {}, set()
    for jar, held in jars.items():
        made = {}
        for name, data in held.items():
            target = name
            for old, new in pairs.items():
                if _belongs(name, old):
                    target = new.replace(".", "/") + name[len(old):]
                    aliases[name[:-len(".class")].replace("/", ".")] = target[:-len(".class")].replace("/", ".")
            made[target] = rewrite_class(data, pairs, name) if name.endswith(".class") else data
        if made != held:
            _write_jar(jar, made)
            jars[jar] = made
            written.add(jar.relative_to(copy).as_posix())
    files, mentions = _rename_in_files(copy, pairs)
    nameable = {name: target for name, target in sorted(aliases.items()) if not re.search(r"\$\d", target)}
    data, refused = _compile(copy, core, providers, nameable, base)
    plugin_jar = plugin_jar or next(jar for jar, held in jars.items() if next(iter(pairs.values())).replace(".", "/") + ".class" in held)
    _write_jar(plugin_jar, {**jars[plugin_jar], PLUGIN_CLASS.replace(".", "/") + ".class": data})
    _set_plugin(copy, base)
    _check_clean(copy, list(jars), pairs)
    return {"written": written | files | {plugin_jar.relative_to(copy).as_posix(), "mod_info.json"}, "mentions": mentions,
            "aliases": {n: t for n, t in nameable.items() if n not in refused}, "not_aliased": sorted({*refused, *(set(aliases) - set(nameable))})}


def rename_classes(mod: Path, out: Path, vanilla_core: Path, pairs: dict[str, str], *, saves: list[Path] | None = None,
                   providers: list[Path] | None = None) -> dict:
    """Copy `mod` to `out` with the classes renamed and their old names aliased; on any refusal `out` does not exist."""
    from bridgeforge.genome.insertion import differences
    from bridgeforge.move_machine import is_link
    from bridgeforge.safeio import safe_rmtree

    mod, out, core = Path(mod).resolve(), Path(out).resolve(), Path(vanilla_core).resolve()
    if not (mod / "mod_info.json").is_file() or not (core / "starfarer.api.jar").is_file():
        raise RenameError("name a mod folder holding mod_info.json, and a starsector-core holding starfarer.api.jar")
    if not pairs:
        raise RenameError("name at least one class to rename")
    if out.exists() or any(out.is_relative_to(root) for root in (mod, core.parent)) or any((p / "mod_info.json").exists() for p in out.parents):
        raise RenameError(f"{out} exists, or lies inside a mod or the game's folder: name a new folder")
    linked = next((p for p in [mod, *mod.rglob("*")] if is_link(p)), None)
    if linked is not None:
        raise RenameError(f"{linked} is a link; a copy could not be told from what it leads to")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.mkdir()  # raises when it appeared meanwhile: only a folder made here is ever removed below
    done = False
    try:
        shutil.copytree(mod, out, copy_function=shutil.copyfile, dirs_exist_ok=True)
        made = _rename(mod, out, core, pairs, list(providers or []))
        stray = differences(mod, out) ^ made["written"]
        if stray:
            raise RenameError(f"the copy does not differ from the mod exactly where it was written: {', '.join(sorted(stray)[:5])}")
        checked = [_check_save(Path(save), mod, out, pairs) for save in saves or []]
        done = True
    finally:
        if not done and out.exists():
            safe_rmtree(out, [out.parent])
    return {"schema_version": SCHEMA_VERSION, "mode": "GENE_RENAME_CLASS", "mod": str(mod), "out": str(out), "renamed": pairs,
            "aliases": made["aliases"], "not_aliased": made["not_aliased"], "written": sorted(made["written"]),
            "mentions_left": made["mentions"], "saves": checked,
            "not_checked": ["another enabled mod that still has the old class (do not enable the copy beside it)", "a load in the game"]}


def render(result: dict) -> str:
    lines = [f"Renamed in a copy: {result['out']}", *(f"- {old} -> {new}" for old, new in result["renamed"].items()),
             f"- old names registered for saves: {len(result['aliases'])}", "- written: " + ", ".join(result["written"])]
    if result["not_aliased"]:
        lines.append(f"- NOT registered (private or anonymous; a save holding one will not load): {', '.join(result['not_aliased'])}")
    if result["mentions_left"]:
        lines.append(f"- old names left in files the game does not load: {', '.join(result['mentions_left'][:5])}")
    for save in result["saves"]:
        held = save["renamed_classes_in_it"]
        lines.append(f"- save {Path(save['save']).name}: all {save['mod_classes']} of the mod's classes in it are found; "
                     + (f"it holds {', '.join(held)}" if held else "it holds NONE of the renamed classes, so it proves nothing about them"))
    return "\n".join([*lines, "- not checked: " + "; ".join(result["not_checked"])]) + "\n"


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("rename-class", help="rename a class in a new copy of a mod and register the old name, so saves made "
                                                       "before still load (94.G5); refuses what it cannot prove; the mod is only read")
    command.add_argument("mod", type=Path, help="the mod folder (the one holding mod_info.json); only read")
    command.add_argument("--class", dest="classes", action="append", required=True, metavar="OLD=NEW",
                         help="a top-level class with its package, and its new name in the same package; repeatable")
    command.add_argument("--out", type=Path, required=True, help="the new folder for the copy; must not exist")
    command.add_argument("--vanilla-core", type=Path, required=True, help="starsector-core the copy will run on")
    command.add_argument("--provider-root", type=Path, action="append", default=[], help="a mods/ folder holding the mod's dependencies (repeatable)")
    command.add_argument("--save", type=Path, action="append", default=[], help="a save made with the mod, to check against the copy (repeatable; only read)")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    try:
        pairs = dict(parse_pair(text) for text in args.classes)
        if len(pairs) != len(args.classes):
            raise RenameError("a class is named twice")
        result = rename_classes(args.mod, args.out, args.vanilla_core, pairs, saves=args.save, providers=args.provider_root)
    except (OSError, ValueError, IndexError, KeyError, zipfile.BadZipFile) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="\n" if args.json else "")
    return 0


__all__ = ["PLUGIN_CLASS", "RenameError", "add_parser", "parse_pair", "plugin_source", "rename_classes", "render", "rewrite_class", "run_cli"]
