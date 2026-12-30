from __future__ import annotations
import codecs
import json
import re
import threading
from pathlib import Path
from .common import FileChange, FixerError
from bridgeforge.zipsafe import read_limited


_REFERENCE_SUFFIXES = {".json", ".csv", ".java", ".kt", ".faction", ".ship", ".skin", ".variant", ".wpn", ".proj",
                       ".system", ".wing", ".ini", ".txt", ".xml", ".properties"}


def _referencing_bytes(root: Path, skip: set[str]) -> bytes:
    """Lower-cased text of every file that could name another file at runtime, jar members included."""
    import zipfile

    parts = []
    from ..copy_drift import _is_excluded

    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        # IDE/VCS folders (.idea, .git, src*...) never ship and the game never reads them; a mention there
        # is not a runtime reference (Jackundor's .idea/libraries/data.xml named its backup zips, 2026-09-27).
        if not path.is_file() or relative in skip or _is_excluded(relative):
            continue
        suffix = path.suffix.lower()
        # A root readme or changelog is for people, never read by the game (Hiver Swarm's README named its
        # "Replacement Ships.rar", which kept the archive shipping; ROADMAP 34.18, 2026-10-04).
        if "/" not in relative and suffix in {".txt", ".md"}:
            continue
        try:
            if suffix in _REFERENCE_SUFFIXES and path.stat().st_size <= 8 * 1024 * 1024:
                parts.append(path.read_bytes().lower())
            elif suffix == ".jar":
                with zipfile.ZipFile(path) as jar:
                    parts.extend(read_limited(jar, info, 8 * 1024 * 1024).lower() for info in jar.infolist() if not info.is_dir() and info.file_size <= 8 * 1024 * 1024)
        except (OSError, zipfile.BadZipFile):
            continue
    return b"\n".join(parts)


# CP-1252's typographic bytes: curly quotes, en/em dash, ellipsis, no-break space. Mac Roman reads the
# same bytes as accented letters (0x92 = í, 0x93 = ì) and Shift-JIS/GBK need two high bytes, so an
# isolated one of these between ASCII bytes has one plausible reading. Surveyed 2026-09-27 over the
# queue's 44 non-UTF-8 data files: 30 meet this; the rest carry Mac Roman (DME's 0xD5 for ’), Shift-JIS
# (Stinger-Shipyards' 0x81 0x66) or accented letters, whose encoding a person must name.
_CP1252_TYPOGRAPHY = frozenset({0x85, 0x91, 0x92, 0x93, 0x94, 0x96, 0x97, 0xA0})


# One decode with an error handler that records each undecodable byte and resumes one byte past it. That is where the old
# loop resumed, so the offsets are the same. The old loop re-decoded the rest of the file after every bad byte: quadratic, and
# a large CP-1252 rules.csv took 24-38 s (ROADMAP-3 96.5 P6). The list is thread-local, because the handler is global.
_OFFSET_HANDLER = "bridgeforge-invalid-utf8-offsets"
_collected = threading.local()


def _record_invalid_byte(exc: UnicodeError) -> tuple[str, int]:
    if not isinstance(exc, UnicodeDecodeError):  # an encoding error has no byte to skip
        raise exc
    _collected.offsets.append(exc.start)
    return "", exc.start + 1


codecs.register_error(_OFFSET_HANDLER, _record_invalid_byte)


def _invalid_utf8_offsets(raw: bytes) -> list[int]:
    """Offsets of the bytes UTF-8 cannot decode, each found where decoding resumes one byte past the previous one."""
    _collected.offsets = []
    raw.decode("utf-8", _OFFSET_HANDLER)
    offsets, _collected.offsets = _collected.offsets, []
    return offsets


