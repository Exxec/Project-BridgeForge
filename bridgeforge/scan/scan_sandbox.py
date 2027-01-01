"""What the game's script class loader refuses, in one place (docs/RC8_BEHAVIOUR.md RC8-40, RC8-98; ROADMAP-3 106.3).

Every mod class, from a jar or a loose script, resolves the classes it names through the game's `ScriptClassLoader`. Its
`loadClass` throws SecurityException for some names, the first time code naming one runs, or when a class extending one loads. `game_refuses` copies that method's
rule; the scan, `rebuild-jar`, `patch-jar-class` and `delegate-method` all ask it.
"""
from __future__ import annotations

import re
import struct
from collections.abc import Iterable, Iterator
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..models import ScanResult
from .scan_classfile import _iter_jar_class_files, _parse_class_file, mod_jar_class_names
from .scan_common import _relative
from .scan_javatext import _blank_java_comments
from .scan_once import once_per_scan

# javap of RC10 com.fs.starfarer.loading.scripts.ScriptClassLoader.loadClass, 2026-12-28 (RC8-98): a name starting with one of
# these prefixes is refused unless it equals one of the names below it. "java.nio.file.File" is a prefix of Files, FileSystem and
# FileVisitor, but not of Path or Paths.
_REFUSED_PREFIXES: dict[str, frozenset[str]] = {
    "java.io": frozenset(f"java.io.{name}" for name in (
        "BufferedInputStream", "BufferedReader", "FilterInputStream", "InputStreamReader", "Reader", "Serializable",
        "InvalidClassException", "ObjectStreamException", "InputStream", "IOException", "PrintStream", "PrintWriter",
        "ByteArrayInputStream", "FilterOutputStream", "OutputStream", "Closeable", "Flushable", "StringReader", "FileReader")),
    "java.nio.file.File": frozenset(),
    "javax.script": frozenset(),
    "java.util.prefs": frozenset(),
    "java.lang.reflect": frozenset(f"java.lang.reflect.{name}" for name in (
        "AnnotatedElement", "InvocationTargetException", "Type", "GenericDeclaration")),
}
_REFUSED_NAMES = frozenset({"sun.reflect.misc.MethodUtil"})

# The JDK classes a wildcard import of a refused package can mean. A script's own `Foo` beside `import java.io.*;` is not one.
_PACKAGE_CLASSES: dict[str, tuple[str, ...]] = {
    "java.io": tuple("""Bits BufferedOutputStream BufferedWriter ByteArrayOutputStream CharArrayReader CharArrayWriter
        CharConversionException Console DataInput DataInputStream DataOutput DataOutputStream EOFException Externalizable File
        FileDescriptor FileFilter FileInputStream FileNotFoundException FileOutputStream FilePermission FileWriter FilenameFilter
        FilterReader FilterWriter InterruptedIOException InvalidObjectException LineNumberInputStream LineNumberReader
        NotActiveException NotSerializableException ObjectInput ObjectInputStream ObjectInputValidation ObjectOutput
        ObjectOutputStream ObjectStreamClass ObjectStreamConstants ObjectStreamField OptionalDataException OutputStreamWriter
        PipedInputStream PipedOutputStream PipedReader PipedWriter PushbackInputStream PushbackReader RandomAccessFile
        SequenceInputStream SerializablePermission StreamCorruptedException StreamTokenizer StringBufferInputStream StringWriter
        SyncFailedException UTFDataFormatException UncheckedIOException UnsupportedEncodingException WriteAbortedException
        Writer""".split()),
    "java.nio.file": tuple("""FileAlreadyExistsException FileStore FileSystem FileSystemAlreadyExistsException FileSystemException
        FileSystemLoopException FileSystemNotFoundException FileSystems FileVisitOption FileVisitResult FileVisitor Files""".split()),
    "javax.script": tuple("""AbstractScriptEngine Bindings Compilable CompiledScript Invocable ScriptContext ScriptEngine
        ScriptEngineFactory ScriptEngineManager ScriptException SimpleBindings SimpleScriptContext""".split()),
    "java.util.prefs": tuple("""AbstractPreferences BackingStoreException InvalidPreferencesFormatException NodeChangeEvent
        NodeChangeListener PreferenceChangeEvent PreferenceChangeListener Preferences PreferencesFactory""".split()),
    "java.lang.reflect": tuple("""AccessibleObject AnnotatedType Array Constructor Executable Field GenericArrayType
        InaccessibleObjectException InvocationHandler MalformedParameterizedTypeException MalformedParametersException Member Method
        Modifier Parameter ParameterizedType Proxy RecordComponent ReflectPermission TypeVariable UndeclaredThrowableException
        WildcardType""".split()),
}

