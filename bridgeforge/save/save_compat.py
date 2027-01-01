from __future__ import annotations

import re
from pathlib import Path

from bridgeforge.scan.scanner import _load_lenient_json_file

from ..build_tag import BuildTagError, _find_mod_info
from .save_aliases import CLASS_ATTRIBUTES
from .save_class_index import (  # noqa: F401  # re-exported: Salvor and the other save modules take them from here
    HELD, MISSING, OPEN, UNSURE, ClassProviders, ModClassIndex, SaveCompatError, _entry_names, _package_of,
)
from .save_reader import _decode_element_name

"""Save/build class-reference compatibility check (roadmap P3b-B).

## How Starsector's saves (XStream campaign.xml) name mod classes

`campaign.xml` is an XStream-serialized object graph. A class shows up in one
of two places, and in more than one *form* depending on whether the mod (or
vanilla) registered a short XStream alias for it:

1. **Element tag names.** A field's *declared* runtime value is written as an
   element whose tag is the class's name. Observed real forms (Exigency,
   `Legacy of Arkgneisis` classes, vanilla `WormholeManager`):
   - Simple class name, when the mod registered an alias equal to its own
     simple name (very common; e.g. `<ExipiratedAvestaMovement z="889">` for
     `data.scripts.world.exipirated.ExipiratedAvestaMovement`).
   - **Outer+inner concatenation with no separator**, when the mod aliased an
     inner class that way (e.g. `<ExipiratedAvestaMovementWaypoint>` for the
     inner class `ExipiratedAvestaMovement$Waypoint`).
   - The **dotted fully-qualified name**, with `$` escaped as `_-` (because
     `$` is not a valid XML NCName tag character to XStream's tag encoder,
     but `.` and `-` are), when nothing is aliased. Confirmed on a real save:
     vanilla's own `com.fs.starfarer.api.impl.campaign.shared.WormholeManager$WormholeData`
     appears as the tag
     `<com.fs.starfarer.api.impl.campaign.shared.WormholeManager_-WormholeData>`.

2. **`cl="..."` attributes** (and `defined-in`, `enum-type`, `resolves-to`:
   `save_aliases.CLASS_ATTRIBUTES`). When a field's *actual* runtime type differs
   from its *declared* type (the common XStream "resolve polymorphism"
   case — e.g. a `List` field holding a `Market` instance, or an interface
   field holding a specific plugin implementation), XStream instead keeps the
   declared-type element tag and adds a `cl="..."` attribute naming the real
   class. Confirmed real forms:
   - A short vanilla alias for vanilla types the game itself aliased
     (`cl="Sstm"`, `cl="Plnt"`, `cl="CCEnt"`, `cl="COrbt"`, ...). They are
     listed in `save_aliases.GAME_ALIASES` and are never a mod's class.
   - The mod's own simple name, when aliased that way
     (`cl="ExipiratedAvestaSubmarketPlugin"`).
   - The dotted FQN **with a literal `$`** (attribute values are ordinary
     XML character data, so `$` needs no escaping there, unlike in a tag
     name) for anything unaliased — confirmed on real vanilla and LunaLib
     classes: `cl="com.fs.starfarer.api.impl.campaign.missions.hub.BaseHubMission$Abandon"`,
     `cl="com.fs.starfarer.campaign.util.CollectionView$1"` (an anonymous
     class), `cl="lunalib.backend.scripts.LunaCampaignRendererEntity"`.

So a mod class's possible save aliases are, precisely:
  - the dotted FQN with `$` literal (`pkg.Outer$Inner`) — matches a `cl=`
    attribute value or (after `_-` substitution) a tag name
  - the same FQN with `$` replaced by `_-` — matches a tag name
  - the bare simple name of the outermost class — matches either form, when
    the mod aliased that way
  - the outer+inner simple-name concatenation (all `$`-separated simple
    names joined with no separator) — matches either form, when the mod
    aliased an inner class that way
Anonymous inner classes (`Outer$1`, `Outer$2`, ...) only get the two FQN
forms: a numeric "simple name" is not a legal identifier to concatenate.

## Attribution: telling "this mod's class" from vanilla noise

This module never guesses that a short name belongs to a mod. A save reference is attributed to the mod under test
only when:
  - it exactly matches one of the mod's own computed aliases (above) — this
    resolves whether the class the save needs is present in the build being
    checked, or
  - it is a dotted FQN (or its `_-`-escaped tag form) whose package prefix
    matches a package the mod's *surviving* classes still occupy — this is
    how a class the build **removed entirely** (so it has no aliases of its
    own left to match) is still caught, via its still-present siblings'
    shared package.
The second rule is a guess at the owner: `data.scripts` belongs to dozens of mods. It gives `missing` only when `mods_dir` is given and
every mod the save ever had is there (`unknown_owners` is empty); otherwise the name is a limitation, marked `package_of_this_mod`.
Anything else -- a short alias, or a dotted/simple candidate whose package
can't be tied to the mod (and, when `vanilla_core` is supplied, isn't
resolvable as vanilla either) -- is reported under `limitations`, never
silently claimed as a pass or a failure.
"""