def _fix_data_file_not_utf8(root: Path, options: dict) -> list[FileChange]:
    """Re-encode data files whose only non-UTF-8 bytes are isolated CP-1252 punctuation (P15 item 15).

    Valid UTF-8 already in the file is kept byte for byte; each invalid byte becomes its CP-1252
    character in UTF-8. A file with any other invalid byte is refused with the bytes it holds, because
    its real encoding (Mac Roman, Shift-JIS, GBK, CP-1252 letters) cannot be told from the bytes alone.
    """
    from bridgeforge.scan.scan_text import mission_briefings
    from bridgeforge.scan.scanner import _PLAYER_TEXT_SUFFIXES

    data = root / "data"
    paths = [root / "mod_info.json"] + ([p for p in sorted(data.rglob("*")) if p.suffix.lower() in _PLAYER_TEXT_SUFFIXES] if data.is_dir() else [])
    paths += mission_briefings(root)
    changes, refused = [], []
    named_encodings = dict(options.get("encodings") or {})
    for relative, encoding in named_encodings.items():
        if encoding not in _NAMEABLE_ENCODINGS:
            raise FixerError(f"{relative}: encoding {encoding!r} is not one of {', '.join(sorted(_NAMEABLE_ENCODINGS))}.")
    for path in sorted(p for p in paths if p.is_file()):
        raw = path.read_bytes()
        offsets = _invalid_utf8_offsets(raw)
        if not offsets:
            continue
        invalid = set(offsets)

        def plain(index: int) -> bool:
            return index < 0 or index >= len(raw) or raw[index] < 0x80 or index in invalid

        relative = path.relative_to(root).as_posix()
        named = named_encodings.pop(relative, None)
        if named is not None:
            reencode = _reencode_chinese(raw, named, relative, options) if named in _CHINESE_ENCODINGS else _reencode_invalid(raw, offsets, named, relative)
            changes.append(FileChange(path=path, before=raw, after=reencode))
            continue
        # « » (0xAB/0xBB) count as typography only in matched pairs: as quotes they open and close, while the same bytes are
        # unrelated letters elsewhere (Shift-JIS half-width katakana, Mac Roman). Musashi Manufactorum's descriptions.csv held
        # only NBSP and three «...» pairs, and was refused (ROADMAP-3 item 92.19, 2026-11-16).
        allowed = set(_CP1252_TYPOGRAPHY)
        if sum(raw[i] == 0xAB for i in offsets) == sum(raw[i] == 0xBB for i in offsets):
            allowed |= {0xAB, 0xBB}
        if not all(raw[i] in allowed and plain(i - 1) and plain(i + 1) for i in offsets):
            odd = sorted({f"0x{raw[i]:02x}" for i in offsets if raw[i] not in allowed})
            refused.append(f"{path.relative_to(root).as_posix()} ({', '.join(odd) or 'adjacent high bytes'})")
            continue
        out, last = bytearray(), 0
        for i in offsets:
            out += raw[last:i] + bytes([raw[i]]).decode("cp1252").encode("utf-8")
            last = i + 1
        out += raw[last:]
        changes.append(FileChange(path=path, before=raw, after=bytes(out)))
    if named_encodings:
        raise FixerError(f"No invalid UTF-8 to re-encode in: {', '.join(sorted(named_encodings))}.")
    if not changes and refused:
        raise FixerError("No file has only CP-1252 punctuation outside UTF-8; name the real encoding by hand for: " + "; ".join(refused)
                         + " (fix --encoding FILE=ENCODING)")
    if refused:
        # Some files converted, others not: the caller (revive) reports these as still pending (ROADMAP P15 20.5).
        options.setdefault("partial_refusals", []).append("Not converted; name the real encoding by hand for: " + "; ".join(refused)
                                                          + " (fix --encoding FILE=ENCODING)")
    return changes


NAMED_ENCODINGS_FILE = "NAMED_ENCODINGS.json"


def _named_encodings_path(mod_dir: Path) -> Path | None:
    """<workspace>/NAMED_ENCODINGS.json when mod_dir is a workspace's working/ (ROADMAP P15 item 20.4)."""
    mod_dir = Path(mod_dir).resolve()
    return mod_dir.parent / NAMED_ENCODINGS_FILE if mod_dir.name == "working" else None


