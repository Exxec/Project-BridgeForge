"""Do two class files hold the same code? One comparison for every tool that takes a source for what a jar was built from
(ROADMAP-3 106.3 G1, 2026-12-29).

`relink`, `port-interfaces`, `patch-jar-sources` and `jar-packets` compared member names and counted method calls, so a mod
that ships an older source got its old texts and formulas back, called RELINKED. `src-to-jar` compared the whole of
`javap -c`, which does not print what a lambda, a method reference or a Java 9+ string concatenation holds: `"old " + x` and
`"new " + x` read the same. `differences` compares the class's flags, superclass and interfaces, and every member's flags,
constant and instructions, with those filled in.

Taken as equal, because javac versions differ there for one and the same source and `--release`:
- the constant pool's layout (`layout_free_javap`) and the names and order of lambda bodies, which are compared in place;
- `x.getClass()` and `Objects.requireNonNull(x)` as a bare null check, and either one on `this`, which is never null;
- the class an Object method is called through (`CampaignFleetAPI.equals` or `Object.equals`: the same method);
- the order in which an inner class's constructor stores what it captured;
- a value turned into text before a string concatenation or by it (javac 19+ calls `String.valueOf` first);
- texts joined one after the other (`x + "a" + "b"`), which newer javacs write as one;
- an enum's array made in `$values()` (javac 15+) or in place, and IntelliJ's `$$$reportNull$$$0` argument checks.
What a tool changes on purpose is named by its `Rewrites`, and nothing else is overlooked. Not compared: annotations, generic
signatures, `throws` clauses, line numbers and the order of members. Other honest differences (another compiler than javac, the code javac
11+ writes for try-with-resources) still read as a difference: the class then takes the bytecode route or an edit by hand.
"""
from __future__ import annotations

import re
import struct
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from typing import Any

from bridgeforge.atlas.atlas_classfile import ClassFormatError
from bridgeforge.bytecode.javap_batch import listing_segments
from bridgeforge.bytecode.obf_rewrite import _Body, _Pool


class ClassCodeError(ValueError):
    """A class that cannot be compared: unread by javap or by the class reader. Never "no difference"."""


_CP_INDEX = re.compile(r"#\d+")
_INSTRUCTION = re.compile(r"^\s*(\d+): ([a-z][a-z0-9_]*)(.*)$")
_SWITCH_CASE = re.compile(r"^\s*(-?\d+|default): (\d+)$")
_HANDLER_ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+)$")
_BRANCH_OPS = frozenset({"ifeq", "ifne", "iflt", "ifge", "ifgt", "ifle", "if_icmpeq", "if_icmpne", "if_icmplt", "if_icmpge",
                         "if_icmpgt", "if_icmple", "if_acmpeq", "if_acmpne", "ifnull", "ifnonnull", "goto", "goto_w", "jsr",
                         "jsr_w"})
# Same instruction, wider operand: which one javac picks depends only on where the constant or target landed.
_WIDE_FORMS = {"ldc_w": "ldc", "goto_w": "goto", "jsr_w": "jsr"}


# Not splitlines(): a string may hold U+2028, and what followed it was not compared. On Windows javap ends the lines of a switch with
# "\r\r\n", and a case label with a "\r" left kept its raw offset (three of 34 refused sources of real mods, 2026-12-29).
_LINE_END = re.compile(r"\r*\n")
_INDY_INDEX = re.compile(r"^(InvokeDynamic )#\d+:")


def _squeeze(code: str) -> str:
    """An instruction without its pool layout. Before the first `//` (the operand): `#N` indexes dropped, whitespace
    collapsed. The `//` comment is the constant or member itself and stays verbatim, `#` included (`"#123456"`, a colour,
    is data); only an `InvokeDynamic #N:` bootstrap index, a table position, is dropped (review of 100.24, 2026-12-19)."""
    head, sep, comment = code.partition("//")
    head = " ".join(_CP_INDEX.sub("", head).split())
    return head + (" // " + _INDY_INDEX.sub(r"\1", comment.removeprefix(" ")) if sep else "")