_TAG_PATTERN = re.compile(
    r"<(/?)([A-Za-z_][\w.\-]*)((?:\s+[\w:.\-]+=\"[^\"]*\")*)\s*(/?)>"
)
_JAVA_CLASS = "java-class"  # XStream's name for an object of java.lang.Class: the element's text is the class
_CLASS_ATTR_PATTERN = re.compile(r'(?<![\w:.\-])(?:' + "|".join(CLASS_ATTRIBUTES) + r')="([^"]*)"')


def _mod_id(mod_dir: Path) -> str | None:
    try:
        mod_info_path = _find_mod_info(mod_dir)
    except BuildTagError:
        return None
    data = _load_lenient_json_file(mod_info_path)
    if isinstance(data, dict):
        value = data.get("id")
        if isinstance(value, str):
            return value
    return None


def _build_tag_display(mod_dir: Path) -> str | None:
    try:
        mod_info_path = _find_mod_info(mod_dir)
    except BuildTagError:
        return None
    data = _load_lenient_json_file(mod_info_path)
    if isinstance(data, dict):
        name = data.get("name")
        if isinstance(name, str):
            return name
    return None


def _resolve_save_path(save_path: Path) -> Path:
    save_path = Path(save_path).expanduser().resolve()
    if save_path.is_dir():
        from .save_reader import SaveReadError, campaign_xml_path

        try:
            return campaign_xml_path(save_path)
        except SaveReadError as exc:
            raise SaveCompatError(str(exc)) from exc
    if not save_path.is_file():
        raise SaveCompatError(f"{save_path} is not an existing save directory or campaign.xml file.")
    return save_path


class _StreamState:
    __slots__ = ("stack", "line_no")

    def __init__(self) -> None:
        self.stack: list[str] = []
        self.line_no = 0


def _sample_path(state: _StreamState, tag: str) -> str:
    ancestors = state.stack[-5:]
    return "/" + "/".join([*ancestors, tag])


def _scan_save_tokens(campaign_xml: Path):
    """Stream campaign.xml line-by-line, yielding (token, is_class_attr, sample_path) for each candidate: every element name, and
    the value of every attribute that names a class (CLASS_ATTRIBUTES), and the text of a `<java-class>`. An array's `-array` suffix is
    left out. A field declared as Class holds such a text too, but nothing in the save marks it.

    Never loads the whole ~10MB file into memory at once; a plain per-line
    readline() scan is enough because the game's XStream writer emits one
    tag (or one open+text+close leaf) per line.
    """
    state = _StreamState()
    from .save_reader import open_campaign_text

    with open_campaign_text(campaign_xml) as handle:
        for line in handle:
            state.line_no += 1
            for match in _TAG_PATTERN.finditer(line):
                closing, name, attrs, self_closing = match.groups()
                if closing:
                    if state.stack and state.stack[-1] == name:
                        state.stack.pop()
                    continue
                yield _element_class(_decode_element_name(name)), False, _sample_path(state, name)
                for cl_match in _CLASS_ATTR_PATTERN.finditer(attrs):
                    yield _element_class(cl_match.group(1)), True, _sample_path(state, name)
                if _JAVA_CLASS in (name, *(cl.group(1) for cl in _CLASS_ATTR_PATTERN.finditer(attrs))):
                    named = _class_of_text(line[match.end():].split("<", 1)[0])
                    if named:
                        yield named, True, _sample_path(state, name)
                if not self_closing:
                    state.stack.append(name)