def record_named_encodings(mod_dir: Path, encodings: dict[str, str]) -> Path | None:
    """Keep a person's `fix --encoding FILE=ENC` decisions in the workspace, so a fresh copy from original/ (and revive) can reapply them."""
    path = _named_encodings_path(mod_dir)
    if path is None or not encodings:
        return None
    known = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    known.update({name.replace("\\", "/"): encoding for name, encoding in encodings.items()})
    path.write_text(json.dumps(dict(sorted(known.items())), indent=2) + "\n", encoding="utf-8")
    return path


def pending_named_encodings(mod_dir: Path) -> dict[str, str]:
    """Recorded encodings whose file is still not valid UTF-8 (already converted files are left out)."""
    path = _named_encodings_path(mod_dir)
    if path is None or not path.is_file():
        return {}
    pending = {}
    for name, encoding in json.loads(path.read_text(encoding="utf-8")).items():
        target = Path(mod_dir) / name
        try:
            target.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            pending[name] = encoding
        except OSError:
            continue
    return pending


# Encodings a person may name for data-file-not-utf8 (`fix --encoding FILE=ENC`), each seen in the queue
# 2026-09-27: CP-1252 letters (Thule-Legacy, Epta-Consortium), Mac Roman (DME), Shift-JIS (Stinger-Shipyards).
_NAMEABLE_ENCODINGS = frozenset({"cp1252", "mac_roman", "shift_jis", "gbk", "gb18030", "latin-1"})


def _reencode_invalid(raw: bytes, offsets: list[int], encoding: str, relative: str) -> bytes:
    """Decode only the invalid bytes (a lead byte takes its trail byte with it in Shift-JIS)
    with the encoding a person named; bytes that are already valid UTF-8 stay as they are. GBK is read by `_reencode_chinese`."""
    out, last = bytearray(), 0
    for i in offsets:
        if i < last:
            continue  # consumed as a trail byte
        for width in (1, 2):
            try:
                text = raw[i:i + width].decode(encoding)
            except UnicodeDecodeError:
                continue
            if len(text) == 1:
                break
        else:
            raise FixerError(f"{relative}: byte 0x{raw[i]:02x} at offset {i} does not decode as {encoding}.")
        out += raw[last:i] + text.encode("utf-8")
        last = i + width
    return bytes(out + raw[last:])


_CHINESE_ENCODINGS = frozenset({"gbk", "gb18030"})
_BOM = b"\xef\xbb\xbf"


def _embedded_utf8(line: bytes, encoding: str) -> str | None:
    """A UTF-8 character of three bytes or more (`’`, a Chinese character) standing inside a line of `encoding`, if there is one.
    Valid UTF-8 bytes alone prove nothing, two ordinary GBK characters make them by accident. Counted is one that starts where a
    character of the line starts, is a common character itself, and is no plain GB2312 text when read in `encoding`: `’` would
    become `鈥` (106.3 A6). Measured on 414 simplified Chinese lines of Git for Windows as GBK: no false alarm, where valid bytes alone gave 86."""
    at = 0
    while at < len(line):
        if line[at] < 0x80:
            at += 1
            continue
        size = 4 if line[at] >= 0xF0 else 3
        text = _utf8_or_none(line[at:at + size]) if line[at] >= 0xE0 else None
        if text is not None and any(_encodes(text, common) for common in ("gb2312", "cp1252")) and not _encodes(line[at:at + 4].decode(encoding, errors="ignore"), "gb2312"):
            return text
        at += 4 if line[at + 1:at + 2].isdigit() else 2  # a digit second makes GB18030's four-byte form
    return None


def _encodes(text: str, encoding: str) -> bool:
    try:
        text.encode(encoding)
    except UnicodeEncodeError:  # the answer, not a failure
        return False
    return True


