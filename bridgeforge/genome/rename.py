"""`bridgeforge gene rename-class MOD --class OLD=NEW --out DIR`: a class renamed in a copy of a mod, its saves still loadable
(ROADMAP-3 94.G5, guardrail 5: "keep the donor's class names unless a collision forces a change; then generate XStream aliases").

A save names a mod's class by its full name, so a renamed class makes an older save unloadable. The copy gets a generated mod
plugin that registers each old name with the game's XStream (`ModPlugin.configureXStream`) for the renamed class, then does all
the mod's own plugin does. An alias is used for writing too, so the copy's saves keep the old name.

- *Renamed:* the class and its nested classes, in every loaded jar (names, descriptors, signatures, and string literals that are
  exactly the class name, which are listed) and wherever a file under `data/` gives the full class name.
- *Refused, not guessed:* a declared jar outside the mod; a class that is nested, missing or in two jars; a new name in another
  package (package-private access), or one the mod, the game, its loose scripts or a mod in a provider root has; the mod's plugin
  itself; a class loose scripts name; a rule command, which `rules.csv` calls by its simple name; the class name inside a longer
  string literal or in a file inside a jar; a signed jar, or a multi-release one holding the class; a plugin not in a jar.
- *Proof:* no loaded class or data file names an old class any more but the generated plugin, and no other file changed. For each
  `--save`, every place the whole save names a renamed class is one XStream resolves through a registered alias: a tag, or a
  `cl`, `enum-type`, `defined-in` or `resolves-to` attribute, arrays included.
- *No alias helps:* a nested class that is not public (reported); a class name saved as text, which XStream writes for a field of
  type `Class` and a mod may write as a string. A `--save` holding either is refused; without one, neither is known.
- *Not checked:* names a mod builds from parts, or uses as a key in saved data (what can be seen of both is listed); other mods
  that use the old class. The copy must not be enabled beside a mod that still has the old class: the alias would claim that
  mod's saved objects. Behaviour in the game needs a live load.
"""
from __future__ import annotations

import hashlib
import json
import mmap
import re
import shutil
import tempfile
import zipfile
import zlib
from pathlib import Path

SCHEMA_VERSION = 1
PLUGIN_NAME = "RenamedClassesPlugin"
_PLUGIN_ENTRY = re.compile(rf"bfgene/renamed_\w+/{PLUGIN_NAME}\.class", re.ASCII)
_JAVA_NAME = re.compile(r"[A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*", re.ASCII)
_VERSIONED = re.compile(r"META-INF/versions/\d+/(.+)", re.IGNORECASE)
# The attributes whose value XStream resolves through its mapper, so through an alias ("cl" is the game's name for "class").
_MAPPED_ATTRIBUTE = re.compile(rb"""\s(?:cl|class|enum-type|defined-in|resolves-to)=["']\Z""")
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


def plugin_class(mod_id: str) -> str:
    """The generated plugin's name, the mod's own: all enabled mods share one class loader (RC8-68), so two renamed mods with one
    plugin name would both get the first one's."""
    plain = re.sub(r"\W", "_", mod_id, flags=re.ASCII)[:40]
    return f"bfgene.renamed_{plain}_{hashlib.sha256(mod_id.encode('utf-8')).hexdigest()[:8]}.{PLUGIN_NAME}"


def _internal(old: str) -> re.Pattern:
    """The class or a class nested in it, as a whole constant or inside a descriptor or signature."""
    path = re.escape(old.replace(".", "/"))
    return re.compile(rf"\A{path}(?=\Z|\$)|(?<=L){path}(?=[;$<.])")


def _dotted(old: str) -> re.Pattern:
    return re.compile(rf"(?<![\w.$/]){re.escape(old)}(?![\w\x80-\uffff])", re.ASCII)


def _path(old: str) -> re.Pattern:
    return re.compile(rf"(?<!\w){re.escape(old.replace('.', '/'))}(?!\w)", re.ASCII)


