"""mod_info.json's `version`, in both forms the game reads, for bump-version, retarget and revise (ROADMAP-3 item 100.6).

A mod's version is a string (`"version": "2.1.1"`) or an object (`"version": {"major": 2, "minor": "1", "patch": 1}`).
Evidence (javap on 0.98.5a-RC10's starfarer_obf.jar, 2026-12-17): `com.fs.starfarer.launcher.ModManager$VersionInfo(
JSONObject, String)` reads the object with `getString("major")`, `optString("minor", "")` and `optString("patch", "")`, so all
three are text, and its `getString()` joins them as `major.minor.patch`. A string patch `"1+bf.1"` therefore reads and shows as
`2.1.1+bf.1`, the same as a plain `"version": "2.1.1+bf.1"`. The `+bf.N` suffix of an object version goes into `patch`.

- `version_of(info)`: the version as the game shows it (the object joined), or VersionFormError when it is neither form.
- `with_version(raw, new)`: mod_info.json's bytes with only the version value (string form) or the patch value (object form)
  replaced, everything else byte-identical (whitespace, key order, comments, BOM, line endings).
- `stored_version(value)`: a version a run or acceptance record stored, in the joined form. Records written before 100.6 hold
  an object version as its Python repr (`"{'major': '2', 'minor': '1', 'patch': '1'}"`, Exotica's live_accepted.jsonl);
  compare stored versions only through this, so those records still match the same version.
"""
from __future__ import annotations

import ast
import json
import re

from bridgeforge.build_tag import _STRING_LITERAL, _VERSION_PATTERN, _find_top_level_key, _structural_depths, _text_to_string_literal
from bridgeforge.corpus.corpus_releases import version_text
from bridgeforge.scan.scanner import _parse_json

_BOM = b"\xef\xbb\xbf"
_PARTS = frozenset(("major", "minor", "patch"))
_PATCH = re.compile(rf'(?P<key>[\'"]patch[\'"])\s*:\s*(?P<value>{_STRING_LITERAL}|[^\s,{{}}#/]+)')


class VersionFormError(ValueError):
    """mod_info's version is in no form this module can set: not a string, or an object without a patch."""


def version_of(info: dict) -> str:
    """The version as the game shows it: the string, or the object's `major.minor.patch`."""
    version = info.get("version")
    if isinstance(version, dict):
        patch = version.get("patch")
        if patch is None or str(patch).strip() == "":  # `"patch": null` too: it would join as "None"
            raise VersionFormError(f"version object has no patch ({version!r}); adding one changes the version's shape, so set it by hand")
        return version_text(version)
    if isinstance(version, str) and version:
        return version
    raise VersionFormError(f"version is neither a string nor a major/minor/patch object ({version!r}); set it by hand")


def stored_version(value: object) -> str:
    """`value` as a record stored it, with an object version (or its Python repr, parsed only by ast.literal_eval) joined."""
    if isinstance(value, dict):
        return version_text(value)
    text = str(value)
    if not (text.startswith("{") and text.endswith("}")):
        return text
    try:
        parsed = ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return text
    if (isinstance(parsed, dict) and "major" in parsed and set(parsed) <= _PARTS
            and all(isinstance(part, (str, int)) and not isinstance(part, bool) for part in parsed.values())):
        return version_text(parsed)
    return text


def with_version(raw: bytes, new: str) -> bytes:
    """`raw` (a mod_info.json) with its version set to `new`. For an object, `new` must keep the joined major.minor."""
    bom = _BOM if raw.startswith(_BOM) else b""
    text = raw[len(bom):].decode("utf-8")
    match = _find_top_level_key(text, _VERSION_PATTERN, _structural_depths(text))
    if match is None:
        raise VersionFormError("mod_info.json has no top-level version to set; set it by hand")
    value = match.group("value")
    if value.startswith("{"):
        start, end, literal = _patch_edit(value, new)
        start, end = match.start("value") + start, match.start("value") + end
    else:
        start, end, literal = match.start("value"), match.end("value"), _text_to_string_literal(new, value[0])
    edited = text[:start] + literal + text[end:]
    _check(edited, new)
    return bom + edited.encode("utf-8")


def _patch_edit(obj_text: str, new: str) -> tuple[int, int, str]:
    """(start, end, literal) in the object's text that sets its patch so the object joins to `new`."""
    found = list(_PATCH.finditer(obj_text))
    if len(found) != 1:
        raise VersionFormError(f"the version object names patch {len(found)} times; set it by hand")
    parsed, _ = _parse_json(obj_text)
    prefix = version_text({key: parsed.get(key, "") for key in ("major", "minor")})
    prefix = prefix + "." if prefix else ""
    if not new.startswith(prefix) or len(new) == len(prefix):
        raise VersionFormError(f"{new} does not keep the version object's major.minor {prefix.rstrip('.')!r}; set it by hand")
    old = found[0].group("value")
    quote = old[0] if old[0] in "\"'" else '"'  # a number or bare word patch becomes a string: the game reads it as text anyway
    return found[0].start("value"), found[0].end("value"), _text_to_string_literal(new[len(prefix):], quote)


def _check(edited: str, new: str) -> None:
    try:
        parsed, _ = _parse_json(edited)
    except json.JSONDecodeError as exc:
        raise VersionFormError(f"the edited mod_info.json does not parse: {exc}") from exc
    if not isinstance(parsed, dict) or version_of(parsed) != new:
        raise VersionFormError(f"the edited mod_info.json does not read back as version {new}; set it by hand")