def _label(offsets: dict[int, int], offset: str, end: int) -> str:
    """An offset as its instruction's ordinal. The code's end offset (an exception range's exclusive end) is `Lend`; an
    offset that starts no instruction stays raw (`?N`), so it can never match a real target."""
    value = int(offset)
    if value in offsets:
        return f"L{offsets[value]}"
    return "Lend" if value > end else f"?{value}"


def _layout_free_method(lines: list[str], dropped: frozenset[int] = frozenset()) -> list[str]:
    """`dropped`: offsets of instructions left out; a branch to one goes to the next that stays."""
    offsets: dict[int, int] = {}
    kept = 0
    for number in (int(m.group(1)) for m in map(_INSTRUCTION.match, lines) if m):
        offsets[number] = kept
        kept += number not in dropped
    end = next(reversed(offsets), -1)  # the last instruction's
    out, in_handlers = [], False
    for line in lines:
        instruction = _INSTRUCTION.match(line)
        case = _SWITCH_CASE.match(line)
        handler = _HANDLER_ROW.match(line) if in_handlers else None
        if instruction and int(instruction.group(1)) in dropped:
            continue
        if instruction:
            op = _WIDE_FORMS.get(instruction.group(2), instruction.group(2))
            rest = instruction.group(3)
            if op in _BRANCH_OPS:
                rest = _label(offsets, rest.strip(), end)
            out.append(_squeeze(f"{offsets[int(instruction.group(1))]}: {op} {rest}"))
        elif case:
            out.append(f"{case.group(1)}: {_label(offsets, case.group(2), end)}")
        elif handler:
            start, stop, target, kind = handler.groups()
            out.append(" ".join([_label(offsets, start, end), _label(offsets, stop, end), _label(offsets, target, end),
                                 " ".join(kind.split())]))
        else:
            in_handlers = in_handlers or line.strip() == "Exception table:"
            out.append(line.strip())  # a declaration may hold a `-constants` string: inner spaces are data
    return out


def layout_free_javap(text: str) -> str:
    """`javap -c -p` text with the constant-pool layout taken out, so two compilers' output of the same source compares
    equal (ROADMAP-3 item 100.24, 2026-12-19). Removed: `#N` pool indexes, byte offsets (each becomes its instruction's
    ordinal in the method, and every branch, switch and exception-table target the ordinal it lands on), `ldc_w`/`goto_w`
    /`jsr_w` versus their short forms, javap's column padding before an instruction's `//` and the `Compiled from` line.
    Kept: every opcode, operand, constant (verbatim, `#` and inner spaces included), member reference, declaration and the
    control flow between instructions. Not seen by javap -c at all: a lambda's or method reference's target (BootstrapMethods),
    annotations and generic signatures.

    Why: a Java 7 javac and JDK 25's javac (release 8) number the pool differently; constants past index 255 then load with
    `ldc_w`, every later offset moves and javap's padding changes. The RC10 queue revive's proofs refused four mods whose
    16 classes were otherwise identical."""
    methods: list[list[str]] = [[]]
    for line in _LINE_END.split(text):
        if line.startswith("Compiled from"):
            continue
        if line.strip() == "Code:":
            methods.append([])
        methods[-1].append(line)
    head, *bodies = methods
    return "\n".join([*(line.strip() for line in head), *(x for body in bodies for x in _layout_free_method(body))])


@dataclass(frozen=True)
class Rewrites:
    """What the caller's tool changes on purpose. A call is named `owner.name` with the owner's internal name."""
    relinked: bool = False  # a call outside the class's nest may return another type (the value is then dropped, or no longer is)
    overloads: frozenset[str] = frozenset()  # `owner.name:descriptor` of calls that may take other parameter types
    renamed: Mapping[str, str] = field(default_factory=dict)  # old call -> new call
    ported: frozenset[str] = frozenset()  # methods of the class that gain one parameter; the body stays
    added: frozenset[str] = frozenset()  # methods the class may gain
    superclass: Mapping[str, str] = field(default_factory=dict)  # new superclass -> old one, for the header and the constructor's super call
    inherited: frozenset[str] = frozenset()  # interfaces such a new superclass implements, so that the class need not name them