_QUALIFIED = re.compile(r"(?<![\w$.])(?:java\.io|java\.nio\.file|javax\.script|java\.util\.prefs|java\.lang\.reflect|sun\.reflect\.misc)\.[A-Z][\w$]*")
_WILDCARD_IMPORT = re.compile(r"(?m)^\s*import\s+(java\.io|java\.nio\.file|javax\.script|java\.util\.prefs|java\.lang\.reflect)\s*\.\s*\*\s*;")
# A string that is exactly a class name, or an array of one (`[Ljava.lang.reflect.Field;`).
_CLASS_NAME_TEXT = re.compile(r"\"(?:\[+L)?([a-z][\w.$]*\.[A-Z][\w$]*);?\"")
_BOOTSTRAP = r"(?:null|(?:java\.lang\.)?(?:Class|Object|String)\.class\.getClassLoader\s*\(\s*\))"
_BOOTSTRAP_VARIABLE = re.compile(r"\bClassLoader\s+(\w+)\s*=\s*" + _BOOTSTRAP + r"\s*;")
_FOR_NAME_WITH_LOADER = re.compile(r"\bforName\s*\(\s*(\"[^\"]*\"|\w+)\s*,[^,()]*,\s*(" + _BOOTSTRAP + r"|\w+)\s*\)")
_TEXT_CONSTANT = re.compile(r"\bString\s+(\w+)\s*=\s*(\"[^\"]*\")\s*;")
_NOT_A_TYPE = r"(?:return|throws|throw|new|extends|implements|instanceof|case|import|package|else|assert)"
_VARIABLE = re.compile(r"(?<![\w$.])(?!" + _NOT_A_TYPE + r"\b)[\w.]+(?:<[^<>;]*>)?(?:\s*\[\s*\])*\s+([A-Z]\w*)\s*[=;,):]")
_USED_AS_TYPE = re.compile(r"(?:\bnew\s+([A-Z]\w*)|(?<![\w$.])([A-Z]\w*)(?:<[^<>;]*>)?(?:\s*\[\s*\])*\s+\w+\s*[=;,):])")
_ENUM = re.compile(r"\benum\s+\w+[^{;]*\{")
_CASE = re.compile(r"\bcase\s+([A-Z]\w*)\s*(?=:|->|,)")
_SINGLE_IMPORT = re.compile(r"(?m)^\s*import\s+[\w.]+\.(\w+)\s*;")
_SOURCE_DIRS = ("src", "jars/src", "src/src", "jars/source", "source")
# Read whether or not a jar holds the class; a source of the build folders leaves a class in a jar to the jar check (`src/` too
# since 2026-12-31: a class named only in a `throws` clause is harmless in the jar and was called refused in its source).
_ALWAYS_READ = ("data/scripts/",)
# Packages of libraries seen bundled whole with classes the game refuses (Done/, 2026-12-28): JOML in Fast Engine Rendering and
# Pearson Exotronics, the Kotlin runtime in LazyLib 3.0.0.
_BUNDLED_LIBRARY_PREFIXES = {"org/joml/": "JOML", "kotlin/": "Kotlin runtime", "kotlinx/": "Kotlin runtime"}
_LIBRARY_NAME = re.compile(r"(?:org/joml|kotlinx?)/[\w/$]*")


_METHOD_TYPE, _INVOKE_DYNAMIC = 16, 18  # constant pool tags
_DESCRIPTOR_CLASS = re.compile(r"L([\w/$]+);")


def game_refuses(name: str) -> bool:
    """Whether the game's script class loader throws SecurityException for this class (dotted or slashed name)."""
    dotted = name.replace("/", ".")
    return dotted in _REFUSED_NAMES or any(dotted.startswith(prefix) and dotted not in allowed
                                           for prefix, allowed in _REFUSED_PREFIXES.items())