def _reencode_chinese(raw: bytes, encoding: str, relative: str, options: dict) -> bytes:
    """The file read whole in the Chinese encoding a person named. A character of it can also be valid UTF-8 (the GBK bytes
    of the character 模 are UTF-8's `ģ`), so keeping valid UTF-8 byte for byte left wrong characters that nothing reported again (106.3 A6).

    A line that is valid UTF-8 throughout and holds a character of three bytes or more is taken as real UTF-8 (such a line
    in the named encoding is all but impossible): a mixed file, whose other lines are converted one by one. Refused: bytes that
    do not decode, in a mixed file a line that both encodings can read, and a line of both. A line both can read in a file with no
    sure UTF-8 line is converted, and named in the plan's notes."""
    bom, body = (_BOM, raw[len(_BOM):]) if raw.startswith(_BOM) else (b"", raw)
    lines = body.split(b"\n")  # 0x0A is never the second byte of a character in these encodings
    utf8 = [_utf8_or_none(line) for line in lines]
    mixed = any(text is not None and any(ord(char) > 0x7FF for char in text) for text in utf8)
    out, either = [], []
    for number, (line, text) in enumerate(zip(lines, utf8, strict=True), 1):
        if text is not None and (text.isascii() or any(ord(char) > 0x7FF for char in text)):
            out.append(line)
            continue
        if text is not None and mixed:
            raise FixerError(f"{relative}: line {number} can be read as UTF-8 and as {encoding}, and the file holds both; convert it by hand.")
        embedded = _embedded_utf8(line, encoding) if text is None else None
        if embedded is not None:
            raise FixerError(f"{relative}: line {number} seems to hold text in {encoding} and the UTF-8 character {embedded!r}; convert it by hand.")
        if text is not None:
            either.append(f"line {number} ({text.strip()[:40]!r})")
        try:
            out.append(line.decode(encoding).encode("utf-8"))
        except UnicodeDecodeError as exc:
            raise FixerError(f"{relative}: line {number}, byte 0x{line[exc.start]:02x} does not decode as {encoding}.") from exc
    if either:
        options.setdefault("partial_refusals", []).append(f"{relative}: read as {encoding}, but also valid as UTF-8; check: {', '.join(either)}")
    return bom + b"\n".join(out)


def _utf8_or_none(line: bytes) -> str | None:
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:  # not UTF-8: the caller reads the line in the named encoding
        return None


def _fix_fullwidth_punctuation(root: Path, options: dict) -> list[FileChange]:
    """fullwidth-punctuation-in-text: full-width punctuation in English player text made ASCII, on the lines the check flags
    (`scan_text.fullwidth_punctuation_fixed`); lines still holding other CJK are left to translation. Line endings and a BOM
    are kept (ROADMAP-3 item 92.32). A CSV is read as records (104.8) and JSON as strings and values (104.10); a file that
    cannot be converted without changing how the game reads it is left alone and named in the plan's notes."""
    from bridgeforge.scan.scan_text import fullwidth_punctuation_files

    changes, refused = [], []
    for path in fullwidth_punctuation_files(root):
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            continue  # data-file-not-utf8 first
        # Every other suffix the check reads (`_PLAYER_TEXT_SUFFIXES`, mod_info.json) is the game's loose JSON (104.10).
        convert = _csv_fullwidth_fixed if path.suffix.lower() == ".csv" else _json_fullwidth_fixed
        try:
            fixed = convert(text)
        except _TextRefusal as refusal:
            refused.append(f"{path.relative_to(root).as_posix()}:{refusal}")
            continue
        if fixed != text:
            bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
            changes.append(FileChange(path=path, before=raw, after=bom + fixed.encode("utf-8")))
    if not changes:
        reason = f" Left for review: {'; '.join(refused)}." if refused else ""
        raise FixerError("No English player text with full-width punctuation fixed." + reason)
    if refused:  # converted some files, not these: reported beside the changes (FixPlan.notes; 104.10)
        options.setdefault("partial_refusals", []).append("; ".join(refused) + " (left for review)")
    return changes


class _TextRefusal(ValueError):
    """A CSV record or JSON line the fixer cannot convert without changing how the game reads it."""