def _element_class(name: str) -> str:
    """`int-array-array` -> int: XStream writes `-array` once for each dimension (javap of `ArrayMapper.serializedClass` in RC10's xstream-1.4.10.jar, 2027-01-01)."""
    while name.endswith("-array"):
        name = name.removesuffix("-array")
    return name


def _class_of_text(text: str) -> str:
    """`gone.Handler`, `[Lgone.Handler;` -> gone.Handler; empty for an array of numbers."""
    text = text.strip()
    if text.startswith("["):
        return text.lstrip("[")[1:].rstrip(";") if text.endswith(";") else ""
    return text


FIELDS_NOT_CHECKED = ("only class names are checked: a field removed or made transient can still stop the load (RC8-32), and so can a class that "
                      "only a proxy or a stored method names")


def _vanilla_lookup(vanilla_core: Path | None, notes: list[str]) -> ModClassIndex | None:
    if vanilla_core is None:
        return None
    try:
        index = ModClassIndex(vanilla_core)
    except SaveCompatError as exc:
        notes.append(f"the core could not be read, so the game's own classes were not ruled out: {exc}")
        return None
    if index.is_empty:
        notes.append(f"no class was found in the core {vanilla_core}, so the game's own classes were not ruled out")
        return None
    return index


def enabled_mod_folders(save: Path, mods_dir: Path, notes: list[str]) -> dict[str, Path]:
    """The installed folder of every mod the save has enabled, by id; of all installed mods when it has no readable mod list."""
    from .save_doctor import doubled_mods, installed_mods
    from .save_reader import SaveReadError, parse_descriptor

    installed = installed_mods(mods_dir)
    notes += [f"{mod_id} is installed more than once ({', '.join(names)}): {names[-1]} was looked at" for mod_id, names in doubled_mods(mods_dir).items()]
    try:
        wanted = [str(mod.get("id") or "") for mod in parse_descriptor(save)["enabled_mods"]]  # type: ignore[attr-defined]
    except SaveReadError:
        wanted = sorted(installed)
        notes.append("the save's mod list could not be read: every installed mod was counted")
    absent = [mod_id for mod_id in wanted if mod_id not in installed]
    if absent:
        notes.append("not in the mods folder: " + ", ".join(absent))
    return {mod_id: installed[mod_id]["folder"] for mod_id in wanted if mod_id in installed}


NO_MODS_FOLDER = "no mods folder was given (--mods), so a name nobody has can be another mod's"


def unknown_owners(save: Path, mods_dir: Path | None, own: str | None) -> list[str]:
    """Why a name mod `own` seems to own, by its prefix or package, may be another mod's; empty when every mod the save was ever
    loaded with is enabled and installed, and it is one of them."""
    from .save_doctor import installed_mods
    from .save_reader import SaveReadError, parse_descriptor

    if mods_dir is None:
        return [NO_MODS_FOLDER]
    try:
        descriptor = parse_descriptor(save)
    except SaveReadError:
        return ["the save's mod list could not be read, so a name nobody has can be another mod's"]
    ever, enabled = ({str(mod.get("id") or "") for mod in descriptor[key]} for key in ("all_mods_ever_enabled", "enabled_mods"))  # type: ignore[attr-defined]
    if descriptor["unresolved_mods"]:
        return ["the save's mod list names a mod that cannot be told, so a name nobody has can be that mod's"]
    if own not in enabled:
        return ["the save does not have this mod enabled, so a name nobody has is another mod's or a leftover"]
    absent = sorted((ever | enabled) - (enabled & {*installed_mods(mods_dir), own}))
    return [f"the save was also loaded with {', '.join(absent)}, not enabled or not installed now: a name nobody has can be theirs"] if absent else []


def class_indexes(folders: dict[str, Path], notes: list[str]) -> dict[str, ModClassIndex]:
    """The class index of each mod folder. A mod that cannot be read is named in `notes` and left out."""
    indexes: dict[str, ModClassIndex] = {}
    for mod_id, folder in folders.items():
        try:
            indexes[mod_id] = ModClassIndex(folder)
        except SaveCompatError as exc:
            notes.append(f"{mod_id}: its classes could not be read ({exc})")
    return indexes


