"""Finding and rewriting translatable text in each format a mod ships (split from translation.py, ROADMAP-3 96.5 A6).

CSV cells, JSON-like strings and keys, loose Java string literals, plain text lines and class-file string constants:
`_units` lists a file's units with exact spans, and the `_rewrite_*`/encode helpers put a translation back. translation.py
holds the export, prefill, apply and check workflows over them.
"""
from __future__ import annotations

import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path

from bridgeforge.campaign_layout import _constant_pool
from bridgeforge.game_csv import loader_records, loader_table, text_of
from bridgeforge.scan.scanner import _blank_java_comments, _parse_class_file
from bridgeforge.zipsafe import MAX_CLASS_BYTES, read_limited

CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
JSONLIKE_SUFFIXES = {".json", ".faction", ".ship", ".variant", ".wpn", ".proj", ".skin", ".system"}
MAX_TRANSLATION_BYTES = 64 * 1024 * 1024


class TranslationError(Exception):
    pass


def _has_cjk(text: str) -> bool:
    return bool(CJK.search(text))


# ---- CSV -----------------------------------------------------------------------------------------

def _translation_csv_text(raw: bytes) -> tuple[str, str, bool]:
    """Retain Project Go's established strict UTF-8/GB18030 CSV compatibility."""
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        return raw.decode("utf-8-sig"), "utf-8", bom
    except UnicodeDecodeError:
        if bom or not _is_chinese_gb18030(raw):
            raise
        return raw.decode("gb18030"), "gb18030", False


_CJK_RUN = re.compile(f"{CJK.pattern}{{2}}")


def _is_chinese_gb18030(raw: bytes) -> bool:
    """Whether the bytes are Chinese text and not a Western file that happens to decode: `It\\x92s` gives one rare character, and
    the whole table was then saved with wrong ones. Chinese text has characters side by side, and most of what is not ASCII in it is
    in the common set, GB2312."""
    try:
        text = raw.decode("gb18030")
    except UnicodeDecodeError:  # the answer; the caller raises its own error
        return False
    other = [char for char in text if ord(char) > 0x7F]
    common = "".join(other).encode("gb2312", errors="ignore").decode("gb2312")
    return bool(_CJK_RUN.search(text)) and 2 * len(common) > len(other)


def _is_rules(name: str) -> bool:
    return name.replace("\\", "/").rsplit("/", 1)[-1].lower() == "rules.csv"


def _csv_cells(text: str, name: str = ""):
    """Yield (row, col, start, end, value, quoted) for every cell as the game reads it, with raw spans; `name` is the file's name.
    Row 0 is the header, whose cells carry no span. A cell ended at its first inner quote before, where the game goes on: applying
    `"the "small" ship, LTD made"` left half a cell behind, and the game then read no row of the table (RC8-39, 106.3 A1)."""
    columns, records = loader_records(text, rules=_is_rules(name))
    for col, column in enumerate(columns):
        yield 0, col, 0, 0, column, False
    for row, record in enumerate(records, 1):
        for col, (value, start, end) in enumerate(record.cells):
            yield row, col, start, end, value, text[start:start + 1] == '"'


def _csv_commented(text: str, cells: list[tuple], header: list[str]) -> set[int]:
    """Rows with no player text: those the game drops, whose line starts with `#` (RC8-47), and a table's own notes, whose id does
    (FSF's rules.csv "#..." rows came back blank from the agent and blocked the whole mod, 2026-10-04). A name in quotes that
    starts with `#` is a real row."""
    id_col = header.index("id") if "id" in header else None
    return {row for row, col, start, _end, value, _quoted in cells
            if row and (col == 0 and text[start:start + 1] == "#" or col == id_col and value.lstrip().startswith("#"))}


def _csv_row_keys(cells: list[tuple]) -> tuple[list[str], dict[int, str]]:
    header = [value.strip() for row, col, s, e, value, q in cells if row == 0]
    id_col = header.index("id") if "id" in header else 0
    type_col = header.index("type") if "type" in header else None
    by_row: dict[int, dict[int, str]] = defaultdict(dict)
    for row, col, s, e, value, q in cells:
        by_row[row][col] = value
    keys: dict[int, str] = {}
    seen: Counter = Counter()
    for row in sorted(by_row):
        if row == 0:
            continue
        base, kind = (text_of(by_row[row].get(column, "")).strip() if column is not None else "" for column in (id_col, type_col))
        base = base or f"row{row}"
        if kind:
            base += "/" + kind
        seen[base] += 1
        keys[row] = base if seen[base] == 1 else f"{base}~{seen[base]}"
    return header, keys


