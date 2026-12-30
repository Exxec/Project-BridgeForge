"""What identifies a failure on every machine, in every run and on every build of the game (ROADMAP-3 116.1; used by `failures`).

The signature is the exception and message that were reported, those of the innermost cause when they are others, and the first frames of that cause that are not a
library's. Left out is what differs although the failure is the same: where the game lies, the run's numbers, object ids, line numbers, and the names the obfuscator
gives, which are others in the next build. Kept is what tells two failures apart: names and numbers in brackets or quotes, a version, and a path from `data/`,
`graphics/`, `sounds/` or the mod's own folder on. In doubt two texts stay different: a repeat that is missed is read once more, a wrong match hides a new failure.
"""
from __future__ import annotations

import hashlib
import json
import re

FATAL_DIALOG = "Fatal dialog"
FRAMES = 4
FOLDER_WORD = "<folder>"
_NOT_THE_PLACE = ("java.", "javax.", "jdk.", "sun.", "org.json.")  # they throw for whoever called them
_FRAME = re.compile(r"^\s*at\s+(?:[\w.@-]*/)*([\w.$<>]+)\(")
_KEYWORDS = frozenset("abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new "
                      "null package private protected public return short static super switch synchronized this throw throws transient try void volatile while".split())
_ODD = "ÒÓÔÕÖòóôõö"  # the obfuscator makes names of these with o, O and 0
_OBFUSCATED = re.compile(rf"\b(?:[oO0{_ODD}]{{3,}}|[oO0]*[{_ODD}][oO0{_ODD}]*)\b")
_GAME_NAME = re.compile(r"\bcom\.fs\.starfarer(?:[.$][\w<>]+)+")
_GAME_FIELD = re.compile(r"\"this\.([\w.]+)\"")
_FIELD_WORDS = _KEYWORDS | {"Object", "String"}  # the obfuscator names fields so too
_CLASS = re.compile(r"((?:[a-z]\w*\.)+[A-Z][\w$]*(?:Exception|Error))(?:: ?|\s*$)")
_DIALOG_END, _DIALOG_CAUSE = "Check starsector.log for more info.", " Cause: "
_PATH = re.compile(r"""(?:\b[A-Za-z]:(?=[\\/])|\\\\+[^\\/\s\[\]"']+(?=\\)|\.\.(?=[\\/]))          # a drive, another computer, or up from the game's folder
                       (?:[^\r\n\[\]"'<>|*?,;]*?\.[A-Za-z]\w{0,5}(?=[\s\]"'),;:]|\.?$|\.\s)       # to a file's ending,
                       |[^\r\n\[\]"'<>|*?,;]+(?=[\]"'])                                           # or to the bracket or quote it stands in,
                       |(?:[\\/]+[^\\/\s\[\]"'<>|*?,;]+)+)[\\/]*                                  # or while no space comes
                       |(?<![\w.<~:/-])/[\w.+~-]+(?:/[\w.+~ -]*[\w.+~-])+/?""", re.VERBOSE)
_KEPT_FROM = re.compile(r"(?:^|/)(?:mods/[^/]+/(?=.)|(?=(?:data|graphics|sounds)/))")
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:[.,:]\d+)*(?=(?:ms|s|MB|KB|GB|%)?(?!\w))")
_HELD = re.compile(r"\[[^\]]*\]|\"[^\"]*\"|'[^']*'")


def _path(match: re.Match) -> str:
    whole = re.sub(r"[\\/]+", "/", match[0])
    if kept := _KEPT_FROM.search(whole):
        return whole[kept.end():]
    name = whole.rstrip("/").rpartition("/")[2]
    return name if re.search(r"\w\.[A-Za-z]\w{0,5}$", name) else FOLDER_WORD


def _numbers(text: str) -> str:
    """Counts, times and positions go; a number that names something stays."""
    def loose(part: str) -> str:
        return re.sub(r"(?<!version )" + _NUMBER.pattern, "#", part)

    out, at = [], 0
    for held in _HELD.finditer(text):
        out += [loose(text[at:held.start()]), re.sub(r"\b(character|line|column) \d+", r"\1 #", held[0])]
        at = held.end()
    return "".join([*out, loose(text[at:])])