EXACT = Rewrites()
_MODIFIERS = frozenset({"public", "protected", "private", "static", "final", "abstract", "synchronized", "native", "transient", "volatile", "strictfp"})
_CALL = re.compile(r'^(?:Interface)?Method (?:(\S+)\.)?("<init>"|[^\s.:]+):(\(\S*\))(\S+)$')
_PARAMETER = re.compile(r"\[*(?:L[^;]+;|[ZBCSIJFD])")
_LOCAL = re.compile(r"^([ailfd](?:load|store)|ret|iinc)(?:_w)?(?:_(\d))?$")
_OBJECT_METHODS = frozenset({"equals:(Ljava/lang/Object;)Z", "hashCode:()I", "toString:()Ljava/lang/String;", "getClass:()Ljava/lang/Class;"})
_NULL_CHECKS = ("Method java/util/Objects.requireNonNull:(Ljava/lang/Object;)Ljava/lang/Object;", ".getClass:()Ljava/lang/Class;")
_APPEND_TEXT = "Method java/lang/StringBuilder.append:(Ljava/lang/String;)Ljava/lang/StringBuilder;"
_TARGET = re.compile(r"^\s*(?:\d+: (?:if|goto|jsr)\w*\s+|(?:-?\d+|default): )(\d+)\s*$")
_KEEPS_TEXT = re.compile(r"invoke|astore|aastore|put(?:field|static)|areturn")  # the author's own valueOf: javac's is followed by the concatenation or its next value
_TO_TEXT = "Method java/lang/String.valueOf:(Ljava/lang/Object;)Ljava/lang/String;"
_CONCAT = "java/lang/invoke/StringConcatFactory.makeConcat"
_REPORT_NULL = "$$$reportNull$$$"
_HALF_PAIR = re.compile("[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]")
_CLASS_FLAGS = ((0x0001, "public"), (0x0010, "final"), (0x0400, "abstract"), (0x0200, "interface"), (0x2000, "annotation"), (0x4000, "enum"))
_OVERLOAD = re.compile("\x01([^\x02]*)\x02")
_NUMBERS = {3: ("int", ">i"), 4: ("float", ">f"), 5: ("long", ">q"), 6: ("double", ">d")}
_FILES_PER_JAVAP = 500


class _Dynamics:
    """The BootstrapMethods table: what each `InvokeDynamic #N` of javap's listing stands for."""

    def __init__(self, data: bytes) -> None:
        self.pool = _Pool(data)
        self.entries: list[Any] = self.pool.entries
        self.body = _Body(data, self.pool.end, self.pool)
        self.body.walk()

    def handle(self, index: int) -> tuple[str, str, str, str]:
        """(kind, owner, name, descriptor) of a method handle."""
        kind, ref = struct.unpack(">BH", self.entries[index][1])
        _tag, owner, nat = self.entries[ref]
        _tag, name, descriptor = self.entries[nat]
        return str(kind), self.pool.text(self.entries[owner][1]), self.pool.text(name), self.pool.text(descriptor)

    def string(self, index: int) -> str:
        return self.pool.text(self.entries[index][1])

    def class_name(self, index: int) -> str:
        return self.pool.text(self.entries[index][1]) if index else ""

    def odd_strings(self) -> list[str]:
        """The class's texts with half a surrogate pair, which javap prints as `?` whatever they are."""
        texts = (entry[1].encode("utf-8", "surrogateescape").replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass")
                 for entry in self.entries if entry and entry[0] == 1 and "\udced" in entry[1])
        return sorted(ascii(text) for text in texts if _HALF_PAIR.search(text))

    def constant(self, index: int) -> str:
        entry = self.entries[index]
        if entry[0] in _NUMBERS:
            word, layout = _NUMBERS[entry[0]]
            return f"{word} {struct.unpack(layout, entry[1])[0]!r}"
        if entry[0] in (7, 8, 16):
            word = {7: "class", 8: "String", 16: "type"}[entry[0]]
            return f"{word} {self.pool.text(entry[1])!r}"
        return f"dynamic {entry[1:]}"