# RC10 starsector-core/json.jar, org.json.JSONTokener (javap 2026-12-19): nextValue opens a string on `"` or `'` only as a
# value's first character (in `don't` the `'` is text); nextString ends it on that same quote and throws "Unterminated
# string" at `\n`, `\r` or NUL, accepting the escapes `\"`, `\'`, `\/`, `\\`, b, t, n, f, r, u ("Illegal escape." otherwise);
# an unquoted value runs, spaces included (trimmed after), until a control character or any of `,:]}/\"[{;=#` (its
# terminator string), and `(` opens an array as `[` does. nextClean skips only whitespace: org.json skips no comment.
# The game's own pass runs first (RC10 starfarer_obf.jar com.fs.starfarer.loading.LoadingUtils, the (String, String) method
# that builds the JSONObject; javap -c 2026-12-21): per character, `"` flips an in-string flag (no escapes, `'` not
# tracked), `\n`/`\r` clear both flags, `#` with the flag off drops the rest of the line. So `#` is the only comment, a
# `//` or `/*` is never stripped (outside a string `/` is a terminator: the file does not load), and a `"` written into a
# line moves where the game cuts every later `#` on it (`scan_json_load.game_comment_start`).
_JSON_SYNTAX = frozenset(",:]}/\\\"'[{;=#()")
_JSON_VALUE_START = frozenset("{[,:;=(")  # after one of these (or at a line start) the next non-space character opens a value
_JSON_LINES = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)?")  # org.json's line breaks only; str.splitlines also splits at U+2028


def _json_fullwidth_fixed(text: str) -> str:
    """JSON text with full-width punctuation made ASCII on the lines the check flags, every string and value kept.

    The line rule made `＂` a bare `"`, which ends a JSON string early (104.10). Inside a string a mark that becomes its
    quote or `\\` is escaped; after a `#` outside a string (a comment) marks convert as written. Refused (raises
    `_TextRefusal`): a mark outside a string that becomes syntax (`，` -> `,` splits a bareword value), a line with `//`
    outside a string (no comment for RC10), and a converted line on which the game's `#` pass would cut somewhere other
    than at its comment (see `_JSON_SYNTAX`). Strings end at a line break, so each line is read alone."""
    from bridgeforge.scan.scan_text import fullwidth_punctuation_fixed

    out = []
    for number, line in enumerate((line for line in _JSON_LINES.findall(text) if line), 1):
        body = line.rstrip("\r\n")
        out.append(line if fullwidth_punctuation_fixed(body) is None else _json_line_fixed(body, number) + line[len(body):])
    return "".join(out)


def _json_line_fixed(body: str, number: int) -> str:
    from bridgeforge.scan.scan_json_load import game_comment_start

    fixed, comment_at, original_comment_at = _json_line_converted(body, number)
    # Both lines: the converted one must be cut where org.json puts its comment, and so must the author's (else the file did
    # not load as written, and a conversion that made it load would change how the game reads it; 104.10 review).
    if game_comment_start(fixed) != comment_at or game_comment_start(body) != original_comment_at:
        raise _TextRefusal(f"line {number}: the game's '#' pass (it counts every '\"', escaped or in a '-quoted string) would "
                           "cut the converted line somewhere other than at its comment")
    return fixed


def _json_line_converted(body: str, number: int) -> tuple[str, int | None, int | None]:
    """The converted line, and where org.json's view puts a `#` comment in it and in `body` (None without one)."""
    from bridgeforge.scan.scan_text import fullwidth_ascii, is_fullwidth_punctuation

    pieces: list[str] = []
    quote: str | None = None
    escaped = False
    value_start = True  # a `"` or `'` here opens a string; inside an unquoted value it is text (`don't`)
    for index, char in enumerate(body):
        following = body[index + 1:index + 2]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            elif is_fullwidth_punctuation(char):
                char = _json_string_mark(fullwidth_ascii(char, following), quote)
        elif char in "\"'" and value_start:
            quote, value_start = char, False
        elif char == "#":
            rest, kept = body[index:], "".join(pieces)
            return kept + "".join(fullwidth_ascii(c, rest[i + 1:i + 2]) if is_fullwidth_punctuation(c) else c
                                  for i, c in enumerate(rest)), len(kept), index
        elif body.startswith("//", index):
            raise _TextRefusal(f"line {number}: '//' outside a string is no comment for RC10 (only '#' is stripped)")
        elif is_fullwidth_punctuation(char):
            new = fullwidth_ascii(char, following)
            if _JSON_SYNTAX & set(new):
                raise _TextRefusal(f"line {number}: {char} outside a string would become JSON syntax {new.strip()!r}")
            char, value_start = new, False
        elif not char.isspace():
            value_start = char in _JSON_VALUE_START
        pieces.append(char)
    return "".join(pieces), None, None