def sandbox_forbidden(referenced_classes: Iterable[str], data: bytes | None = None) -> list[str]:
    """The classes among these that the game refuses: code naming one throws SecurityException when it runs (RC8-40). The safe
    form of reflection is a MethodHandle, with the reflect objects typed as Object. An array counts as its element class,
    which the JVM loads for it. With the class's bytes, a class named only in a method's `throws` clause is left out: the
    JVM never loads one for that."""
    elements = {name.lstrip("[").removeprefix("L").removesuffix(";") if name.startswith("[") else name for name in referenced_classes}
    if data is not None:
        elements |= _lambda_types(data)
    refused = sorted(name for name in elements if game_refuses(name))
    if refused and data is not None:
        idle = _named_only_in_throws(data)
        refused = [name for name in refused if name not in idle]
    return refused


def _lambda_types(data: bytes) -> set[str]:
    """Classes named only in the type of a lambda or method reference: the JVM loads them when it links one (RC10's script class
    loader, tried 2026-12-31). Empty when the class cannot be read."""
    from ..atlas.atlas_classfile import ClassFormatError, _read_pool

    try:
        pool, _pos = _read_pool(data)
        types = [pool.text(a) for tag, a, _b in pool.entries.values() if tag == _METHOD_TYPE]
        types += [pool.text(pool.entries[b][2]) for tag, _a, b in pool.entries.values() if tag == _INVOKE_DYNAMIC]
    except (struct.error, IndexError, KeyError, ClassFormatError):  # `jar-class-not-parsed` names such a class
        return set()
    return {name for descriptor in types for name in _DESCRIPTOR_CLASS.findall(descriptor)}


def _named_only_in_throws(data: bytes) -> set[str]:
    """Classes this class file names in a `throws` clause and nowhere its code or its header uses them; empty when unsure."""
    from ..atlas.atlas_classfile import ClassFormatError, _read_pool

    try:
        pool, pos = _read_pool(data)
        super_index, interfaces = struct.unpack_from(">HH", data, pos + 4)
        used = {super_index, *struct.unpack_from(f">{interfaces}H", data, pos + 8)}
        used |= {owner for tag, owner, _ in pool.entries.values() if tag in (9, 10, 11)}
        thrown: set[int] = set()
        for name, body, length in _member_attributes(data, pos + 8 + 2 * interfaces, pool):
            if name == "Exceptions":
                thrown |= set(struct.unpack_from(f">{(length - 2) // 2}H", data, body + 2))
            elif name == "Code":
                used |= _code_classes(data, body)
        names = {pool.class_name(index) for index in used}
        return {pool.class_name(index) for index in thrown} - names
    except (struct.error, IndexError, KeyError, ClassFormatError):
        return set()


def _member_attributes(data: bytes, pos: int, pool) -> Iterator[tuple[str, int, int]]:
    """(name, body offset, length) of every attribute of every field and method; `pos` is the fields count."""
    for _ in ("fields", "methods"):
        count = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        for _ in range(count):
            attributes = struct.unpack_from(">H", data, pos + 6)[0]
            pos += 8
            for _ in range(attributes):
                name_index, length = struct.unpack_from(">HI", data, pos)
                yield pool.text(name_index), pos + 6, length
                pos += 6 + length


def _code_classes(data: bytes, body: int) -> set[int]:
    """Constant pool indexes a Code attribute's class instructions and catch clauses use (an ldc's too, whatever it loads)."""
    from ..atlas.atlas_classfile import _instruction_length

    length = struct.unpack_from(">I", data, body + 4)[0]
    code = data[body + 8:body + 8 + length]
    used, pc = set(), 0
    while pc < length:
        if code[pc] == 0x12:  # ldc
            used.add(code[pc + 1])
        elif code[pc] in (0x13, 0xbb, 0xbd, 0xc0, 0xc1, 0xc5):  # ldc_w, new, anewarray, checkcast, instanceof, multianewarray
            used.add(struct.unpack_from(">H", code, pc + 1)[0])
        pc += _instruction_length(code, pc)
    table = body + 8 + length
    for entry in range(struct.unpack_from(">H", data, table)[0]):
        used.add(struct.unpack_from(">H", data, table + 2 + 8 * entry + 6)[0])
    return used