def handles(data: bytes) -> set[tuple[str, str, str]]:
    """(owner, name, descriptor) of every member the class names through a method handle: `Owner::name`, a lambda's body."""
    dynamics = _Dynamics(data)
    return {dynamics.handle(index)[1:] for index, entry in enumerate(dynamics.entries) if entry and entry[0] == 15}


class _Listing:
    """One class as javap prints it: {member name:descriptor -> (flags and constant, its lines)}, and its dynamic call sites."""

    def __init__(self, text: str, data: bytes) -> None:
        self.dynamics = _Dynamics(data)
        self.owner = self.dynamics.pool.text(self.dynamics.entries[self.dynamics.body.u2(2)][1])
        body, name = self.dynamics.body, self.dynamics.class_name
        self.flags, self.superclass = body.u2(0), name(body.u2(4))
        self.interfaces = {name(body.u2(8 + 2 * n)) for n in range(body.u2(6))}
        self.members: dict[str, tuple[str, list[str]]] = {}
        declaration, lines = "", list[str]()
        for line in _LINE_END.split(text):
            if line.startswith("  ") and line[2:3].strip() and line.strip() != "}":
                declaration = line.strip()
            elif line.startswith("    descriptor: ") and declaration:
                lines = []
                descriptor = line.removeprefix("    descriptor: ").strip()
                named, shape = self._member(declaration, descriptor)
                self.members[f"{named}:{descriptor}"] = (shape, lines)
                declaration = ""
            elif not declaration and line.startswith("    "):
                lines.append(line)
        self._inline_enum_values()

    @staticmethod
    def _member(declaration: str, descriptor: str) -> tuple[str, str]:
        head, _, constant = declaration.partition(" = ") if not descriptor.startswith("(") else (declaration.partition("(")[0], "", "")
        words = head.rstrip(";").split()
        if declaration == "static {};":
            return "<clinit>", "static"
        name = words[-1]
        if descriptor.startswith("(") and not any(word not in _MODIFIERS and not word.startswith("<") for word in words[:-1]):
            name = "<init>"  # a constructor has no return type before its name
        shape = " ".join(word for word in words[:-1] if word in _MODIFIERS)
        return name, f"{shape} = {constant.rstrip(';')}" if constant else shape

    def _inline_enum_values(self) -> None:
        made = next((key for key in self.members if key.startswith("$values:()[")), None)
        if made is None or "<clinit>:()V" not in self.members:
            return
        array = [line for line in self.members.pop(made)[1] if (m := _INSTRUCTION.match(line)) and m.group(2) != "areturn"]
        shape, lines = self.members["<clinit>:()V"]
        out: list[str] = []
        for line in lines:
            call = _INSTRUCTION.match(line)
            if call and call.group(2) == "invokestatic" and f"Method {made}" in line:
                first = int(call.group(1))
                # Offsets of their own (nothing branches into them), except the first, which is the call's.
                out += [re.sub(r"^\s*\d+:", f"{first if n == 0 else 10_000_000 + n}:", inner) for n, inner in enumerate(array)]
            else:
                out.append(line)
        self.members["<clinit>:()V"] = (shape, out)


@dataclass(frozen=True)
class _Row:
    line: int
    offset: int
    op: str
    comment: str