def _readable(name: str) -> str:
    """A class and method with `~` for each part only the obfuscator named."""
    name = re.sub(r"(lambda\$\w+?)\$\d+", r"\1", name)
    game = name.startswith("com.fs.starfarer.")
    parts = ["~" if part in _KEYWORDS or game and len(part) < 3 and part != "fs" or _OBFUSCATED.fullmatch(part) else part for part in re.split(r"[.$]", name)]
    return ".".join(part for part in parts if part)


def plain(text: str) -> str:
    """A message without this machine's folders and this run's numbers."""
    text = re.sub(r"not found in \[[^\]]*\]", "not found in [...]", text)  # the folders searched: one per enabled mod
    text = _PATH.sub(_path, text)
    text = _GAME_NAME.sub(lambda match: _readable(match[0]), text)
    text = _GAME_FIELD.sub(lambda match: '"this.' + ".".join("~" if part in _FIELD_WORDS or len(part) < 2 else part for part in match[1].split(".")) + '"', text)
    text = _OBFUSCATED.sub("~", text)
    text = re.sub(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b|@[0-9a-f]{4,16}\b|\b0x[0-9a-fA-F]+\b|\b(?=[a-f]*\d)[0-9a-f]{12,64}\b", "#", text)
    return " ".join(_numbers(text).split())


def _frame(line: str) -> str | None:
    """Class and method, or None for a library that throws for its caller."""
    match = _FRAME.match(line)
    return None if match is None or match[1].startswith(_NOT_THE_PLACE) else _readable(match[1])


def unwrapped(exception: str, message: str) -> tuple[str, str]:
    """An exception that only passes another one on says that one's name and message as its own."""
    while match := _CLASS.match(message):
        exception, message = match[1], message[match.end():]
    return exception, message.strip()


def _named(exception: str, message: str) -> dict:
    exception, message = unwrapped(exception, message)
    return {"exception": exception.rpartition(".")[2], "message": plain(message)}


def signature_of(exception: str, message: str, frames: list[str]) -> dict:
    said, cause = _named(exception, message), None
    parts: list[list[str]] = [[]]
    for line in frames:
        if line.lstrip().startswith("Caused by:"):
            parts.append([])
            kind, _, text = line.partition("Caused by:")[2].strip().partition(":")
            cause = _named(kind, text.strip())
        elif place := _frame(line):
            parts[-1].append(place)
    began = next((part for part in reversed(parts) if part), [])  # the innermost cause that has a place at all
    return {**said, "cause": cause if cause != said else None, "frames": began[:FRAMES]}


def place_of(signature: dict) -> str | None:
    """The first frame whose class and method both have a readable name."""
    return next((frame for frame in signature["frames"] if "~" not in frame.split(".")[-2:]), None)


def says_too_little(signature: dict) -> bool:
    """Two different failures could look like this one: it has no words and no place."""
    words = signature["message"] + " " + ((signature["cause"] or {}).get("message") or "")
    return place_of(signature) is None and not re.search(r"\w", words.replace("null", "").replace(FOLDER_WORD, ""))


def id_of(signature: dict) -> str:
    cause = signature["cause"] or {}
    told = [signature["exception"], signature["message"], cause.get("exception"), cause.get("message"), place_of(signature)]
    return "F-" + hashlib.sha256(json.dumps(told, ensure_ascii=False).encode("utf-8")).hexdigest()[:10]


def of_dialog(text: str) -> tuple[str, str]:
    """(exception, message) of a Fatal dialog, which wraps the exception in others, says its message twice and ends with the same sentence."""
    said = text.strip().removeprefix("Fatal:").strip().removesuffix(_DIALOG_END).strip()
    said = said.partition(_DIALOG_CAUSE)[0] if _DIALOG_CAUSE in said else said
    return unwrapped(FATAL_DIALOG, said)


def problem_with(signature: object) -> str | None:
    """Why this is no signature a record may hold."""
    if not isinstance(signature, dict) or not all(isinstance(signature.get(key), str) for key in ("exception", "message")) or "cause" not in signature:
        return "has no whole signature"
    cause, frames = signature["cause"], signature.get("frames")
    if cause is not None and (not isinstance(cause, dict) or not all(isinstance(cause.get(key), str) for key in ("exception", "message"))):
        return "has no whole cause in its signature"
    if not isinstance(frames, list) or not all(isinstance(frame, str) for frame in frames):
        return "has no list of frames"
    return "says too little to know the failure by: no message and no readable place" if says_too_little(signature) else None
