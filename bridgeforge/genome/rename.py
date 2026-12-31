"""`bridgeforge gene rename-class MOD --class OLD=NEW --out DIR`: a class renamed in a copy of a mod, its saves still loadable
(ROADMAP-3 94.G5, guardrail 5: "keep the donor's class names unless a collision forces a change; then generate XStream aliases").

A save names a mod's class by its full name, so a renamed class makes an older save unloadable. The copy gets a generated mod
plugin that registers each old name with the game's XStream (`ModPlugin.configureXStream`) for the renamed class, then does all
the mod's own plugin does. It extends that plugin, so a final one (every plain Kotlin class) is opened in the copy. An alias is used for writing too, so the copy's saves keep the old name.

- *Renamed:* the class and its nested classes, in every loaded jar (names, descriptors, signatures, and string literals that are
  exactly a class name, which are listed) and wherever a file under `data/` gives the full class name.
- *Refused, not guessed:* a declared jar that is missing or outside the mod; a class that is nested, missing or in two jars; a new
  name in another package (package-private access), or one the mod, the game, its loose scripts or a mod in a provider root has;
  the mod's plugin itself; a class loose scripts name; a rule command, which `rules.csv` calls by its simple name; the class name
  as a word of a longer string literal or in a file inside a jar; a mod that registers package aliases, which work below class
  aliases; a signed jar, or a multi-release one holding the class; a plugin not in a jar.
- *Proof:* no loaded class or data file names an old class any more but the generated plugin, and no other file changed. For each
  `--save`, the whole save names a renamed class only where XStream resolves it through a registered alias: a tag, or a `cl`,
  `enum-type`, `defined-in` or `resolves-to` attribute, arrays included.
- *No alias helps* a class name saved as text, which XStream writes for a field of type `Class` and a mod may write as a string or
  use in a memory key. A `--save` holding one is refused, whatever stands beside the name; without `--save` this is not known.
- *Not checked:* names a mod builds from parts, or uses as a key in saved data (what can be seen of both is listed); files outside
  `data/`, which are listed when they name the class; other mods that use the old class. The copy must not be enabled beside a mod
  that still has the old class: the alias would claim that mod's saved objects. Behaviour in the game needs a live load.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import zipfile
import zlib
from collections.abc import Collection
from pathlib import Path

SCHEMA_VERSION = 1
_ACC_FINAL = 0x0010
PLUGIN_NAME = "RenamedClassesPlugin"
_PLUGIN_ENTRY = re.compile(rf"bfgene/renamed_\w+/{PLUGIN_NAME}\.class", re.ASCII)
_JAVA_NAME = re.compile(r"[A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*", re.ASCII)
_VERSIONED = re.compile(r"META-INF/versions/\d+/(.+)", re.IGNORECASE)
# The attributes whose value XStream resolves through its mapper, so through an alias ("cl" is the game's name for "class").
_MAPPED = frozenset({b"cl", b"class", b"enum-type", b"defined-in", b"resolves-to"})
_ATTRIBUTE = re.compile(rb"""\s([\w:.-]+)=(["'])([^"']*)\Z""")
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


def _mentions(text: str, old: str, classes: Collection[str]) -> bool:
    """Whether `text` holds the old name anywhere, with a dot or a slash between its parts, whatever stands beside it. Another
    class's longer name (one of `classes`) and the same name inside another package do not count."""
    for separator in "./":
        for match in re.finditer(re.escape(old.replace(".", separator)), text):
            if re.search(rf"\w{re.escape(separator)}\Z", text[max(0, match.start() - 2):match.start()], re.ASCII):
                continue
            more = re.match(r"\w[\w$]*", text[match.end():], re.ASCII)
            if not (more and old + more.group() in classes):
                return True
    return False


def rewrite_class(data: bytes, pairs: dict[str, str], label: str, classes: Collection[str], notes: dict[str, list[str]] | None = None) -> bytes:
    """The class file with every old name replaced in its constant pool; code and every other constant are untouched. `classes` are
    the mod's own, by full name. `notes` collects the string literals changed, and the ones to look at by hand."""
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
            if made == old or (made.startswith(old + "$") and made in classes):
                made = new + made[len(old):]
            elif _dotted(old).search(made) or _path(old).search(made) or (made.startswith("[") and _mentions(made, old, classes)):
                raise RenameError(f"{label} has {old} inside a longer text, which may name the class: {made[:80]!r}")
            elif text == simple or text == package + "." or text.startswith(package + ".\x01") \
                    or _mentions(made, old, classes):  # \x01: a concatenation's gap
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
    from bridgeforge.mod_files import jar_entries, read_mod_info
    from bridgeforge.scan.scan_classfile import _loaded_mod_jars

    jars = {jar.resolve(): None for jar in _loaded_mod_jars(copy)}
    declared = [(copy / entry).resolve() for entry in jar_entries(read_mod_info(copy))]
    if not declared:
        raise RenameError("mod_info.json declares no jar")
    outside = next((jar for jar in [*declared, *jars] if not jar.is_relative_to(copy)), None)
    if outside is not None:
        raise RenameError(f"the mod names a jar outside its own folder: {outside.name}")
    missing = next((jar for jar in declared if not jar.is_file()), None)
    if missing is not None:
        raise RenameError(f"mod_info.json names a jar that is not there: {missing.name}")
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


def plugin_source(aliases: dict[str, str], base: str | None, plugin: str) -> str:
    """The generated plugin. Its aliases come first, so one the mod's own plugin registers for the same class still decides. A class
    is looked up by name: that reaches private and anonymous ones, and does not run its static code."""
    lines = "".join(f'            xstream.alias("{name}", Class.forName("{target}", false, loader));\n' for name, target in aliases.items())
    return (f"package {plugin.rpartition('.')[0]};\n\n/** Generated by BridgeForge (94.G5): saves made before the classes were renamed still load. */\n"
            f"public class {PLUGIN_NAME} extends {(base or 'com.fs.starfarer.api.BaseModPlugin').replace('$', '.')} {{\n    @Override\n"
            f"    public void configureXStream(com.thoughtworks.xstream.XStream xstream) {{\n"
            f"        ClassLoader loader = {PLUGIN_NAME}.class.getClassLoader();\n        try {{\n{lines}"
            f"        }} catch (ClassNotFoundException missing) {{\n            throw new RuntimeException(missing);\n        }}\n"
            f"        super.configureXStream(xstream);\n    }}\n}}\n")


def _opened(data: bytes) -> bytes:
    """The class file without ACC_FINAL on the class, so the generated plugin can extend it; the same bytes when it is not final."""
    from bridgeforge.atlas.atlas_classfile import _read_pool

    at = _read_pool(data)[1]  # the access flags follow the constant pool
    flags = int.from_bytes(data[at:at + 2], "big") & ~_ACC_FINAL
    return data[:at] + flags.to_bytes(2, "big") + data[at + 2:]


def _compile(copy: Path, core: Path, providers: list[Path], aliases: dict[str, str], base: str | None, plugin: str) -> bytes:
    """The plugin's class file."""
    from bridgeforge.bytecode.java_toolchain import assemble_classpath, find_jdk, run_javac

    jdk = find_jdk()
    if jdk is None:
        raise RenameError("no JDK found to compile the alias plugin")
    with tempfile.TemporaryDirectory(prefix="bf-gene-rename-") as folder:
        source = Path(folder) / "src" / f"{PLUGIN_NAME}.java"
        source.parent.mkdir(parents=True)
        source.write_bytes(plugin_source(aliases, base, plugin).encode("utf-8"))
        run = run_javac(jdk.javac, assemble_classpath(copy, core, providers).classpath(), [source], Path(folder) / "out")
        made = Path(folder) / "out" / (plugin.replace(".", "/") + ".class")
        if not run.success or not made.is_file():
            raise RenameError(f"javac refused the alias plugin: {run.errors[0].get('message') if run.errors else run.why}")
        return made.read_bytes()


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


def _mapped_name(data: bytes, at: int) -> tuple[str, bool] | None:
    """(name, whether it opens an element) when the text at `at` is in a tag's name or in the value of an attribute XStream maps to a
    class; None when it is any other text."""
    start = max(data.rfind(b"<", max(0, at - 4096), at), data.rfind(b">", max(0, at - 4096), at))
    if start < 0 or data[start:start + 1] != b"<":
        return None
    before = data[start + 1:at]
    if not re.search(rb"\s", before):
        whole = re.match(rb"/?([^\s/>]*)", data[start + 1:start + 4096])
        name = whole.group(1).decode("utf-8", "replace") if whole else ""
        return re.sub(r"_[_-]", lambda m: "_" if m.group() == "__" else "$", name), not before.startswith(b"/")
    attribute = _ATTRIBUTE.search(before)
    if attribute is None or attribute.group(1) not in _MAPPED:
        return None
    end = data.find(attribute.group(2), at)
    return (attribute.group(3) + data[at:end]).decode("utf-8", "replace"), True


def check_save(save: Path, pairs: dict[str, str], registered: Collection[str], classes: Collection[str] = (), literals: Collection[str] = ()) -> dict:
    """Every place `save` names a renamed class must be one XStream resolves through an alias in `registered`; the save is read whole.
    `classes` are the mod's classes and `literals` its code's string literals, by which a short name of its own is known."""
    from bridgeforge.save.save_reader import campaign_xml_path, open_campaign

    path = campaign_xml_path(save)
    with open_campaign(path) as stream:
        data = stream.read()
    where = path.parent.name
    counts: dict[str, int] = {}
    for old in pairs:
        simple = old.rpartition(".")[2]
        # In a tag XStream writes `_` as `__` and `$` as `_-`.
        forms = {form.encode() for name in (old, old.replace(".", "/")) for form in (name, name.replace("_", "__"))}
        for form in forms:
            for match in re.finditer(re.escape(form), data):
                mapped = _mapped_name(data, match.start())
                if mapped is None:
                    around = data[max(0, match.start() - 2):match.end() + 200].decode("utf-8", "replace")
                    if form in (old.encode(), old.replace(".", "/").encode()) and _mentions(around, old, classes):
                        raise RenameError(f"{where} holds {old} as text, which no alias changes: {around[:80]!r}")
                    continue
                name, opens = mapped
                held = re.sub(r"(?:-array)+\Z", "", name)
                if held == old or held.startswith(old + "$"):
                    if held not in registered:
                        raise RenameError(f"{where} holds {held}, which the mod's jars do not have, so its old name is not registered")
                    counts[held] = counts.get(held, 0) + (1 if opens else 0)
                elif not _JAVA_NAME.fullmatch(held):  # a plain name that is not ours is another class's
                    raise RenameError(f"{where} names {held}, which holds {old} in a form no alias covers")
        short = re.escape(simple.replace("_", "__").encode())
        bare = re.search(rb"<" + short + rb"[\s/>]|\s(?:" + rb"|".join(sorted(_MAPPED)) + rb")=[\"']" + re.escape(simple.encode()) + rb"[\"']", data)
        if bare and simple not in literals:
            raise RenameError(f"{where} names {simple} without its package, and no text in the mod's code registers that name")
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


def _literals(jars: dict[Path, dict[str, bytes]]) -> set[str]:
    """Every string literal in the mod's code. A mod that registers package aliases is refused: they apply below class aliases."""
    from bridgeforge.scan.scan_classfile import _parse_class_file

    found: set[str] = set()
    for held in jars.values():
        for name, data in held.items():
            parsed = _parse_class_file(data) if name.endswith(".class") else None
            if parsed is None:
                continue
            if "aliasPackage" in parsed.utf8_values:
                raise RenameError(f"{name} registers a package alias, which would hide the old name from the generated one")
            found.update(parsed.string_constants)
    return found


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

    classes = {entry[:-len(".class")].replace("/", ".") for held in jars.values() for entry in held if entry.endswith(".class")}
    literals = _literals(jars)
    aliases, written, mentions, opened = {}, set(), [], False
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
            made[target] = rewrite_class(data, pairs, name, classes, notes) if name.endswith(".class") else data
            if jar == plugin_jar and base and name == base.replace(".", "/") + ".class":
                was = made[target]
                made[target] = _opened(was)
                opened = made[target] != was
        if made != held:
            _write_jar(jar, made)
            jars[jar] = made
            written.add(jar.relative_to(copy).as_posix())
    files, left = _rename_in_files(copy, pairs)
    odd = next((name for name in aliases if not _JAVA_NAME.fullmatch(name)), None)
    if odd is not None:
        raise RenameError(f"{odd!r} is not a plain class name")
    aliases = dict(sorted(aliases.items()))
    data = _compile(copy, core, providers, aliases, base, plugin)
    plugin_jar = plugin_jar or next(jar for jar, held in jars.items() if next(iter(pairs.values())).replace(".", "/") + ".class" in held)
    _write_jar(plugin_jar, {**jars[plugin_jar], plugin.replace(".", "/") + ".class": data})
    _set_plugin(copy, base, plugin)
    _check_clean(copy, list(jars), pairs)
    return {"written": written | files | {plugin_jar.relative_to(copy).as_posix(), "mod_info.json"}, "mentions": sorted([*mentions, *left]),
            "aliases": aliases, "classes": classes, "literals": literals, "plugin": plugin, "opened": opened, "beside": beside, "notes": {key: sorted(set(rows)) for key, rows in notes.items()}}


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
    linked = next((p for p in [mod, *sorted(mod.rglob("*"))] if is_link(p)), None)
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
        checked = [check_save(Path(save), pairs, made["aliases"], made["classes"], made["literals"]) for save in saves or []]
        done = True
    finally:
        if not done and out.exists():
            safe_rmtree(out, [out.parent])
    return {"schema_version": SCHEMA_VERSION, "mode": "GENE_RENAME_CLASS", "mod": str(mod), "out": str(out), "renamed": pairs,
            "aliases": made["aliases"], "written": sorted(made["written"]),
            "plugin": made["plugin"], "plugin_opened": made["opened"], "mentions_left": made["mentions"], "saves": checked, "old_class_also_in": made["beside"],
            "literals_changed": made["notes"].get("literals_changed", []), "may_build_a_name": made["notes"].get("may_build_a_name", []),
            "not_checked": ["mods outside the provider roots that have or use an old class (do not enable the copy beside one that has it)",
                            *([] if checked else ["whether saves hold a class name as text, which no alias changes (--save)"]), "a load in the game"]}


def _some(rows: list[str], most: int = 5) -> str:
    return "; ".join(rows[:most]) + (f"; and {len(rows) - most} more (--json)" if len(rows) > most else "")


def render(result: dict) -> str:
    lines = [f"Renamed in a copy: {result['out']}", *(f"- {old} -> {new}" for old, new in result["renamed"].items()),
             f"- old names registered for saves: {len(result['aliases'])}", "- written: " + ", ".join(result["written"])]
    if result["plugin_opened"]:
        lines.append("- the mod's own plugin class was final (every plain Kotlin class is); in the copy it is not, so the generated plugin can extend it")
    if result["old_class_also_in"]:
        lines.append(f"- DO NOT ENABLE BESIDE (they still have the old class): {', '.join(result['old_class_also_in'])}")
    if result["literals_changed"]:
        lines.append(f"- texts changed in code; one used as a key in saved data would no longer find it: {_some(result['literals_changed'])}")
    if result["may_build_a_name"]:
        lines.append(f"- texts in code to look at, which hold or may build the old name (not changed): {_some(result['may_build_a_name'])}")
    if result["mentions_left"]:
        lines.append(f"- files that still name the old class (not changed; fix any the mod's code reads): {_some(result['mentions_left'])}")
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