def _json_string_mark(new: str, quote: str) -> str:
    """The ASCII form of one mark inside a `quote`-quoted JSON string, escaped where org.json would read it as syntax.

    A `#` is text to nextString; whether the game's `#` pass cuts the line is `_json_line_fixed`'s check. A `//` is text to
    both (RC8-74)."""
    return new.replace("\\", "\\\\").replace(quote, "\\" + quote)


def _csv_fullwidth_fixed(text: str) -> str:
    """The CSV text with full-width punctuation made ASCII on the lines the check flags, keeping every record's fields.

    The line-by-line rule turned `，` in an unquoted field into a field separator: Omega-Trauma descriptions.csv row
    KRM_planet2_description went from 7 cells to 14 (RC10 sweep 2026-12-19; ROADMAP-3 item 104.8). Fields are read as
    the game reads them (RC8-39: an unpaired `"` toggles quoting, `""` inside quotes is one quote; quote state carries
    over line breaks), so a quoted field that runs over several lines is still known to be quoted on its later lines.
    A mark converted inside quotes stays there (`＂` becomes `""`). An unquoted field that gains a `,` or `"` is quoted,
    RFC 4180 style, with the rest of its bytes unchanged. Refused (raises `_TextRefusal`): such a field that already holds a
    `"` (RC8-39 drops that quote today; quoting the field would show it), a `＃` at the start of a line, and the first field
    of a `#` row (RC8-47: a row whose first raw character is `#` does not exist for the game; quoting it would make one)."""
    from bridgeforge.scan.scan_text import fullwidth_ascii, fullwidth_punctuation_fixed, is_fullwidth_punctuation

    bounds, end = [], 0
    for line in text.splitlines(keepends=True):
        end += len(line)
        bounds.append((end, fullwidth_punctuation_fixed(line.rstrip("\r\n")) is not None))
    out: list[str] = []
    field: list[str] = []
    quoted = has_quote = needs_quotes = False
    line_start = True  # the current field is the first of a physical line
    row = index = 0
    while index < len(text):
        while index >= bounds[row][0]:
            row += 1
        char = text[index]
        if char == '"':
            has_quote = True
            if quoted and text[index + 1:index + 2] == '"':
                field.append('""')
                index += 2
                continue
            quoted = not quoted
            field.append(char)
        elif char in ",\r\n" and not quoted:
            out.append(_finished_csv_field(field, has_quote, needs_quotes, line_start, row))
            out.append(char)
            field, has_quote, needs_quotes, line_start = [], False, False, char != ","
        elif bounds[row][1] and is_fullwidth_punctuation(char):
            if char == "＃" and (index == 0 or text[index - 1] in "\r\n"):
                raise _TextRefusal(f"line {row + 1} would start with '#' (RC8-47 drops such a row)")
            new = fullwidth_ascii(char, text[index + 1:index + 2])
            if quoted:
                field.append(new.replace('"', '""'))
            else:
                needs_quotes = needs_quotes or "," in new or '"' in new
                field.append(new)
        else:
            field.append(char)
        index += 1
    out.append(_finished_csv_field(field, has_quote, needs_quotes, line_start, row))
    return "".join(out)


def _finished_csv_field(pieces: list[str], has_quote: bool, needs_quotes: bool, line_start: bool, row: int) -> str:
    value = "".join(pieces)
    if not needs_quotes:
        return value
    if line_start and value.startswith("#"):
        raise _TextRefusal(f"line {row + 1} is a '#' row; quoting its first field would make the game read it (RC8-47)")
    if has_quote:
        raise _TextRefusal(f"line {row + 1} has a field with a bare quote that would need quoting")
    return '"' + value.replace('"', '""') + '"'