def source_forbidden(text: str, siblings: frozenset[str] = frozenset()) -> list[str]:
    """The refused classes a Java source names: written out or imported, or by simple name through a wildcard import.
    `siblings`: the simple names of the classes in its own package, which win over a wildcard import."""
    code = _blank_java_comments(text, strings=True)
    found = {name for name in [*_QUALIFIED.findall(code), *_names_in_strings(_blank_java_comments(text))] if game_refuses(name)}
    packages = set(_WILDCARD_IMPORT.findall(code))
    if packages:
        own = siblings | set(_SINGLE_IMPORT.findall(code)) | set(re.findall(r"\b(?:class|interface|enum)\s+(\w+)", code)) | _names_of_values(code)
        # A type name: not a member (`x.File`) and not a call (`File(`) unless it is `new File(`.
        words = set(re.findall(r"\bnew\s+([A-Z]\w*)", code)) | set(re.findall(r"(?<![\w$.])([A-Z]\w*)\b(?!\s*\()", code))
        found |= {f"{package}.{name}" for package in packages for name in _PACKAGE_CLASSES[package] if name in words - own}
    return sorted(found)


def _names_in_strings(code: str) -> list[str]:
    """The classes named by a string that is nothing but the name. However it gets there, such a string goes to a class loader, and that
    is the script loader unless the call says otherwise: `forName(name)`, `getScriptClassLoader().loadClass(name)`. RC8-40's working
    form, `forName(name, false, Class.class.getClassLoader())`, asks the bootstrap loader and is left out, with the name written in the
    call or in a constant used only so."""
    bootstrap = set(_BOOTSTRAP_VARIABLE.findall(code))
    safe = [call for call in _FOR_NAME_WITH_LOADER.finditer(code) if not call.group(2).isidentifier() or call.group(2) in bootstrap | {"null"}]
    left_out = {call.start(1) for call in safe}
    by_constant = [call.group(1) for call in safe if call.group(1).isidentifier()]
    for constant in _TEXT_CONSTANT.finditer(code):
        name = constant.group(1)
        if name in by_constant and len(re.findall(rf"\b{name}\b", code)) == by_constant.count(name) + 1:
            left_out.add(constant.start(2))
    return [match.group(1) for match in _CLASS_NAME_TEXT.finditer(code) if match.start() not in left_out]


def _names_of_values(code: str) -> set[str]:
    """Capitalised names the source gives to a variable, a field or an enum constant and never uses as a type."""
    values = set(_VARIABLE.findall(code)) | set(_CASE.findall(code))
    for enum in _ENUM.finditer(code):
        depth, constants = 0, []
        for char in code[enum.end():]:
            depth += {"(": 1, "{": 1, ")": -1, "}": -1}.get(char, 0)
            if depth < 0 or depth == 0 and char == ";":
                break
            constants.append(char if depth == 0 else " ")
        values |= {part.split()[-1] for part in re.sub(r"[)}]", " ", "".join(constants)).split(",") if part.split()}
    return values - {name for pair in _USED_AS_TYPE.findall(code) for name in pair if name}


def _sandbox_sources(root: Path) -> Iterator[Path]:
    """Every script the game can compile (`data/**`, wherever the folder) and the source folders of the mod's jars."""
    jar_classes: set[str] | None = None
    seen: set[Path] = set()
    for folder in ("data", *_SOURCE_DIRS):
        for source in sorted((root / folder).rglob("*.java")) if (root / folder).is_dir() else []:
            if source in seen or "disabled_files" in source.relative_to(root).parts:
                continue
            seen.add(source)
            relative = _relative(root, source)
            if not relative.startswith(_ALWAYS_READ):
                jar_classes = mod_jar_class_names(root) if jar_classes is None else jar_classes
                in_source_root = relative if folder == "data" else source.relative_to(root / folder).as_posix()
                if in_source_root.removesuffix(".java").replace("/", ".") in jar_classes:
                    continue  # the jar's class is what runs, and it is checked itself
            yield source


_EXPLANATION = (
    "The game's script class loader throws SecurityException(\"File access and reflection are not allowed to scripts\") the first "
    "time this class's code that names one of these classes runs. It refuses java.io except a short list of streams and readers, "
    "java.nio.file.File*, java.lang.reflect except four names, javax.script and java.util.prefs (RC8-98). This is lazy (it can "
    "surface mid-combat), so a clean boot does not prove the class is safe. Remove the use, or use a class the game allows, before "
    "runtime testing."
)