def rewrite_class(data: bytes, pairs: dict[str, str], label: str, notes: dict[str, list[str]] | None = None) -> bytes:
    """The class file with every old name replaced in its constant pool; code and every other constant are untouched. `notes`
    collects the string literals changed, and the ones that may be parts of a class name."""
    from bridgeforge.translation_formats import _class_string_constants, _class_utf8_table, _rewrite_class_strings

    literals = _class_string_constants(data)
    notes = notes if notes is not None else {}
    changed = {}
    for index, text in _class_utf8_table(data)[1].items():
        made = text
        for old, new in pairs.items():
            package, _, simple = old.rpartition(".")
            made = _internal(old).sub(new.replace(".", "/"), made)
            if index not in literals:
                continue
            if made == old or made.startswith(old + "$"):
                made = new + made[len(old):]
            elif _dotted(old).search(made) or _path(old).search(made):
                raise RenameError(f"{label} has {old} inside a longer text, which may name the class: {made[:80]!r}")
            elif text == simple or text == package + "." or text.startswith(package + ".\x01"):  # \x01: a concatenation's gap
                notes.setdefault("may_build_a_name", []).append(f"{label}: {text!r}")
        if made != text:
            changed[index] = made
            if index in literals:
                notes.setdefault("literals_changed", []).append(f"{label}: {text!r}")
    return _rewrite_class_strings(data, changed) if changed else data


def _entries(jar: Path) -> dict[str, bytes]:
    from bridgeforge.zipsafe import read_limited

    with zipfile.ZipFile(jar) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(set(names)) != len(names):
            raise RenameError(f"{jar.name} holds an entry twice")
        if any("\\" in info.orig_filename for info in infos):
            raise RenameError(f"{jar.name} has a backslash in an entry's name, which Java and this tool read differently")
        if any(_SIGNATURE.fullmatch(name) for name in names):
            raise RenameError(f"{jar.name} is signed: changing it would break its signature")
        return {info.filename: read_limited(archive, info) for info in infos}


def _own_jars(copy: Path) -> list[Path]:
    """The jars the copy loads. mod_info.json may name one by any path; one outside the copy would be another mod's or the game's.
    The path decides, not whether a file is there: a relative one means another file from the mod's folder than from the copy's."""
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.scan.scan_classfile import _loaded_mod_jars

    jars = {jar.resolve(): None for jar in _loaded_mod_jars(copy)}
    named = (read_mod_info(copy) or {}).get("jars")
    declared = [(copy / entry).resolve() for entry in named if isinstance(entry, str)] if isinstance(named, list) else []
    outside = next((jar for jar in [*declared, *jars] if not jar.is_relative_to(copy)), None)
    if outside is not None:
        raise RenameError(f"the mod names a jar outside its own folder: {outside.name}")
    if not jars:
        raise RenameError("the mod loads no jar")
    return list(jars)