def _count(found: dict[str, dict], key: str, times: int, sample_path: str, **more: object) -> dict:
    entry = found.setdefault(key, {"occurrences": 0, "sample_path": sample_path, **more})
    entry["occurrences"] += times
    return entry


def _tokens_with_counts(campaign_xml: Path) -> dict[str, tuple[int, str, bool]]:
    """Each class-name candidate of the save, how often it stands there, where first, and whether an attribute that names a class
    holds it (an element can be named after a field)."""
    in_attribute: set[str] = set()
    counts: dict[str, int] = {}
    where: dict[str, str] = {}
    for token, is_attr, sample_path in _scan_save_tokens(campaign_xml):
        if token not in counts:
            counts[token], where[token] = 0, sample_path
        counts[token] += 1
        if is_attr:
            in_attribute.add(token)
    return {token: (times, where[token], token in in_attribute) for token, times in counts.items()}


def _field_names(names: set[str], providers: ClassProviders) -> set[str]:
    """Those of the open names that are fields of a class of the core or a mod."""
    found: set[str] = set()
    for index in (*providers.mods.values(), *([providers.vanilla] if providers.vanilla is not None else [])):
        if names - found:
            found |= index.declared_fields(names - found)
    return found


def _status(missing: dict, referenced: dict, open_names: dict) -> str:
    """See `check_save_compat`. An UNKNOWN can have limitations: names of a package of this mod that nobody provides."""
    if missing:
        return "WILL_FAIL"
    if not referenced:
        return "UNKNOWN"
    return "LOADS_WITH_LIMITATIONS" if open_names else "LOADS"


def _rows(found: dict[str, dict], key: str) -> list[dict]:
    return [{key: token, **entry} for token, entry in sorted(found.items())]


def check_save_compat(save_path: Path, mod_dir: Path, *, vanilla_core: Path | None = None, mods_dir: Path | None = None) -> dict:
    """Check whether a save's referenced classes for `mod_dir`'s mod are present in its loaded jars.

    Returns a dict with `status`, `referenced`, `missing`, `ambiguous`, `mod_id`, `build_tag`, `limitations` and `notes`:
    - WILL_FAIL: the save names a class this mod should have and has not: one its plugin registers a name for, or, with `mods_dir`,
      one of its package;
    - LOADS: it names classes of this mod, all are there, and every other class name in it has a provider;
    - LOADS_WITH_LIMITATIONS: as LOADS, but the save also names classes nobody here provides (`limitations`): another mod's, or this
      mod's from a package the build dropped whole. `mods_dir`, the mods folder the save is loaded with, settles most of them;
    - UNKNOWN: it names no class of this mod.
    See the module docstring for how save class references are decoded and attributed.
    """
    campaign_xml = _resolve_save_path(save_path)
    mod_dir = Path(mod_dir).expanduser().resolve()
    index = ModClassIndex(mod_dir)
    notes = [FIELDS_NOT_CHECKED, *index.notes]
    mod_id = _mod_id(mod_dir)
    own = mod_id or str(mod_dir)
    folders = enabled_mod_folders(campaign_xml, mods_dir, notes) if mods_dir is not None else {}
    others = class_indexes({other: folder for other, folder in folders.items() if other != own}, notes)
    doubts = [*unknown_owners(campaign_xml, mods_dir, mod_id), *(f"{other} could not be read" for other in folders if other != own and other not in others)]
    providers = ClassProviders({own: index, **others}, _vanilla_lookup(vanilla_core, notes))

    referenced: dict[str, dict] = {}
    missing: dict[str, dict] = {}
    ambiguous: dict[str, list[str]] = {}
    limitations: dict[str, dict] = {}
    tokens = _tokens_with_counts(campaign_xml)
    for token, (times, sample_path, is_class) in tokens.items():
        judged = providers.judge(token, is_class)
        if judged.kind in (HELD, UNSURE) and own in judged.owners:
            classes = index.resolve(token.replace("_-", "$")) or {index.broken_aliases.get(token, token)}
            if len(classes) > 1:
                ambiguous[token] = sorted(classes)
            for class_name in classes:
                _count(referenced, class_name, times, sample_path, aliases=set())["aliases"].add(token)
        if judged.kind == MISSING and own in judged.owners and (judged.registered or not doubts):
            _count(missing, token, times, sample_path, reason=judged.reason)
        elif judged.kind in (MISSING, OPEN, UNSURE):
            _count(limitations, token, times, sample_path, reason=judged.reason, package_of_this_mod=own in judged.owners)
    fields = _field_names({name for name in limitations if "." not in name and not tokens[name][2]}, providers)
    for name in fields:
        del limitations[name]
    for name in [name for name, row in limitations.items() if "." not in name and row["package_of_this_mod"] and not doubts]:
        missing[name] = {key: value for key, value in limitations.pop(name).items() if key != "package_of_this_mod"}
    if fields:
        notes.append(f"{len(fields)} name(s) that look like classes are fields of an installed class: " + ", ".join(sorted(fields)[:8]))
    if any(row["package_of_this_mod"] for row in limitations.values()):
        notes += doubts
    if index.aliases_unread:
        notes.append(f"short names count as known: {index.aliases_unread}")
    if index.unpaired_aliases:
        notes.append(f"{len(index.unpaired_aliases)} name(s) the plugin registers could not be tied to a class: " + ", ".join(sorted(index.unpaired_aliases)[:5]))
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_COMPAT",
        "save": str(campaign_xml),
        "mod_dir": str(mod_dir),
        "mod_id": mod_id,
        "build_tag": _build_tag_display(mod_dir),
        "status": _status(missing, referenced, limitations),
        "classes_indexed": len(index.canonical),
        "referenced": _referenced(referenced),
        "missing": _rows(missing, "reference"),
        "ambiguous": [{"alias": alias, "classes": classes} for alias, classes in sorted(ambiguous.items())],
        "limitations": _rows(limitations, "reference"),
        "index_notes": list(index.notes),
        "notes": notes,
    }