class _Code:
    """The members' code with the differences taken out that `Rewrites` names or two javac versions make."""

    def __init__(self, listing: _Listing, rewrites: Rewrites, relinked: set[str], *, new: bool, ported: dict[str, str]) -> None:
        self.listing, self.rewrites, self.relinked, self.new, self.ported = listing, rewrites, relinked, new, ported
        self.back = {new_call: old for old, new_call in rewrites.renamed.items()} if new else {}
        self.overloaded = {call.partition(":")[0] for call in rewrites.overloads}
        self.inlined: set[str] = set()
        self._done: dict[str, list[str]] = {}

    def lines(self, key: str) -> list[str]:
        if key not in self._done:
            self._done[key] = []  # a lambda that reaches itself again adds nothing
            self._done[key] = self._method(key)
        return self._done[key]

    def _call(self, owner: str | None, name: str, args: str, returned: str) -> tuple[str, bool]:
        """(the call as text, whether the value it leaves may be another one)."""
        if self.new and name == '"<init>"' and owner in self.rewrites.superclass:
            owner = self.rewrites.superclass[owner or ""]
        if f"{name}:{args}{returned}" in _OBJECT_METHODS and owner is not None:
            return f"Object.{name}", False
        full = f"{owner or self.listing.owner}.{name}"
        full = self.back.get(full, full)
        if full in self.overloaded:
            return f"{full}:\x01{full}:{args}{returned}\x02", True
        if f"{full}:{args}" in self.relinked:
            return f"{full}:{args}any", True
        return f"{full}:{args}{returned}", False

    def _handle(self, index: int) -> str:
        kind, owner, name, descriptor = self.listing.dynamics.handle(index)
        key = f"{name}:{descriptor}"
        if owner == self.listing.owner and name.startswith("lambda$") and key in self.listing.members:
            self.inlined.add(key)
            return f"{self.listing.members[key][0]} {descriptor} {{{' ; '.join(self.lines(key))}}}"
        if not descriptor.startswith("("):
            return f"{kind} {owner}.{name}:{descriptor}"
        args, _, returned = descriptor.rpartition(")")
        called = '"<init>"' if name == "<init>" else name  # as javap prints it
        return f"{kind} {self._call(owner, called, args + ')', returned)[0]}"

    def _dynamic(self, comment: str) -> tuple[str, int]:
        """(the call site with what it is made from, how many of its values become text)."""
        found = re.match(r"InvokeDynamic #(\d+):([^:]+):(\S+)$", comment)
        table = self.listing.dynamics.body.bootstraps
        if found is None or int(found.group(1)) >= len(table):
            return comment, 0
        handle, arguments = table[int(found.group(1))]
        entries = self.listing.dynamics.entries
        made_by = self._handle(handle)
        texts = [self._handle(a) if entries[a][0] == 15 else self.listing.dynamics.constant(a) for a in arguments]
        descriptor, converted = found.group(3), 0
        if _CONCAT in made_by:
            given = _PARAMETER.findall(descriptor.partition(")")[0])
            converted = sum(1 for kind in given if kind[0] in "L[" and kind != "Ljava/lang/String;")
            descriptor = "".join("L" if kind[0] in "L[" else kind for kind in given)
        return f"dynamic {found.group(2)}:{descriptor} by {made_by} of {', '.join(texts)}", converted

    def _added_slot(self, key: str) -> tuple[int, int]:
        """(first local variable, how many) of the parameter this ported method gained; the later ones moved up by as many."""
        added = _added_parameter(self.ported[key], key.partition(":")[2]) if self.new else None
        if added is None:
            return 65536, 0
        width = [2 if p in "JD" else 1 for p in _PARAMETER.findall(key.partition("(")[2].partition(")")[0])]
        return (0 if "static" in self.listing.members[key][0].split() else 1) + sum(width[:added]), width[added]

    @staticmethod
    def _operand(lines: list[str], row: _Row) -> str:
        return lines[row.line].split(row.op, 1)[1].partition("//")[0].strip()

    def _texts(self, lines: list[str], rows: list[_Row]) -> set[int]:
        """Each text an instruction loads as the class holds it, for javap cuts blanks off the end of a line: `"a "` read as `"a"`. Texts joined one
        after the other by a StringBuilder become one, as newer javacs write `x + "a" + "b"`. Returns the offsets that this drops."""
        targets = {m.group(1) for line in lines if (m := _TARGET.match(line))}
        gone: set[int] = set()

        def loaded(at: int) -> str | None:
            row = rows[at] if at < len(rows) else None
            if row is None or row.op not in ("ldc", "ldc_w") or not row.comment.startswith("String"):
                return None
            return self.listing.dynamics.string(int(self._operand(lines, row).removeprefix("#")))

        at = 0
        while at < len(rows):
            first, text = rows[at], loaded(at)
            at += 1
            if text is None:
                continue
            while (at + 2 < len(rows) and rows[at].comment == rows[at + 2].comment == _APPEND_TEXT and (more := loaded(at + 1)) is not None
                   and not targets & {str(rows[n].offset) for n in (at, at + 1, at + 2)}):
                text += more
                gone |= {rows[at + 1].offset, rows[at + 2].offset}
                rows[at + 1:at + 3] = []
            lines[first.line] = f"{first.offset}: {first.op} // String {text!r}"
        return gone

    def _method(self, key: str) -> list[str]:
        lines = list(self.listing.members[key][1])
        rows = [_Row(n, int(m.group(1)), m.group(2), m.group(3).partition("//")[2].strip())
                for n, line in enumerate(lines) if (m := _INSTRUCTION.match(line))]
        added = self._added_slot(key) if key in self.ported else None
        static = "static" in self.listing.members[key][0].split()
        concatenates = any(row.op == "invokedynamic" and ":makeConcat" in row.comment for row in rows)
        dropped = self._texts(lines, rows)
        converted = 0
        for i, row in enumerate(rows):
            before, after = rows[i - 1].op if i else "", rows[i + 1].op if i + 1 < len(rows) else ""
            next_offset = str(rows[i + 1].offset) if after else ""
            text = None
            if row.op == "invokedynamic":
                text, count = self._dynamic(row.comment)
                converted += count
            elif row.op.startswith("invoke") and (call := _CALL.match(row.comment)):
                op, (text, loose) = row.op, self._call(*call.groups())
                if after == "pop" and (row.comment == _NULL_CHECKS[0] or row.comment.endswith(_NULL_CHECKS[1])):
                    if before == "aload_0" and not static:
                        dropped |= {rows[i - 1].offset, row.offset, rows[i + 1].offset}
                    op, text = "check", "not null"
                elif row.comment == _TO_TEXT and concatenates and (not _KEEPS_TEXT.match(after) or ":makeConcat" in rows[i + 1].comment):
                    dropped.add(row.offset)
                    converted += 1
                elif _REPORT_NULL in text and i >= 3 and rows[i - 2].op == "ifnonnull" and self._operand(lines, rows[i - 2]) == next_offset:
                    dropped |= {r.offset for r in rows[i - 3:i + 1]}
                elif text.startswith("Object."):
                    op = op if op == "invokespecial" else "invoke"
                if loose and after in ("pop", "pop2"):
                    dropped.add(rows[i + 1].offset)
                text = f"{op} // {text}"
            elif added is not None and (local := _LOCAL.match(row.op)):
                number, comma, step = (local.group(2) or self._operand(lines, row)).partition(",")
                slot = int(number)
                text = f"{local.group(1)} {slot if slot < added[0] else 'added' if slot < sum(added) else slot - added[1]}{comma}{step}"
            if text is not None:
                lines[row.line] = f"{row.offset}: {text if row.op != 'invokedynamic' else 'invokedynamic // ' + text}"
        out = _layout_free_method(lines, frozenset(dropped))
        if key.startswith("<init>:"):
            out = _captured_in_order(out)
        return [*out, f"{converted} value(s) made text"] if converted else out