def _csv_quote(value: str, was_quoted: bool) -> str:
    if was_quoted or any(c in value for c in ',"\r\n') or value != value.strip() or value.startswith("#"):
        return '"' + value.replace('"', '""') + '"'
    return value


def _csv_shape(text: str, name: str = "") -> tuple[list[str], list[list[tuple[str, bool]]], bool]:
    """What a translation must not change in the table the game builds: its columns, its rows with their filled cells, an open quote."""
    table = loader_table(text, rules=_is_rules(name))
    return table.columns, [[(column, bool(value)) for column, value in row.cells.items()] for row in table.rows], table.open_quote is not None


# ---- JSON-like -----------------------------------------------------------------------------------

_JSONLIKE_TOKEN = re.compile(
    r"""(?P<ws>\s+)
      |(?P<comment>\#[^\n]*|//[^\n]*)
      |(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
      |(?P<punct>[{}\[\]:,])
      |(?P<word>[^\s{}\[\]:,"'\#](?:(?:(?!//)[^{}\[\]:,"'\#\r\n\t])*(?!//)[^\s{}\[\]:,"'\#])?)""",
    re.X,
)


def _decode_jsonlike_string(token: str) -> str:
    if token.startswith("'"):
        inner = token[1:-1].replace("\\'", "'").replace('"', '\\"')
        token = f'"{inner}"'
    try:
        return json.loads(token, strict=False)  # a raw tab is no reason to keep the escapes beside it as text (106.3)
    except json.JSONDecodeError:
        return token[1:-1]


def _jsonlike_strings(text: str):
    """Yield (start, end, value, path, is_key) for every string literal, and every Chinese text without quotes, tracking its JSON path.
    The game takes `name:红色舰队` as it takes the quoted one (org.json reads such a text up to the next `,` or `}`, blanks included)."""
    stack: list[dict] = []  # {"kind": "obj"/"arr", "key": str|None, "index": int, "expect_key": bool}
    path: list = []
    for m in _JSONLIKE_TOKEN.finditer(text):
        kind = m.lastgroup
        tok = m.group(0)
        if kind in ("ws", "comment"):
            continue
        frame = stack[-1] if stack else None
        if kind == "punct":
            if tok in "{[":
                if frame is not None:
                    path.append(frame["key"] if frame["kind"] == "obj" else frame["index"])
                stack.append({"kind": "obj" if tok == "{" else "arr", "key": None, "index": 0, "expect_key": tok == "{"})
            elif tok in "}]":
                if stack:
                    stack.pop()
                if stack and path:
                    path.pop()
            elif tok == ":" and frame is not None:
                frame["expect_key"] = False
            elif tok == "," and frame is not None:
                if frame["kind"] == "obj":
                    frame["expect_key"] = True
                else:
                    frame["index"] += 1
            continue
        value = _decode_jsonlike_string(tok) if kind == "string" else tok
        if frame is not None and frame["kind"] == "obj" and frame["expect_key"]:
            frame["key"] = value
            if kind == "string" or _has_cjk(value):
                yield m.start(), m.end(), value, tuple(path) + (value,), True
            continue
        if kind == "string" or _has_cjk(value):
            here = tuple(path) + ((frame["key"] if frame["kind"] == "obj" else frame["index"]),) if frame else ()
            yield m.start(), m.end(), value, here, False


def _lookup_path(data: object, path: tuple) -> object:
    for part in path:
        if isinstance(data, dict) and isinstance(part, str) and part in data:
            data = data[part]
        elif isinstance(data, list) and isinstance(part, int) and 0 <= part < len(data):
            data = data[part]
        else:
            return None
    return data


# ---- loose Java ----------------------------------------------------------------------------------

_JAVA_LITERAL = re.compile(r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])+'""")


def _java_strings(text: str) -> Iterator[re.Match[str]]:
    """The string literals of comment-free Java text. The character `'"'` opens none: it hid the string after it (106.3)."""
    return (match for match in _JAVA_LITERAL.finditer(text) if match.group().startswith('"'))


def _decode_java_string(token: str) -> str:
    inner = token[1:-1]
    text = re.sub(r"\\u([0-9a-fA-F]{4})|\\(.)", lambda m: chr(int(m.group(1), 16)) if m.group(1) else {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "0": "\0"}.get(m.group(2), m.group(2)), inner)
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "surrogatepass")  # two halves of one character are one


def _encode_java_string(value: str) -> str:
    out = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    return '"' + "".join(c if ord(c) < 0x7F and (ord(c) >= 0x20 or c in "\n\t\r") else _java_escape(c) for c in out) + '"'


