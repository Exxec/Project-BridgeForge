"""The classes one mod build (or the game's core) provides, under every name a save can give them. See `save_compat` for the
name forms and the attribution rules; the short names are in `save_aliases`."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import NamedTuple

from bridgeforge.bytecode.jar_audit import _is_jar_zip, _resolve_jar_classes
from bridgeforge.scan.scanner import _load_lenient_json_file, _loaded_mod_jars

from ..build_tag import BuildTagError, _find_mod_info
from .save_aliases import GAME_ALIASES, GAME_PACKAGES, XSTREAM_NAMES, PluginAliases, is_obfuscated_name, plugin_aliases


class SaveCompatError(ValueError):
    """Raised when a save or mod/jar path cannot be resolved or read for this check."""


def mod_root(source: Path) -> Path:
    """The folder that holds mod_info.json: `source`, or the mod one or two folders down (`original/<Mod>`). A folder that
    holds data or jars of its own (the game's core), or no mod at all, is returned as it is."""
    if (source / "data").is_dir() or any(source.glob("*.jar")):
        return source
    try:
        return _find_mod_info(source).parent
    except BuildTagError:
        return source


def _aliases_for_class(dotted_dollar: str) -> set[str]:
    """All save-alias forms a class's dotted-with-`$` name can appear as."""
    aliases = {dotted_dollar}
    if "$" in dotted_dollar:
        aliases.add(dotted_dollar.replace("$", "_-"))
    parts = dotted_dollar.split("$")
    first_simple = parts[0].rsplit(".", 1)[-1]
    simple_parts = [first_simple, *parts[1:]]
    if not any(part.isdigit() for part in simple_parts):
        # Top-level class: its own bare simple name is a legitimate alias. Nested class: only the outer+inner concatenation
        # names *this* class; the bare outer name names the outer class and must not be added here.
        aliases.add("".join(simple_parts))
    return aliases


def _package_of(dotted_dollar: str) -> str:
    base = dotted_dollar.split("$", 1)[0]
    return base.rsplit(".", 1)[0] if "." in base else ""


def _entry_names(jar_path: Path) -> dict[str, Path]:
    """Map each class entry in one jar/zip-containing-jar to that jar's path; empty for an archive without classes.

    Only entry *names* are needed for save-compat (unlike jar-audit, which also diffs bytecode), so the common case -- a real
    jar -- lists zip-member names without reading any class bytes. `_resolve_jar_classes` (which does read bytes) is reused only
    for the rarer "a .zip archive containing a .jar" release-package shape. A file that cannot be read raises SaveCompatError:
    as an empty index it read as a mod the save does not need (106.3 S9)."""
    try:
        with zipfile.ZipFile(jar_path) as archive:
            # Java does not read `\` in an entry's name as a folder: `a\Gone.class` is no class a.Gone. Python on Windows does, so the
            # name as it is written is what counts (93.48).
            names = [info.filename for info in archive.infolist() if not info.is_dir() and "\\" not in info.orig_filename]
            if _is_jar_zip(archive):
                return {name: jar_path for name in names if name.lower().endswith(".class")}
        if not any(name.lower().endswith(".jar") for name in names):
            return {}
        return {name: jar_path for name in _resolve_jar_classes(jar_path, None, "jar")}
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        raise SaveCompatError(f"{jar_path} cannot be read as a jar: {exc}") from exc


def _class_index(source: Path, notes: list[str] | None = None) -> dict[str, Path]:
    """internal class entry name (e.g. 'pkg/Outer$Inner.class') -> jar it was found in.

    `source` may be a mod directory (its loaded jars, per `_loaded_mod_jars`) or a single jar file / a .zip archive containing
    one. A jar mod_info.json lists must be readable; what else could not be read or found is added to `notes`.
    """
    if not source.exists():
        raise SaveCompatError(f"{source} does not exist.")
    if not source.is_dir():
        return _entry_names(source)
    from bridgeforge.mod_files import read_mod_info

    notes = [] if notes is None else notes
    info = read_mod_info(source) or {}
    listed = info.get("jars")
    declared = listed if isinstance(listed, list) else []
    for name in declared:
        if isinstance(name, str) and name.strip() and not (source / name).is_file():
            notes.append(f"mod_info.json lists {name}, which is not there")
    entries: dict[str, Path] = {}
    for jar in _loaded_mod_jars(source):
        try:
            entries.update(_entry_names(jar))
        except SaveCompatError:
            if declared:
                raise
            notes.append(f"{jar.name} cannot be read (mod_info.json does not list it)")
    return entries


def _dotted(entry_name: str) -> str:
    """'pkg/Outer$Inner.class' -> 'pkg.Outer$Inner'."""
    posix = entry_name.replace("\\", "/")
    if posix.lower().endswith(".class"):
        posix = posix[: -len(".class")]
    return posix.replace("/", ".")


# A string in the plugin's alias code that can be an alias although no class was read beside it: dotted, or like a class name.
_ALIAS_NAME = re.compile(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+|[A-Z][\w$]*")


def _registered_aliases(root: Path, entries: dict[str, Path]) -> tuple[str, PluginAliases]:
    """(the plugin class mod_info names, the XStream aliases it registers in `configureXStream`).

    The game writes an XStream alias into the save instead of the class name: Star Lords' LordsModPlugin aliases its classes to
    `faction.LawProposal`, `ai.LordAI` and more (owner's RC8 saves, 2026-11-17), Nexerelin's to `NexOpnMkt`."""
    try:
        info = _load_lenient_json_file(_find_mod_info(root))
    except BuildTagError:
        return "", PluginAliases()
    plugin = info.get("modPlugin") if isinstance(info, dict) else None
    if not isinstance(plugin, str) or not plugin.strip():
        return "", PluginAliases()
    return plugin.strip(), plugin_aliases(plugin.strip(), entries)


_COMMENT_OR_TEXT = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.DOTALL)
_TYPE_OR_BRACE = re.compile(r"\b(?:class|interface|enum)\s+([A-Za-z_$][\w$]*)|[{}]")


def _second_classes(root: Path, loose: frozenset[str]) -> dict[str, str]:
    """Top-level classes of the loose scripts that are not named like their file -> the file. The game compiles a script when it
    needs the class the file is named after; whether it finds the others when a save names one first is not known."""
    found: dict[str, str] = {}
    for path in sorted((root / "data").rglob("*.java")) if loose else ():
        try:
            text = _COMMENT_OR_TEXT.sub(" ", path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue  # a script nobody can read names no second class; its own class counts by its file name
        package = re.search(r"\bpackage\s+([\w.]+)\s*;", text)
        depth = 0
        for match in _TYPE_OR_BRACE.finditer(text):
            if match.group(1) is None:
                depth += 1 if match.group() == "{" else -1
            elif depth == 0 and match.group(1) != path.stem:
                found[(package.group(1) + "." if package else "") + match.group(1)] = path.name
    return found


def _script_declares(path: Path, inner: list[str]) -> bool:
    """Whether the script declares every named class of `Outer$A$B`. Numbered ones (`$1`, `$1Local`) are the compiler's, and a script
    nobody can read settles nothing: both count as there."""
    try:
        text = _COMMENT_OR_TEXT.sub(" ", path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return True
    declared = {match.group(1) for match in _TYPE_OR_BRACE.finditer(text)}
    return all(not name or name in declared for name in (part.lstrip("0123456789") for part in inner))


def _is_short(name: str) -> bool:
    """A name a save can only hold for a class when something registers it: XStream writes every other class in full."""
    return "." not in name


class ModClassIndex:
    """Alias index for one mod build, built from its loaded jars.

    `resolve` answers which classes a name may mean; `provides` whether the game finds a class under it. They differ for a short name
    the plugin does not register: the build has such a class, but XStream cannot tell (the game's own XStream, 2026-12-31). Where the
    plugin could not be read (`aliases_unread` says why), or there is none to read (a jar alone), every short name counts as registered.

    `broken_aliases` maps a name the plugin registers to the class it stands for when this build lacks that class; whether that is
    a fault depends on the package (`owns_package`): a plugin may alias a library's class. `unpaired_aliases` are registered names
    whose class is not known; `twice_registered` ones the plugin registers for two classes."""

    def __init__(self, source: Path):
        self.source = Path(source).expanduser().resolve()
        self.root = mod_root(self.source) if self.source.is_dir() else self.source
        self.notes: list[str] = []
        self.entries = _class_index(self.root, self.notes)
        self.canonical: set[str] = {_dotted(name) for name in self.entries}
        self.loose: frozenset[str] = frozenset()
        self.second_classes: dict[str, str] = {}
        self.broken_aliases: dict[str, str] = {}
        self.explicit_aliases: dict[str, str] = {}
        self.unpaired_aliases: set[str] = set()
        self.twice_registered: set[str] = set()
        self.aliases_unread = "" if self.root.is_dir() else "a jar alone does not show what its mod's plugin registers"
        self._inner: dict[str, bool] = {}
        if self.root.is_dir():
            # Loose .java scripts the game compiles at load are classes too: Emergent Threats' data/scripts/vice/listeners
            # read as CLASS_UNRESOLVED in the owner's RC8 save, its jar holding only patches (2026-11-17).
            from bridgeforge.scan.scan_jarchecks import _vanilla_loose_script_fqns

            self.loose = frozenset(_vanilla_loose_script_fqns(self.root))
            self.canonical |= self.loose
            self.second_classes = {name: file for name, file in _second_classes(self.root, self.loose).items() if name not in self.canonical}
        self.alias_to_classes: dict[str, set[str]] = {}
        self.packages: set[str] = {package for package in map(_package_of, self.canonical) if package}
        for canonical in self.canonical:
            for alias in _aliases_for_class(canonical) - GAME_ALIASES:
                self.alias_to_classes.setdefault(alias, set()).add(canonical)
        if self.root.is_dir():
            plugin, aliases = _registered_aliases(self.root, self.entries)
            self._add_registered(plugin, aliases)
            self.aliases_unread = aliases.unread
            if plugin and plugin.replace(".", "/") + ".class" not in self.entries:
                self.aliases_unread = f"its plugin {plugin} is " + ("a script" if plugin in self.canonical else "in none of its jars")

    def _add_registered(self, plugin: str, aliases: PluginAliases) -> None:
        self.twice_registered |= aliases.twice
        for alias, target in aliases.paired.items():
            self.explicit_aliases[alias] = target
            if target in self.canonical:
                self.alias_to_classes[alias] = {target}
            else:
                self.broken_aliases[alias] = target
                self.alias_to_classes.pop(alias, None)
            if _package_of(alias):
                self.packages.add(_package_of(alias))
        for alias in aliases.unpaired:
            if alias in self.alias_to_classes or alias in self.broken_aliases or not _ALIAS_NAME.fullmatch(alias):
                continue
            self.unpaired_aliases.add(alias)
            if _package_of(alias):
                self.packages.add(_package_of(alias))
            self.alias_to_classes[alias] = {plugin}

    @property
    def is_empty(self) -> bool:
        return not self.canonical

    def resolve(self, token: str) -> set[str] | None:
        found = self.alias_to_classes.get(token)
        if found is None and "$" in token and token.split("$", 1)[0] in self.loose:
            return {token} if self._script_has(token) else None
        return found

    def provides(self, token: str) -> bool:
        """Whether the game finds a class under this name of a save."""
        if not self.resolve(token):
            return False
        return not _is_short(token) or token in self.canonical or self.registers(token) or bool(self.aliases_unread)

    def _script_has(self, token: str) -> bool:
        """An inner class of a script the game compiles has no file of its own: the script's text tells."""
        found = self._inner.get(token)
        if found is None:
            outer, *inner = token.split("$")
            found = self._inner[token] = _script_declares(self.root / (outer.replace(".", "/") + ".java"), inner)
        return found

    def declared_fields(self, names: set[str]) -> set[str]:
        """Those of `names` that a class of this build declares as a field: a save writes `<IconId>` for a field too. Reads only the
        classes that hold such a name. In a script, a name that stands like a declared variable counts."""
        from bridgeforge.atlas.atlas_classfile import ClassFormatError, parse_class
        from bridgeforge.zipsafe import read_class

        wanted = {name: name.encode("utf-8") for name in names}
        found = self._script_variables(names)
        by_jar: dict[Path, list[str]] = {}
        for entry, jar in self.entries.items():
            by_jar.setdefault(jar, []).append(entry)
        for jar, entries in by_jar.items():
            with zipfile.ZipFile(jar) as archive:
                known = set(archive.namelist())
                for entry in entries:
                    data = read_class(archive, entry) if entry in known else None
                    if data is None or not any(text in data for name, text in wanted.items() if name not in found):
                        continue
                    try:
                        found |= {name for name, _descriptor, _flags in parse_class(data).fields if name in wanted}
                    except ClassFormatError:
                        continue  # a damaged class settles no name: the name stays open
        return found

    def _script_variables(self, names: set[str]) -> set[str]:
        """Those of `names` that a loose script writes after a type and before `;`, `=` or `,`, as it declares a variable."""
        if not names or not self.loose:
            return set()
        variable = re.compile(r"[\w$>\],]\s+(" + "|".join(map(re.escape, sorted(names))) + r")\s*[;=,]")
        found: set[str] = set()
        for name in sorted(self.loose):
            path = self.root / (name.replace(".", "/") + ".java")
            try:
                text = _COMMENT_OR_TEXT.sub(" ", path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue  # a script nobody can read settles no name: the name stays open
            found |= set(variable.findall(text))
        return found

    def registers(self, token: str) -> bool:
        """Whether the build's plugin gives a class this short name, as far as its code could be read."""
        return token in self.explicit_aliases or token in self.unpaired_aliases

    def owns_package(self, package: str) -> bool:
        return package in self.packages


# A bare (non-dotted) token is only worth considering as a class name if it looks like a Java simple class name: starts
# uppercase, and is not an ALL-CAPS field name like "WAYPOINTS" (real save data uses those for map/list field tags; no vanilla
# or mod class is ever referenced that way).
_PLAUSIBLE_SIMPLE_NAME = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def _looks_like_bare_class_name(token: str) -> bool:
    return bool(_PLAUSIBLE_SIMPLE_NAME.match(token)) and not token.isupper()


GAME = "the game"
NO_CORE = "no core was given, so it is not known whether the game has this class"
HELD, MISSING, OPEN, NOT_A_CLASS, UNSURE = "held", "missing", "open", "not a class", "unsure"


class Judged(NamedTuple):
    """What the installed classes say about one name of a save. HELD: `owners` provide it. MISSING: nobody does, and `owners` have
    its package or register it as an alias. OPEN: nobody does, and nothing says whose it is; `owners` then have a class that ends in the
    name, without registering it. UNSURE: `owners` have it, in a place
    the game may not find. `reason` explains the last three. `registered`: the owner's plugin registers the name for a class of a
    package of its own, so the owner is certain; a package alone can be shared."""

    kind: str
    owners: tuple[str, ...] = ()
    reason: str = ""
    registered: bool = False


class ClassProviders:
    """The classes a save is loaded with: the mods by id, and the game's core when one is given."""

    def __init__(self, mods: dict[str, ModClassIndex], vanilla: ModClassIndex | None) -> None:
        self.mods, self.vanilla = mods, vanilla
        self._known: dict[tuple[str, bool], Judged] = {}

    def judge(self, token: str, is_class: bool = False) -> Judged:
        """`is_class`: an attribute that names a class holds the token, so it is no field. Cached: a save names the same few thousand
        classes millions of times."""
        found = self._known.get((token, is_class))
        if found is None:
            found = self._known[token, is_class] = self._judge(token.replace("_-", "$"), is_class)
        return found

    def _holders(self, name: str) -> tuple[str, ...]:
        return tuple(mod_id for mod_id, index in self.mods.items() if index.provides(name))

    def _package_owners(self, package: str) -> tuple[str, ...]:
        owners = tuple(mod_id for mod_id, index in self.mods.items() if index.owns_package(package))
        return (*owners, GAME) if self.vanilla is not None and self.vanilla.owns_package(package) else owners

    def _judge(self, token: str, is_class: bool) -> Judged:
        holders = self._holders(token)
        if holders:
            return Judged(HELD, holders)
        if token in GAME_ALIASES or is_obfuscated_name(token) or is_class and token in XSTREAM_NAMES:
            return Judged(HELD, (GAME,))
        broken = [(mod_id, index.broken_aliases[token]) for mod_id, index in self.mods.items() if token in index.broken_aliases]
        if broken:
            return self._judge_broken(token, broken)
        if _is_short(token):
            return self._judge_short(token, is_class)
        if self.vanilla is not None and self.vanilla.provides(token):
            return Judged(HELD, (GAME,))
        return self._judge_dotted(token)

    def _judge_short(self, token: str, is_class: bool) -> Judged:
        # `val$current`, `this$0`: fields the compiler makes for an inner class, not classes.
        if not is_class and not _looks_like_bare_class_name(token.replace("$", "_")):
            return Judged(NOT_A_CLASS)
        owners = tuple(mod_id for mod_id, index in self.mods.items() if index.resolve(token))
        if owners:
            reason = ", ".join(owners) + " has a class that ends in this name, but its plugin does not register the name, so the game does not find it"
            return Judged(MISSING if is_class else OPEN, owners, reason)
        return Judged(OPEN, reason="a short class name nobody registers" if is_class else "unattributed simple name")

    def _judge_dotted(self, token: str) -> Judged:
        if token.startswith(("java.", "javax.", "jdk.", "sun.")):
            return Judged(HELD, (GAME,))
        if self.vanilla is None and token.startswith(GAME_PACKAGES):  # only a core could tell more
            owners = self._package_owners(_package_of(token))
            return Judged(OPEN, owners, NO_CORE) if owners else Judged(HELD, (GAME,))
        for mod_id, index in self.mods.items():
            file = index.second_classes.get(token.split("$", 1)[0])
            if file:
                return Judged(UNSURE, (mod_id,), f"a second class in {mod_id}'s script {file}: whether the game finds it when a save names it is not known")
        owners = self._package_owners(_package_of(token))
        if owners:
            return Judged(MISSING, owners, "nobody provides this class; its package belongs to " + ", ".join(owners))
        return Judged(OPEN, reason="unattributed dotted reference")

    def _judge_broken(self, token: str, broken: list[tuple[str, str]]) -> Judged:
        """An alias whose class is not in the mod that registers it: it may stand for another mod's class, or for a removed one."""
        for mod_id, target in broken:
            judged = self.judge(target)
            if judged.kind != HELD:
                return Judged(MISSING, (mod_id,), f"{mod_id} registers this name for {target}, a class nobody provides",
                              self.mods[mod_id].owns_package(_package_of(target)))
        return Judged(HELD, tuple(mod_id for mod_id, _target in broken))