def _scan_script_sandbox_forbidden_api(root: Path, result: ScanResult) -> None:
    """script-sandbox-forbidden-api: a mod class or script names a class the game's script class loader refuses. In a bundled
    library no mod code reaches it is `sandbox-forbidden-in-unused-library` instead: those classes are never loaded."""
    refused: list[tuple[Path, str, list[str]]] = []
    for jar, member, data in _iter_jar_class_files(root):
        info = _parse_class_file(data)
        forbidden = sandbox_forbidden(info.referenced_classes, data) if info else []
        if info and forbidden:
            refused.append((jar, info.this_class or member[:-6], forbidden))
    in_library = any(_library_of(name) for _, name, _ in refused)
    unused = _unreached_library_classes(root) if in_library else frozenset()
    idle: dict[tuple[Path, str], list[str]] = {}
    for jar, name, forbidden in refused:
        if name in unused:
            idle.setdefault((jar, _library_of(name)), []).append(name)
            continue
        result.add(id="script-sandbox-forbidden-api", category="bytecode", severity="critical", classification="MANUAL", confidence="HIGH",
                   explanation=_EXPLANATION, file=_relative(root, jar),
                   evidence=[f"class:{name.replace('/', '.')}", *[f"forbidden:{item.replace('/', '.')}" for item in forbidden]])
    # A utility mod ships its libraries for the mods that depend on it, as LazyLib does Kotlin: they may load these classes.
    for_others = str(result.metadata.get("utility", "")).strip().lower() == "true"
    for (jar, library), names in sorted(idle.items()):
        result.add(id="sandbox-forbidden-in-unused-library", category="bytecode", severity="medium" if for_others else "info", classification="REVIEW", confidence="HIGH",
                   explanation=(f"This jar bundles {library} classes that name classes the game's script class loader refuses (RC8-98), but "
                                "no class of this mod reaches them, directly or through the library, so this mod never loads them. "
                                + ("Another mod that uses the library through this one may. " if for_others else "") + "The probe's class sweep loads every class and reports them as refused all the same."),
                   file=_relative(root, jar), evidence=[f"library:{library}", f"class-count:{len(names)}", *first_items([n.replace("/", ".") for n in sorted(names)], 10)])
    _scan_sources_for_refused(root, result)


def _scan_sources_for_refused(root: Path, result: ScanResult) -> None:
    folders: dict[Path, frozenset[str]] = {}
    for source in _sandbox_sources(root):
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if source.parent not in folders:
            folders[source.parent] = frozenset(path.stem for path in source.parent.glob("*.java"))
        names = source_forbidden(text, folders[source.parent])
        if names:
            result.add(id="script-sandbox-forbidden-api", category="bytecode", severity="critical", classification="MANUAL", confidence="HIGH",
                       explanation=_EXPLANATION, file=_relative(root, source), evidence=first_items([f"forbidden:{name}" for name in names], 10))


def _library_of(name: str) -> str:
    return next((library for prefix, library in _BUNDLED_LIBRARY_PREFIXES.items() if name.startswith(prefix)), "")


@once_per_scan
def _unreached_library_classes(root: Path) -> set[str]:
    """Bundled library classes that no other class or script of the mod names, directly or through more library classes."""
    references: dict[str, set[str]] = {}
    waiting: set[str] = set()
    for _jar, _member, data in _iter_jar_class_files(root):
        info = _parse_class_file(data)
        if info is None:  # it may use the library: what its bytes name counts
            waiting |= set(_LIBRARY_NAME.findall(data.decode("latin-1").replace(".", "/")))
            continue
        if info.this_class == "module-info":  # a module's list of packages; nothing loads through it
            continue
        # Every constant: a class entry, a field's or method's type, and a string that names a class for Class.forName.
        named = {name for value in info.utf8_values for name in _LIBRARY_NAME.findall(value.replace(".", "/"))}
        if _library_of(info.this_class):
            references[info.this_class] = named
        else:
            waiting |= named
    waiting |= _library_names_in_sources(root, set(references))
    reached: set[str] = set()
    while waiting:
        name = waiting.pop()
        if name not in reached:
            reached.add(name)
            waiting |= references.get(name, set())
    return set(references) - reached


def _library_names_in_sources(root: Path, classes: set[str]) -> set[str]:
    """Library classes the mod's own sources name; `import org.joml.*;` names the whole package. The library's own sources do not count."""
    found: set[str] = set()
    for source in sorted(root.rglob("*.java")):
        try:
            text = _blank_java_comments(source.read_text(encoding="utf-8", errors="replace")).replace(".", "/")
        except OSError:
            continue  # `unreadable-source` reports it
        package = re.search(r"(?m)^\s*package\s+([\w/]+)", text)
        if package and _library_of(package.group(1) + "/"):
            continue
        for name in _LIBRARY_NAME.findall(text):
            found |= {item for item in classes if item.startswith(name)} if name.endswith("/") else {name}
    return found