def _java_escape(character: str) -> str:
    """One `\\uXXXX` for each half: Java reads four digits, so `\\u1f600` was another character and a 0."""
    units = character.encode("utf-16-be", "surrogatepass")
    return "".join(f"\\u{units[at]:02x}{units[at + 1]:02x}" for at in range(0, len(units), 2))


# ---- class files ---------------------------------------------------------------------------------

_CP_SIZES ={3: 5, 4: 5, 5: 9, 6: 9, 7: 3, 8: 3, 9: 5, 10: 5, 11: 5, 12: 5, 15: 4, 16: 3, 17: 5, 18: 5, 19: 3, 20: 3}


def _mutf8_decode(raw: bytes, lone: str = "strict") -> str:
    """`lone`: what half of a surrogate pair does, as a regular expression over them holds: an error, or ("replace") U+FFFD."""
    text = raw.replace(b"\xc0\x80", b"\x00").decode("utf-8", "surrogatepass")
    return text.encode("utf-16", "surrogatepass").decode("utf-16", lone)


def _mutf8_encode(value: str) -> bytes:
    out = bytearray()
    for unit in value.encode("utf-16-be", "surrogatepass").decode("utf-16-be", "surrogatepass"):
        cp = ord(unit)
        if cp == 0:
            out += b"\xc0\x80"
        elif cp < 0x80:
            out.append(cp)
        elif cp < 0x800:
            out += bytes([0xC0 | cp >> 6, 0x80 | cp & 0x3F])
        elif cp < 0x10000:
            out += bytes([0xE0 | cp >> 12, 0x80 | cp >> 6 & 0x3F, 0x80 | cp & 0x3F])
        else:
            cp -= 0x10000
            for sur in (0xD800 | cp >> 10, 0xDC00 | cp & 0x3FF):
                out += bytes([0xE0 | sur >> 12, 0x80 | sur >> 6 & 0x3F, 0x80 | sur & 0x3F])
    return bytes(out)


def _class_string_constants(data: bytes, lone: str = "strict") -> dict[int, str]:
    """Utf8 entries referenced by CONSTANT_String (i.e. string literals), by constant-pool index."""
    count = int.from_bytes(data[8:10], "big")
    i, idx = 10, 1
    utf8: dict[int, str] = {}
    string_refs: set[int] = set()
    while idx < count:
        tag = data[i]
        if tag == 1:
            ln = int.from_bytes(data[i + 1:i + 3], "big")
            utf8[idx] = _mutf8_decode(data[i + 3:i + 3 + ln], lone)
            i += 3 + ln
        else:
            if tag == 8:
                string_refs.add(int.from_bytes(data[i + 1:i + 3], "big"))
            i += _CP_SIZES[tag]
            if tag in (5, 6):
                idx += 1
        idx += 1
    return {k: utf8[k] for k in sorted(string_refs) if k in utf8}


def _class_utf8_table(data: bytes) -> tuple[int, dict[int, str]]:
    """(constant_pool_count, every Utf8 entry by index)."""
    count = int.from_bytes(data[8:10], "big")
    i, idx = 10, 1
    table: dict[int, str] = {}
    while idx < count:
        tag = data[i]
        if tag == 1:
            ln = int.from_bytes(data[i + 1:i + 3], "big")
            table[idx] = _mutf8_decode(data[i + 3:i + 3 + ln])
            i += 3 + ln
        else:
            i += _CP_SIZES[tag]
            if tag in (5, 6):
                idx += 1
        idx += 1
    return count, table


def _aligned_reference_constants(own_jar: Path, ref_jar: Path, class_name: str, threshold: float = 0.9) -> dict[int, str] | None:
    """The reference class's Utf8 table, if its constant-pool layout matches ours.

    A translator who swapped constants in place (no recompile) keeps every index. Accept the
    reference only when the pool sizes are equal and >= threshold of our non-CJK Utf8 entries sit
    at the same index with the same text; otherwise the builds differ and positions mean nothing. A jar or class that is damaged
    raises; one without the class gives None.
    """
    member = class_name + ".class"
    with zipfile.ZipFile(own_jar) as own, zipfile.ZipFile(ref_jar) as ref:
        if member not in own.NameToInfo or member not in ref.NameToInfo:
            return None
        own_count, own_table = _class_utf8_table(read_limited(own, member, MAX_CLASS_BYTES))
        ref_count, ref_table = _class_utf8_table(read_limited(ref, member, MAX_CLASS_BYTES))
    if own_count != ref_count:
        return None
    anchors = [index for index, text in own_table.items() if not _has_cjk(text)]
    if not anchors or sum(ref_table.get(index) == own_table[index] for index in anchors) / len(anchors) < threshold:
        return None
    return ref_table