_STORES_CAPTURED = re.compile(r"\d+: putfield // Field (?:val|this)\$")


def _captured_in_order(code: list[str]) -> list[str]:
    """An inner class's constructor first stores what it captured (`val$x`, `this$0`), three instructions each, in an order that javac
    changed between 17 and 25."""
    start = next((i for i, line in enumerate(code) if line == "0: aload_0"), len(code))
    end = start
    while end + 2 < len(code) and code[end].endswith(": aload_0") and _STORES_CAPTURED.match(code[end + 2]):
        end += 3
    bare = [line.partition(": ")[2] for line in code[start:end]]
    stores = sorted(bare[i:i + 3] for i in range(0, len(bare), 3))
    return [*code[:start], *(f"{n}: {line}" for n, line in enumerate(line for store in stores for line in store)), *code[end:]]


def _added_parameter(old: str, new: str) -> int | None:
    """Where the new descriptor has one parameter the old one lacks, everything else being equal."""
    before, after = (_PARAMETER.findall(d.partition(")")[0]) for d in (old, new))
    if len(after) != len(before) + 1 or old.partition(")")[2] != new.partition(")")[2]:
        return None
    return next((i for i in range(len(after)) if after[:i] + after[i + 1:] == before), None)


def _ported_pairs(old: _Listing, new: _Listing, names: frozenset[str]) -> dict[str, str]:
    """{new member: old member} and back, for each ported method that gained exactly one parameter."""
    pairs: dict[str, str] = {}
    for gone in [key for key in old.members if key not in new.members and key.partition(":")[0] in names]:
        for came in [key for key in new.members if key not in old.members and key.partition(":")[0] == gone.partition(":")[0]]:
            if _added_parameter(gone.partition(":")[2], came.partition(":")[2]) is not None:
                pairs |= {came: gone, gone: came}
    return pairs