def _referenced(found: dict[str, dict]) -> dict:
    return {"count": len(found), "classes": [{"class": name, "occurrences": entry["occurrences"], "aliases": sorted(entry["aliases"])}
                                             for name, entry in sorted(found.items())]}


def _still_named(token: str, class_name: str, old: ModClassIndex, new: ModClassIndex) -> bool:
    """Whether the new build still gives `token` a class: the same one, or the one its plugin registers the name for (a moved class
    keeps loading under its old alias). A short name the old plugin registers needs the new one to do so too; one it does not register
    is a field's name, not the class's."""
    if new.explicit_aliases.get(token) in new.canonical:
        return True
    if class_name in new.canonical:
        return not old.registers(token) or new.provides(token)
    return not old.provides(token)


def compare_builds(save_path: Path, old_jar_or_mod: Path, new_jar_or_mod: Path) -> dict:
    """Which classes a save references that exist in `old_jar_or_mod` but not `new_jar_or_mod`.

    Pairs with `jar-audit`'s removed-class list: this narrows that list down
    to only the classes a *specific save* actually needs. UNKNOWN when the save names no class of the old build: then nothing was compared.
    """
    campaign_xml = _resolve_save_path(save_path)
    old_index, new_index = ModClassIndex(old_jar_or_mod), ModClassIndex(new_jar_or_mod)

    referenced_old: dict[str, dict] = {}
    dropped: set[str] = set()
    for token, (times, sample_path, _is_class) in _tokens_with_counts(campaign_xml).items():
        for class_name in old_index.resolve(token) or ():
            _count(referenced_old, class_name, times, sample_path, aliases=set())["aliases"].add(token)
            if not _still_named(token, class_name, old_index, new_index):
                dropped.add(class_name)
    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SAVE_COMPAT_COMPARE",
        "save": str(campaign_xml),
        "old": str(Path(old_jar_or_mod).expanduser().resolve()),
        "new": str(Path(new_jar_or_mod).expanduser().resolve()),
        "referenced_in_old": _referenced(referenced_old),
        "dropped_in_new": sorted(dropped),
        "status": "WILL_FAIL" if dropped else "LOADS" if referenced_old else "UNKNOWN",
        "notes": [FIELDS_NOT_CHECKED, *(f"{index.source} holds no class" for index in (old_index, new_index) if index.is_empty),
                  *old_index.notes, *new_index.notes],
    }