def _name_constants(data: bytes) -> set[int]:
    """The Utf8 entries that name something: a class, a member, a descriptor. A string literal of the same text shares its
    entry, so rewriting it in place renames the member too. (Debug tables and annotations may use an entry as well; nothing links
    by those.)"""
    read = _constant_pool(data)
    if read is None:
        raise ValueError("the class file's constant pool cannot be read")
    pool, i = read
    names: set[int] = set()
    for entry in pool.values():
        if entry[0] in (7, 12, 16, 19, 20):  # Class, NameAndType, MethodType, Module, Package
            names.update(entry[1:])

    def u2(at: int) -> int:
        return int.from_bytes(data[at:at + 2], "big")

    i += 6  # access flags, this class, super class
    i += 2 + 2 * u2(i)
    for _table in ("fields", "methods"):
        members, i = u2(i), i + 2
        for _member in range(members):
            names |= {u2(i + 2), u2(i + 4)}
            attributes, i = u2(i + 6), i + 8
            for _attribute in range(attributes):
                i += 6 + int.from_bytes(data[i + 2:i + 6], "big")
    return names


def _translate_class_strings(data: bytes, replacements: dict[int, str]) -> bytes:
    """`_rewrite_class_strings` for string literals only: a literal sharing its entry with a name gets an entry of its own, so
    the field, method or class keeps its name (106.3 A5: other classes then failed with NoSuchFieldError)."""
    return _rewrite_class_strings(data, replacements, frozenset(_name_constants(data) & replacements.keys()))


def _enum_constant_names(data: bytes) -> list[tuple[str, str]]:
    """(constant name, enum class) when this class is an enum: its names are what `valueOf` and `name()` go by."""
    info = _parse_class_file(data)
    if info is None or info.super_class != "java/lang/Enum":
        return []
    return [(name, info.this_class) for name, descriptor, *_flags in info.fields or [] if descriptor == f"L{info.this_class};"]


def _rewrite_class_strings(data: bytes, replacements: dict[int, str], apart: frozenset[int] = frozenset()) -> bytes:
    """The class with those Utf8 entries replaced. An entry in `apart` keeps its text: its string literals are pointed at a new
    entry at the end of the pool, where no other index moves."""
    count = int.from_bytes(data[8:10], "big")
    moved = {index: count + offset for offset, index in enumerate(sorted(apart))}
    if count + len(moved) > 0xFFFF:
        raise TranslationError("the class has no room for more constants")
    out = bytearray(data[:8] + (count + len(moved)).to_bytes(2, "big"))
    i, idx = 10, 1
    while idx < count:
        tag = data[i]
        if tag == 1:
            ln = int.from_bytes(data[i + 1:i + 3], "big")
            if idx in replacements and idx not in moved:
                out += _utf8_entry(idx, replacements[idx])
            else:
                out += data[i:i + 3 + ln]
            i += 3 + ln
        else:
            size = _CP_SIZES[tag]
            target = int.from_bytes(data[i + 1:i + 3], "big") if tag == 8 else 0
            out += b"\x08" + moved[target].to_bytes(2, "big") if target in moved else data[i:i + size]
            i += size
            if tag in (5, 6):
                idx += 1
        idx += 1
    for index in sorted(moved):
        out += _utf8_entry(index, replacements[index])
    out += data[i:]
    return bytes(out)


def _utf8_entry(index: int, value: str) -> bytes:
    encoded = _mutf8_encode(value)
    if len(encoded) > 0xFFFF:
        raise TranslationError(f"constant #{index} is too long after translation")
    return b"\x01" + len(encoded).to_bytes(2, "big") + encoded