def _relinked_calls(old: _Listing, new: _Listing) -> set[str]:
    """`owner.name:(parameters)` of each call outside the class's nest that returns one type in the old class and another in the new."""
    nest = old.owner.partition("$")[0]
    found: list[dict[str, set[str]]] = [{}, {}]
    for returns, listing in zip(found, (old, new)):
        for _shape, lines in listing.members.values():
            for line in lines:
                call = _CALL.match(line.partition("//")[2].strip())
                if call and call.group(1) and call.group(1).partition("$")[0] != nest:
                    returns.setdefault(f"{call.group(1)}.{call.group(2)}:{call.group(3)}", set()).add(call.group(4))
    return {site for site, returned in found[0].items() if site in found[1] and found[1][site] != returned}


def _shown(text: str, other: str) -> str:
    """The part of a line that differs, short enough for a message."""
    text, other = (re.sub(r"^\d+: ", "", value) for value in (text, other))
    at = next((i for i, (a, b) in enumerate(zip(text, other)) if a != b), min(len(text), len(other)))
    start = max(0, at - 60) if len(text) > 160 else 0
    cut = ("..." if start else "") + text[start:start + 160] + ("..." if start + 160 < len(text) else "")
    return cut.encode("utf-8", "replace").decode("utf-8")


def _headers(old: _Listing, new: _Listing, rewrites: Rewrites) -> tuple[str, str]:
    """Both classes' `public final class extends X implements Y`. An edit that only added `implements Runnable` was recorded as built
    into a jar whose class has no such interface (106.3, second review). Left out: `ACC_SUPER`, and `final` on an anonymous or
    local class, which javac 9 no longer writes; the flags of the InnerClasses table are not read at all."""
    swapped = rewrites.superclass.get(new.superclass) == old.superclass
    shown = []
    for side in (old, new):
        words = [word for bit, word in _CLASS_FLAGS if side.flags & bit and not (word == "final" and re.search(r"\$\d", side.owner))]
        faces = side.interfaces - rewrites.inherited if swapped else side.interfaces
        shown.append(" ".join([*words, "class extends", old.superclass if swapped else side.superclass, "implements", ", ".join(sorted(faces)) or "nothing"]))
    return shown[0], shown[1]


def _same(old: str, new: str, overloads: frozenset[str]) -> bool:
    """One instruction of each. A call may take another overload only where the jar's own is one of `overloads`, those the core no longer has."""
    if old == new:
        return True
    return _OVERLOAD.sub("", old) == _OVERLOAD.sub("", new) and all(
        was == now or was in overloads for was, now in zip(_OVERLOAD.findall(old), _OVERLOAD.findall(new)))