def _write_jar(jar: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def _belongs(entry: str, old: str) -> bool:
    path = old.replace(".", "/")
    return entry == path + ".class" or (entry.startswith(path + "$") and entry.endswith(".class"))


def _check_names(mod: Path, jars: dict[Path, dict[str, bytes]], core: Path, pairs: dict[str, str], plugin: str | None) -> None:
    from bridgeforge.linkage import _class_names
    from bridgeforge.scan.scan_jarchecks import _vanilla_loose_script_fqns

    held = [entry for entries in jars.values() for entry in entries]
    if not _class_names(core / "starfarer.api.jar"):
        raise RenameError("the core's starfarer.api.jar cannot be read")
    core_entries = {name + ".class" for jar in sorted(core.glob("*.jar")) for name in _class_names(jar)}
    core_entries |= {name.replace(".", "/") + ".class" for name in _vanilla_loose_script_fqns(core)}
    if len(set(pairs.values())) != len(pairs) or set(pairs) & set(pairs.values()):
        raise RenameError("two classes would share a name, or one takes another's old name")
    for old, new in pairs.items():
        if any((match := _VERSIONED.fullmatch(entry)) and _belongs(match.group(1), old) for entry in held):
            raise RenameError(f"a multi-release jar has another version of {old}")
        count = held.count(old.replace(".", "/") + ".class")
        if count != 1:
            raise RenameError(f"{old} is in {count} of the mod's loaded jars; it must be in exactly one")
        if plugin and (plugin == old or plugin.startswith(old + "$")):
            raise RenameError(f"{old} is the mod's plugin, which mod_info.json names")
        if any(_belongs(entry, new) for entry in [*held, *core_entries]) or (mod / (new.replace(".", "/") + ".java")).exists():
            raise RenameError(f"{new} already exists in the mod or the game")
        if any(_belongs(entry, old) for entry in core_entries):
            raise RenameError(f"the game itself has {old}: an alias would claim the game's own saved objects")


def _check_providers(copy: Path, pairs: dict[str, str], providers: list[Path], mod_id: str) -> list[str]:
    """Refuses a new name another mod in the provider roots has; returns the mods there that still have an old one."""
    from bridgeforge.bytecode.java_toolchain import _folders_by_id
    from bridgeforge.linkage import _class_names
    from bridgeforge.scan.scan_classfile import _loaded_mod_jars

    beside = set()
    for other, folder in sorted(_folders_by_id(providers).items()):
        if other == mod_id or folder == copy:
            continue
        names = {name for jar in _loaded_mod_jars(folder) for name in _class_names(jar)}
        for old, new in pairs.items():
            old_path, new_path = old.replace(".", "/"), new.replace(".", "/")
            if new_path in names or (folder / (new_path + ".java")).exists():
                raise RenameError(f"{other} already has {new}: all enabled mods share one class loader (RC8-68)")
            if old_path in names or (folder / (old_path + ".java")).exists():
                beside.add(other)
    return sorted(beside)


def _in_jar_mentions(jar: str, entries: dict[str, bytes], pairs: dict[str, str]) -> list[str]:
    """Sources and manifests inside the jar that name an old class; any other such file is refused, since code may read it."""
    found = []
    for name, data in entries.items():
        if name.endswith(".class"):
            continue
        text = data.decode("latin-1")
        if not any(_dotted(old).search(name + "\n" + text) or _path(old).search(text) for old in pairs):
            continue
        if not name.endswith((".java", ".kt")) and name != "META-INF/MANIFEST.MF":
            raise RenameError(f"{jar} holds {name}, which names a renamed class")
        found.append(f"{jar}!{name}")
    return found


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
            named = _dotted(old).search(made) or _path(old).search(made)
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
            if _path(old).search(made):
                raise RenameError(f"{rel} names {old} as a path")
        if made != text:
            atomic_write_bytes(path, made.encode("latin-1"))
            changed.add(rel)
    return changed, sorted(set(mentions))


def _alias_line(name: str, target: str) -> str:
    return f'        xstream.alias("{name}", {target.replace("$", ".")}.class);'


def plugin_source(aliases: dict[str, str], base: str | None, plugin: str) -> str:
    """The generated plugin. Its aliases come first, so one the mod's own plugin registers for the same class still decides."""
    lines = "".join(_alias_line(name, target) + "\n" for name, target in aliases.items())
    return (f"package {plugin.rpartition('.')[0]};\n\n/** Generated by BridgeForge (94.G5): saves made before the classes were renamed still load. */\n"
            f"public class {PLUGIN_NAME} extends {(base or 'com.fs.starfarer.api.BaseModPlugin').replace('$', '.')} {{\n    @Override\n"
            f"    public void configureXStream(com.thoughtworks.xstream.XStream xstream) {{\n{lines}"
            f"        super.configureXStream(xstream);\n    }}\n}}\n")


def _compile(copy: Path, core: Path, providers: list[Path], aliases: dict[str, str], base: str | None,
             plugin: str) -> tuple[bytes, list[str]]:
    """The plugin's class file, and the nested classes it could not name."""
    import os

    from bridgeforge.bytecode.java_toolchain import assemble_classpath, find_jdk, run_javac

    jdk = find_jdk()
    if jdk is None:
        raise RenameError("no JDK found to compile the alias plugin")
    classpath = os.pathsep.join(str(p) for p in assemble_classpath(copy, core, providers).entries())

    def attempt(chosen: dict[str, str]):
        with tempfile.TemporaryDirectory(prefix="bf-gene-rename-") as folder:
            source = Path(folder) / "src" / f"{PLUGIN_NAME}.java"
            source.parent.mkdir(parents=True)
            source.write_bytes(plugin_source(chosen, base, plugin).encode("utf-8"))
            run = run_javac(jdk.javac, classpath, [source], Path(folder) / "out")
            made = Path(folder) / "out" / (plugin.replace(".", "/") + ".class")
            return (made.read_bytes() if run.success and made.is_file() else None), run

    kept = dict(aliases)
    while True:  # javac may report a name it cannot reach only once the others are gone; each round drops at least one
        data, run = attempt(kept)
        if data is not None:
            return data, sorted(set(aliases) - set(kept))
        lines = plugin_source(kept, base, plugin).splitlines()
        failed = {lines[line - 1] for error in run.errors if isinstance(line := error.get("line"), int) and 0 < line <= len(lines)}
        left = {name: target for name, target in kept.items() if "$" not in target or _alias_line(name, target) not in failed}
        if len(left) == len(kept):
            raise RenameError(f"javac refused the alias plugin: {run.errors[0].get('message') if run.errors else run.why}")
        kept = left


def _set_plugin(copy: Path, base: str | None, plugin: str) -> None:
    from bridgeforge.genome.insertion import _text_of, _write, add_keys
    from bridgeforge.mod_files import read_mod_info

    path = copy / "mod_info.json"
    text, bom = _text_of(path)
    if base is None:
        _write(path, add_keys(text, {"modPlugin": plugin}, "mod_info.json"), bom=bom)
        return
    wanted = {**(read_mod_info(copy) or {}), "modPlugin": plugin}
    found = list(re.finditer(rf"([\"']modPlugin[\"']\s*:\s*[\"']){re.escape(base)}(?=[\"'])", text))
    for match in found:
        _write(path, text[:match.start()] + match.group(1) + plugin + text[match.end():], bom=bom)
        if read_mod_info(copy) == wanted:  # not one in a comment
            return
    raise RenameError("mod_info.json's modPlugin line could not be changed exactly")


def check_save(save: Path, pairs: dict[str, str], registered: set[str]) -> dict:
    """Every place `save` names a renamed class must be one XStream resolves through an alias in `registered`; the save is read whole."""
    from bridgeforge.save.save_reader import campaign_xml_path

    path = campaign_xml_path(save)
    counts: dict[str, int] = {}
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for old in pairs:
            escaped = old.replace("_", "__")  # in a tag XStream writes `_` as `__` and `$` as `_-`
            for form in sorted({old, escaped, old.replace(".", "/")}):
                for match in re.finditer(rb"(?<![\w.$/])" + re.escape(form.encode()) + rb"[\w.$/-]*", data):
                    before, text = data[max(0, match.start() - 24):match.start()], match.group().decode()
                    tag = before.endswith((b"<", b"</"))
                    name = re.sub(r"_[_-]", lambda m: "_" if m.group() == "__" else "$", text.rstrip("/")) if tag else text
                    held = re.sub(r"(?:-array)+\Z", "", name)
                    if re.match(r"\w", name.replace("/", ".")[len(old):]) or not name.replace("/", ".").startswith(old):
                        continue  # another class whose name starts the same
                    if not tag and not _MAPPED_ATTRIBUTE.search(before):
                        raise RenameError(f"{path.parent.name} holds {name} as text, which no alias changes")
                    if held not in registered:
                        raise RenameError(f"{path.parent.name} holds {held}, whose old name cannot be registered")
                    counts[held] = counts.get(held, 0) + (0 if before.endswith(b"</") else 1)
    return {"save": str(save), "renamed_classes_in_it": dict(sorted(counts.items()))}


def _check_clean(copy: Path, jars: list[Path], pairs: dict[str, str]) -> None:
    from bridgeforge.translation_formats import _class_utf8_table

    for jar in jars:
        for name, data in _entries(jar).items():
            if not name.endswith(".class") or _PLUGIN_ENTRY.fullmatch(name):
                continue
            texts = _class_utf8_table(data)[1].values()
            left = next((old for old in pairs if _belongs(name, old) or any(_internal(old).search(t) or _dotted(old).search(t) for t in texts)), None)
            if left:
                raise RenameError(f"{jar.relative_to(copy).as_posix()}: {name} still names {left}")


def _base_plugin(info: dict) -> str | None:
    named = info.get("modPlugin")
    if named is None:
        return None
    if not isinstance(named, str) or not _JAVA_NAME.fullmatch(named.strip()):
        raise RenameError(f"mod_info.json's modPlugin is not a class name: {named!r}")
    return named.strip()


def _rename(copy: Path, core: Path, pairs: dict[str, str], providers: list[Path]) -> dict:
    from bridgeforge.mod_files import read_mod_info

    info = read_mod_info(copy) or {}
    mod_id = str(info.get("id") or "").strip()
    if not mod_id:
        raise RenameError("mod_info.json gives no id")
    base, plugin = _base_plugin(info), plugin_class(mod_id)
    jars = {jar: _entries(jar) for jar in _own_jars(copy)}
    if any(_PLUGIN_ENTRY.fullmatch(entry) for held in jars.values() for entry in held):
        raise RenameError("the mod already has a generated rename plugin: rename from its original instead, all classes at once")
    plugin_jar = next((jar for jar, held in jars.items() if base and base.replace(".", "/") + ".class" in held), None)
    if base and plugin_jar is None:
        raise RenameError(f"the mod's plugin {base} is not in a loaded jar")
    _check_names(copy, jars, core, pairs, base)
    beside = _check_providers(copy, pairs, providers, mod_id)

    aliases, written, mentions = {}, set(), []
    notes: dict[str, list[str]] = {}
    for jar, held in jars.items():
        mentions += _in_jar_mentions(jar.relative_to(copy).as_posix(), held, pairs)
        made = {}
        for name, data in held.items():
            target = name
            for old, new in pairs.items():
                if _belongs(name, old):
                    target = new.replace(".", "/") + name[len(old):]
                    aliases[name[:-len(".class")].replace("/", ".")] = target[:-len(".class")].replace("/", ".")
            made[target] = rewrite_class(data, pairs, name, notes) if name.endswith(".class") else data
        if made != held:
            _write_jar(jar, made)
            jars[jar] = made
            written.add(jar.relative_to(copy).as_posix())
    files, left = _rename_in_files(copy, pairs)
    # An anonymous class (`$1`) and a name with an empty part have no form in source.
    nameable = {name: target for name, target in sorted(aliases.items())
                if _JAVA_NAME.fullmatch(name) and all(part and not part[0].isdigit() for part in target.split("$"))}
    data, refused = _compile(copy, core, providers, nameable, base, plugin)
    plugin_jar = plugin_jar or next(jar for jar, held in jars.items() if next(iter(pairs.values())).replace(".", "/") + ".class" in held)
    _write_jar(plugin_jar, {**jars[plugin_jar], plugin.replace(".", "/") + ".class": data})
    _set_plugin(copy, base, plugin)
    _check_clean(copy, list(jars), pairs)
    return {"written": written | files | {plugin_jar.relative_to(copy).as_posix(), "mod_info.json"}, "mentions": sorted([*mentions, *left]),
            "aliases": {n: t for n, t in nameable.items() if n not in refused}, "not_aliased": sorted({*refused, *(set(aliases) - set(nameable))}),
            "plugin": plugin, "beside": beside, "notes": {key: sorted(set(rows)) for key, rows in notes.items()}}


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
        made = _rename(out, core, pairs, [Path(p).resolve() for p in providers or []])
        stray = differences(mod, out) ^ made["written"]
        if stray:
            raise RenameError(f"the copy does not differ from the mod exactly where it was written: {', '.join(sorted(stray)[:5])}")
        checked = [check_save(Path(save), pairs, set(made["aliases"])) for save in saves or []]
        done = True
    finally:
        if not done and out.exists():
            safe_rmtree(out, [out.parent])
    return {"schema_version": SCHEMA_VERSION, "mode": "GENE_RENAME_CLASS", "mod": str(mod), "out": str(out), "renamed": pairs,
            "aliases": made["aliases"], "not_aliased": made["not_aliased"], "written": sorted(made["written"]),
            "plugin": made["plugin"], "mentions_left": made["mentions"], "saves": checked, "old_class_also_in": made["beside"],
            "literals_changed": made["notes"].get("literals_changed", []), "may_build_a_name": made["notes"].get("may_build_a_name", []),
            "not_checked": ["mods outside the provider roots that have or use an old class (do not enable the copy beside one that has it)",
                            *([] if checked else ["whether saves hold a class name as text, which no alias changes (--save)"]), "a load in the game"]}


def render(result: dict) -> str:
    lines = [f"Renamed in a copy: {result['out']}", *(f"- {old} -> {new}" for old, new in result["renamed"].items()),
             f"- old names registered for saves: {len(result['aliases'])}", "- written: " + ", ".join(result["written"])]
    if result["not_aliased"]:
        lines.append(f"- NOT registered (not public, or anonymous; a save holding one will not load): {', '.join(result['not_aliased'])}")
    if result["old_class_also_in"]:
        lines.append(f"- DO NOT ENABLE BESIDE (they still have the old class): {', '.join(result['old_class_also_in'])}")
    if result["literals_changed"]:
        lines.append(f"- texts changed in code; one used as a key in saved data would no longer find it: {'; '.join(result['literals_changed'][:5])}")
    if result["may_build_a_name"]:
        lines.append(f"- texts in code that may build the old name (not changed): {'; '.join(result['may_build_a_name'][:5])}")
    if result["mentions_left"]:
        lines.append(f"- old names left in files the game does not load: {', '.join(result['mentions_left'][:5])}")
    for save in result["saves"]:
        held = save["renamed_classes_in_it"]
        lines.append(f"- save {Path(save['save']).name}: " + (f"every mention goes through a registered name: {', '.join(f'{n} ({c})' for n, c in held.items())}"
                                                              if held else "it holds NONE of the renamed classes, so it proves nothing about them"))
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
    except (OSError, ValueError, IndexError, KeyError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:  # the last four: a bad jar
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result), end="\n" if args.json else "")
    return 0


__all__ = ["RenameError", "add_parser", "check_save", "parse_pair", "plugin_class", "plugin_source", "rename_classes", "render", "rewrite_class", "run_cli"]