def _units(rel: str, path: Path, unread: list[str]) -> Iterator[dict]:
    """The file's units with Chinese text. What could not be read is named in `unread`: a file that is not valid UTF-8 gave no unit
    and no word, and `translate-check` then called the mod done (106.3 A2)."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        yield from _csv_units(rel, path, unread)
    elif suffix in JSONLIKE_SUFFIXES or rel == "mod_info.json":
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig", errors="replace")  # the bytes that are not UTF-8 come out as U+FFFD, as the game reads them
        if _comments_keep(raw, java=False) is None:
            unread.append(f"{rel}: {NOT_UTF8}")
        ordinal = 0
        for _start, _end, value, jpath, is_key in _jsonlike_strings(text):
            if _has_cjk(value):
                yield {"id": f"json:{rel}@{ordinal}", "file": rel, "kind": "json-key" if is_key else "json", "context": {"path": list(jpath)}, "source": value}
                ordinal += 1
    elif suffix == ".java":
        raw = path.read_bytes()
        text = _blank_java_comments(raw.decode("utf-8-sig", errors="replace"))
        if _comments_keep(raw, java=True) is None:
            unread.append(f"{rel}: {NOT_UTF8}")
        ordinal = 0
        for m in _java_strings(text):
            value = _decode_java_string(m.group(0))
            if _has_cjk(value):
                yield {"id": f"java:{rel}@{ordinal}", "file": rel, "kind": "java", "context": {"line": text.count("\n", 0, m.start()) + 1}, "source": value}
                ordinal += 1
    elif suffix == ".txt" and _is_text_line_file(rel):
        if path.stat().st_size > MAX_TRANSLATION_BYTES:
            raise OSError("Text exceeds size limit")
        raw = path.read_bytes()
        text, _, _ = _translation_text(raw, path)
        for line, _start, _end, value in _text_line_units(rel, text):
            if _has_cjk(value):
                yield {"id": f"text:{rel}@{line}", "file": rel, "kind": "text-line", "context": {"line": line}, "source": value}


NOT_UTF8 = "it is not valid UTF-8, so text in it may be missing here; `fix --finding data-file-not-utf8` can convert a data file"


_BAD_BYTE = re.compile("[\udc80-\udcff]")


def _comments_keep(raw: bytes, java: bool) -> str | None:
    """The text, or None when a byte outside its comments is not UTF-8. A bad byte in a comment is kept as it is: encode the text
    with `surrogateescape` too. Such a file was exported without a word and refused at apply."""
    text = raw.decode("utf-8-sig", errors="surrogateescape")
    if not _BAD_BYTE.search(text):
        return text
    if java:
        return None if _BAD_BYTE.search(_blank_java_comments(text)) else text
    return None if any(m.lastgroup != "comment" and _BAD_BYTE.search(m.group()) for m in _JSONLIKE_TOKEN.finditer(text)) else text


def _csv_units(rel: str, path: Path, unread: list[str]) -> Iterator[dict]:
    text, _, _ = _translation_csv_text(path.read_bytes())
    if rel.lower().startswith("data/") and "\n" not in text and "\r" in text.strip():
        unread.append(f"{rel}: its lines end in a carriage return alone, so the game reads no row of it; save it with normal line ends")
    open_quote = loader_table(text, rules=_is_rules(rel)).open_quote if rel.lower().startswith("data/") else None
    if open_quote is not None:
        unread.append(f"{rel}: a quote is still open at the end (the last one is on line {open_quote}), so the game cannot read this table; "
                      "close it, then export again")
    if not _has_cjk(text):
        return
    cells = list(_csv_cells(text, rel))
    header, keys = _csv_row_keys(cells)
    commented = _csv_commented(text, cells, header)
    for row, col, _start, _end, value, _quoted in cells:
        if row and row not in commented and _has_cjk(value):
            column = header[col] if col < len(header) else f"#{col}"
            yield {"id": f"csv:{rel}#{keys.get(row, row)}:{column}", "file": rel, "kind": "csv", "context": {"row": keys.get(row), "column": column}, "source": value}


def _is_text_line_file(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    if not parts or parts[-1].rsplit(".", 1)[-1].lower() != "txt":
        return False
    lower = [part.lower() for part in parts]
    for index in range(len(lower) - 1):
        if lower[index:index + 2] == ["data", "strings"] and index + 2 < len(parts):
            return True
        if lower[index:index + 2] == ["data", "missions"] and index + 4 == len(parts):
            return True
    return False


def _translation_text(raw: bytes, path: Path) -> tuple[str, str, bool]:
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        return raw.decode("utf-8-sig"), "utf-8", bom
    except UnicodeDecodeError:
        if path.suffix.lower() != ".txt" or bom or not _is_chinese_gb18030(raw):
            raise
        return raw.decode("gb18030"), "gb18030", False


def _java_whitespace(ch: str) -> bool:
    code = ord(ch)
    return ch in "\t\n\v\f\r\x1c\x1d\x1e\x1f" or (
        unicodedata.category(ch) in {"Zs", "Zl", "Zp"} and code not in (0x00A0, 0x2007, 0x202F)
    )


def _text_line_units(rel: str, text: str):
    line_start = 0
    line = 1
    while line_start <= len(text):
        newline = text.find("\n", line_start)
        line_end = len(text) if newline < 0 else newline
        start, end = line_start, line_end
        while start < end and _java_whitespace(text[start]):
            start += 1
        while end > start and _java_whitespace(text[end - 1]):
            end -= 1
        yield line, start, end, text[start:end]
        if newline < 0:
            break
        line_start = newline + 1
        line += 1