def _member_differences(old: _Listing, new: _Listing, rewrites: Rewrites) -> dict[str, str]:
    """{member: its first difference}, in the order of the jar's class."""
    relinked = _relinked_calls(old, new) if rewrites.relinked else set()
    ported = _ported_pairs(old, new, rewrites.ported)
    before, after = (_Code(side, rewrites, relinked, new=is_new, ported=ported) for side, is_new in ((old, False), (new, True)))
    for code in (before, after):
        for key in code.listing.members:
            code.lines(key)
    found: dict[str, str] = {}
    for key, was, now in (("class", *_headers(old, new, rewrites)), ("text", *map(str, (old.dynamics.odd_strings(), new.dynamics.odd_strings())))):
        if was != now:
            found[key] = f"the jar has `{_shown(was, now)}`, the source makes `{_shown(now, was)}`"
    left = {key for key in new.members if key not in after.inlined and not key.startswith(_REPORT_NULL)}
    for key, (shape, _lines) in old.members.items():
        if key in before.inlined or key.startswith(_REPORT_NULL):
            continue
        twin = ported.get(key, key)
        if twin not in left:
            found[key] = "is in the jar's class only"
            continue
        left.discard(twin)
        if new.members[twin][0] != shape:
            found[key] = f"the jar has `{shape}`, the source makes `{new.members[twin][0]}`"
            continue
        unlike = next(((a, b) for a, b in zip_longest(before.lines(key), after.lines(twin), fillvalue="nothing more") if not _same(a, b, rewrites.overloads)), None)
        if unlike:
            unlike = _OVERLOAD.sub(r"\1", unlike[0]), _OVERLOAD.sub(r"\1", unlike[1])
            found[key] = f"the jar has `{_shown(*unlike)}`, the source makes `{_shown(*unlike[::-1])}`"
    return found | {key: "is made by the source only" for key in sorted(left) if key.partition(":")[0] not in rewrites.added}


def _listings(javap: Path, classes: list[bytes]) -> list[_Listing]:
    """Each class as javap lists it, with descriptors. javap prints in UTF-8 (`stdout.encoding`; JDK 17's knows only
    `file.encoding`): in the platform encoding (cp1252 on Windows) CJK turned into `?` and 'é'/'ê' into one replacement
    character, so two different strings compared equal. `-constants` prints `static final` values. A class javap does not
    print raises: two empty listings would compare equal and pass any proof."""
    out: list[_Listing] = []
    with tempfile.TemporaryDirectory(prefix="bf-class-code-") as directory:
        for start in range(0, len(classes), _FILES_PER_JAVAP):
            chunk = classes[start:start + _FILES_PER_JAVAP]
            names = [f"{n}.class" for n in range(len(chunk))]
            for name, data in zip(names, chunk):
                (Path(directory) / name).write_bytes(data)
            run = subprocess.run([str(javap), "-J-Dstdout.encoding=UTF-8", "-J-Dfile.encoding=UTF-8", "-s", "-c", "-p", "-constants", *names],
                                 capture_output=True, check=False, cwd=directory)
            listed = listing_segments(run.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n"))
            if run.returncode != 0 or len(listed) != len(chunk):
                detail = run.stderr.decode("utf-8", errors="replace").strip()[-300:]
                raise ClassCodeError(f"javap read {len(listed)} of {len(chunk)} class(es) (exit {run.returncode}): {detail}")
            try:
                out += [_Listing(text, data) for (_name, text), data in zip(listed, chunk)]
            except (ClassFormatError, struct.error, IndexError, KeyError, TypeError) as exc:
                raise ClassCodeError(f"a class cannot be read: {exc}") from exc
    return out


def member_differences(javap: Path, pairs: Mapping[str, tuple[bytes, bytes]], rewrites: Rewrites = EXACT) -> dict[str, dict[str, str]]:
    """{class entry: {member: its first difference}} for each (jar's class, source's class) that do not hold the same code."""
    todo = [name for name, (old, new) in pairs.items() if old != new]
    if not todo:
        return {}
    read = _listings(javap, [data for name in todo for data in pairs[name]])
    found = {name: _member_differences(read[2 * n], read[2 * n + 1], rewrites) for n, name in enumerate(todo)}
    return {name: members for name, members in found.items() if members}


def differences(javap: Path, pairs: Mapping[str, tuple[bytes, bytes]], rewrites: Rewrites = EXACT) -> dict[str, str]:
    """{class entry: "member: its first difference"}, for the classes that do not hold the same code."""
    return {name: ": ".join(next(iter(members.items()))) for name, members in member_differences(javap, pairs, rewrites).items()}
