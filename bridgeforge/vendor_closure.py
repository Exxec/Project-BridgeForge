"""The walk behind `vendor-plan` and `gene describe`: from ids and classes to every part of the mod they need.

It follows what the game follows: CSV rows, the classes, sprites and sounds they name, projectile and weapon specs, variant ->
hull -> built-ins and modules, ship systems, and the classes the code uses (`class_uses.py`).

With `index.loaded` (a gene) it takes what the game runs: a class in a loaded jar is followed by its bytecode, even when the mod
ships a source for it, since that source may be an older one (ROADMAP-3 106.3). Without it (RevenantLib rebuilds from source)
the shipped source is followed.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from bridgeforge.class_uses import used_by_class, used_by_source
from bridgeforge.phase_sprites import phase_sprite_paths
from bridgeforge.scan.scan_class_references import BEHAVIOR_CLASS_FIELDS, SPEC_CLASS_FIELDS, SYSTEM_CLASS_FIELDS, _is_external_dependency_class
from bridgeforge.scan.scan_javatext import _blank_java_comments
from bridgeforge.scan.scanner import _load_lenient_json_file

DESCRIPTIONS = "data/strings/descriptions.csv"
# The `type` of the text each kind shows (the API's Description.Type; 15 ids of RC10's own table stand there with two types).
DESCRIPTION_TYPES = {"hull": "SHIP", "weapon": "WEAPON", "shipsystem": "SHIP_SYSTEM"}
_ASSET = re.compile(r"\.(png|jpg|jpeg|ogg|wav|frag|vert|json)$", re.IGNORECASE)
_CLASS_NAME = re.compile(r"^[A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)+$")
_FRAME = re.compile(r"^(.*?)(\d+)(\.[A-Za-z]+)$")
# The fields of a spec that name a class: the scanner's.
_CLASS_FIELDS = frozenset({*SPEC_CLASS_FIELDS, *BEHAVIOR_CLASS_FIELDS, *SYSTEM_CLASS_FIELDS})
Link = tuple[str, str, str]  # (kind, id, the field that names it)


def _strings(value: object) -> list[str]:
    """The strings of a JSON list or of an object's values; anything else names nothing."""
    values = value if isinstance(value, list) else value.values() if isinstance(value, dict) else ()
    return [v for v in values if isinstance(v, str)]


def _dicts(value: object) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _links(source: dict, fields: tuple[tuple[str, str], ...], prefix: str = "") -> list[Link]:
    return [(kind, value.strip(), f"{prefix}{field}") for field, kind in fields
            if isinstance(value := source.get(field), str) and value.strip()]


def row_links(row: dict[str, str]) -> list[Link]:
    """The ship systems a ship_data.csv row names beside `system id`. The game builds the defense system only for a PHASE shield
    (RC8-105); any other hull's is read by nothing."""
    phase = (row.get("shield type") or "").strip().upper() == "PHASE"
    return _links(row, (("travel drive", "shipsystem"), *((("defense id", "shipsystem"),) if phase else ())))


def spec_links(suffix: str, spec: dict) -> list[Link]:
    """The ids of other parts one spec file names in fields only it has. The closure follows them and `genome/dependents.py` finds
    a removed part's other users by them: one list, so a part cannot become a member whose neighbours nobody looks for."""
    if suffix == ".skin":
        return _links(spec, (("systemId", "shipsystem"),))
    if suffix == ".system":
        return _links(spec, (("droneVariant", "variant"), ("weaponDataId", "weapon")))
    if suffix == ".wpn":
        return _links(spec, (("projectileSpecId", "projectile"),))
    if suffix == ".proj":
        return _links(_dict(spec.get("behaviorSpec")), (("projectileSpec", "projectile"), ("payloadWeaponId", "weapon"),
                                                         ("targetingLaserId", "weapon")), "behaviorSpec.")
    if suffix == ".variant":
        modules = spec.get("modules")  # a list of {slot: variant}, or one such object (RC8-95)
        blocks = _dicts(modules if isinstance(modules, list) else [modules])
        return [("variant", named.strip(), "modules") for block in blocks for named in _strings(block) if named.strip()]
    return []


class Closure:
    """One walk over `source` (the mod's `_Index`) and `vanilla` (the core's, empty without a core)."""

    def __init__(self, source, vanilla, table_of: dict[str, str], *, dependencies: Iterable[str] = ()) -> None:
        self.source, self.vanilla, self.table_of = source, vanilla, table_of
        self.root: Path = source.root
        self.dependencies = sorted(dependencies)
        self.include: dict[str, dict] = {}     # key -> entry
        self.missing: list[str] = []
        self.suspects: list[dict] = []         # only for a gene (`source.loaded`): what could not be judged
        self.from_vanilla: list[str] = []
        self._texts_left: dict[str, str] = {}  # {id: why its description, of another type, was not taken}
        self.ids: dict[tuple[str, str], None] = {}
        self.queue: list[tuple[str, str, str]] = []
        self.core_known = vanilla.root is not None

    def walk(self, ids: Iterable[tuple[str, str]], classes: Iterable[str]) -> None:
        self.queue = [("id", f"{kind}:{ident}", "requested") for kind, ident in ids]
        self.queue += [("class", name, "requested") for name in classes]
        seen: set[tuple[str, str]] = set()
        position = 0
        while position < len(self.queue):
            what, key, why = self.queue[position]
            position += 1
            if (what, key) in seen:
                continue
            seen.add((what, key))
            if what == "file":
                self._file(key, why)
            elif what == "class":
                self._class(key, why)
            elif what == "projectile":
                self._projectile(key, why)
            else:
                self._id(key, why)
        self._say_texts_left()

    # ---------------------------------------------------------------- what is recorded

    def _say_texts_left(self) -> None:
        """A wing and its hull often share an id: the text is the hull's, and carried with it."""
        for ident, reason in self._texts_left.items():
            path = f"{DESCRIPTIONS} [{ident}]"
            if f"csv-row:{path}" not in self.include:
                self._unjudged(path, ident, reason)

    def _add(self, what: str, path: str, reason: str) -> None:
        self.include.setdefault(f"{what}:{path}", {"what": what, "path": path, "reason": reason})

    def _add_path(self, path: Path, reason: str) -> None:
        self._add("file", path.relative_to(self.root).as_posix(), reason)

    def _unjudged(self, path: str, mention: str, reason: str) -> None:
        if self.source.loaded:
            self.suspects.append({"path": path, "mentions": [mention], "reason": reason})

    # ---------------------------------------------------------------- what is asked for

    def _need(self, kind: str, ident: object, why: str) -> None:
        if isinstance(ident, str) and ident.strip():
            self.queue.append(("id", f"{kind}:{ident.strip()}", why))

    def _need_known(self, kind: str, ident: object, why: str) -> None:
        """As `_need`, for a field followed since 106.3: without a core, a plan for RevenantLib does not list vanilla's own parts
        as missing on its account."""
        if isinstance(ident, str) and (self.core_known or self.source.loaded or self.source.defines(kind, ident.strip())):
            self._need(kind, ident, why)

    def _follow(self, links: list[Link], key: str) -> None:
        for kind, ident, field in links:
            if kind == "projectile":
                self.queue.append(("projectile", ident, f"{key} {field}"))
            else:
                self._need_known(kind, ident, f"{key} {field}")

    def _need_value(self, value: object, why: str) -> None:
        """Follow a JSON/CSV value the way the game would: asset paths and class names."""
        if isinstance(value, dict):
            for key, item in value.items():
                if key in _CLASS_FIELDS and isinstance(item, str):
                    self._need_class(item, f"{why}.{key}")
                else:
                    self._need_value(item, f"{why}.{key}")
        elif isinstance(value, list):
            for item in value:
                self._need_value(item, why)
        elif isinstance(value, str) and value.strip():
            text = value.strip().replace("\\", "/")
            if _ASSET.search(text) and "/" in text:
                self.queue.append(("file", text, why))
            elif text in self.source.classes.names:
                self.queue.append(("class", text, why))

    def _need_class(self, name: str, why: str) -> None:
        """A field that must hold a class the game can load. One that nothing defines was dropped without a word before 106.3."""
        name = name.strip()
        if not name:
            return
        known = next((held for held in (name, name.split("$", 1)[0]) if held in self.source.classes.names), None)
        if known:  # `a.B$C` of a loose script is in a/B.java
            self.queue.append(("class", known, why))
        elif not _CLASS_NAME.match(name) or name in self.vanilla.classes.names:
            return
        elif _is_external_dependency_class(name):
            self._unjudged(name, name, f"a library's class ({why}): not looked for")
        elif not self.core_known:
            self._unjudged(name, name, f"a class the mod does not hold ({why}); without the core it cannot be told whether the game has it")
        elif self.dependencies:
            self._unjudged(name, name, f"a class neither the mod nor the core holds ({why}); perhaps from {', '.join(self.dependencies)}")
        else:
            self.missing.append(f"class {name} ({why}; neither the mod nor the core holds it)")

    # ---------------------------------------------------------------- one part each

    def _file(self, key: str, why: str) -> None:
        if self.source.has_file(key):
            self._add("file", key, why)
        elif self.vanilla.has_file(key):
            self.from_vanilla.append(f"file {key}")
        else:
            self.missing.append(f"file {key} ({why})")

    def _class(self, key: str, why: str) -> None:
        path, compiled = self.source.sources.get(key), self.source.jar_classes.get(key)
        outer = key.split("$", 1)[0]
        if path is None and not self.source.loaded and outer in self.source.sources:
            self.queue.append(("class", outer, why))  # its source is the outer class's
            return
        if path is None and compiled is None:
            self.missing.append(f"class {key} ({why})")
            return
        member = self.source.member_name(key) if compiled else ""
        if path is not None:
            self._add_path(path, f"class {key} ({why}{f'; source of {member}' if compiled else ''})")
        elif self.source.loaded:
            self._add("jar-class", member, f"class {key} ({why})")
        else:
            self._add("jar-class", member, f"class {key} ({why}); compiled only, no loose source in the mod: RevenantLib builds from source, so its source must be found or decompiled")
        if compiled and (path is None or self.source.loaded):
            info = compiled[1]
            used = [(other, f"referenced by {key}") for other in used_by_class(key, info, self.source.classes)]
            # \x01 and \x02 mark the parts filled in at run time (javac's string concatenation): such a text names no file
            literals = sorted(s for s in info.string_constants or () if "\x01" not in s and "\x02" not in s)
        else:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            used = [(other, f"used by {key}") for other in used_by_source(key, text, self.source.classes)]
            literals = re.findall(r'"([^"\n]+)"', _blank_java_comments(text))
        self.queue += [("class", other, reason) for other, reason in used]
        for literal in literals:
            self._need_value(literal, f"string in {key}")

    def _projectile(self, ident: str, why: str) -> None:
        """A .proj by its id. A weapon whose projectile nothing defines stops the game (RC8-97); a missile's child projectile is
        looked up by name when it splits (RC8-105)."""
        path = self.source.proj.get(ident)
        if path is not None:
            self._add_path(path, why)
            spec = _load_lenient_json_file(path)
            if isinstance(spec, dict):
                self._need_value(spec, f"projectile {ident}")
                self._follow(spec_links(".proj", spec), f"projectile {ident}")
        elif ident in self.vanilla.proj:
            self.from_vanilla.append(f"projectile:{ident}")
        elif self.core_known or self.source.loaded:
            self.missing.append(f"projectile:{ident} ({why})")

    def _id(self, key: str, why: str) -> None:
        kind, ident = key.split(":", 1)
        source = self.source
        if not source.defines(kind, ident):
            if self.vanilla.defines(kind, ident):
                self.from_vanilla.append(key)
            else:
                rowless = "; its .ship has no ship_data.csv row, so the game leaves it out (RC8-97)" if kind == "hull" and ident in source.ship else ""
                self.missing.append(f"{key} ({why}{rowless})")
            return
        self.ids[(kind, ident)] = None
        row = source.rows.get(kind, {}).get(ident)
        if row is not None:
            self._row(kind, ident, key, row, why)
        elif kind in ("hull", "shipsystem") and ident not in source.skin:
            self._row_of_the_game(kind, ident, key)
        self._description(kind, ident, key)
        specs = {"weapon": source.wpn, "variant": source.variant, "shipsystem": source.system,
                 "hull": {**source.skin, **source.ship}}.get(kind, {})
        path = specs.get(ident)
        if path is None:
            self._no_spec(kind, ident, key, row is not None, why)
            return
        self._add_path(path, why if row is None else f"{key} spec")
        spec = _load_lenient_json_file(path)
        if isinstance(spec, dict):
            self._need_value(spec, f"{key} spec")
            self._animation_frames(spec, key)
            self._follow(spec_links(path.suffix.lower(), spec), key)
            if kind == "hull":
                self._hull(ident, spec, key)
            elif kind == "variant":
                self._variant(spec, key)

    def _row_of_the_game(self, kind: str, ident: str, key: str) -> None:
        """A changed copy of a vanilla hull or system: the file is the mod's, its row the game's."""
        if ident in self.vanilla.rows.get(kind, {}):
            self.from_vanilla.append(key)
        else:
            self._unjudged(self.table_of[kind], ident, f"{key} has no row in the mod's table: undecided without the core, whose own row it may use")

    def _no_spec(self, kind: str, ident: str, key: str, has_row: bool, why: str) -> None:
        if not has_row:
            self.missing.append(f"{key}: defined by a file this tracer does not read ({why})")
            return
        suffix = {"weapon": ".wpn", "hull": ".ship", "shipsystem": ".system"}.get(kind)
        vanilla = {"weapon": self.vanilla.wpn, "hull": self.vanilla.ship, "shipsystem": self.vanilla.system}.get(kind, {})
        if suffix and self.source.loaded and self.core_known and ident not in vanilla:
            self.missing.append(f"{key}: it has a table row but no {suffix} in a folder the game reads (RC8-100)")
        elif ident in vanilla:  # the row is the mod's, the file the game's
            self.from_vanilla.append(key)

    def _row(self, kind: str, ident: str, key: str, row: dict[str, str], why: str) -> None:
        self._add("csv-row", f"{self.table_of[kind]} [{ident}]", why)
        for column, value in row.items():
            if not column or not value:
                continue
            reason = f"{key} row column '{column}'"
            if kind == "hullmod" and column == "script" and isinstance(value, str):
                self._need_class(value, reason)
            else:
                self._need_value(value, reason)
        if kind == "wing":
            self._need("variant", row.get("variant", ""), f"{key} row column 'variant'")
        if kind == "hull":
            self._need("shipsystem", row.get("system id", ""), f"{key} row column 'system id'")
            for link_kind, named, column in row_links(row):
                self._need_known(link_kind, named, f"{key} row column '{column}'")
            shown = (row.get("codex variant id") or "").strip()
            if self.source.defines("variant", shown):
                self._unjudged(f"{self.table_of[kind]} [{ident}]", shown, "the loadout the codex shows for this hull (`codex variant id`): not "
                               "carried, and what the game does without it is not known")

    def _description(self, kind: str, ident: str, key: str) -> None:
        types = self.source.description_types.get(ident)
        wanted = DESCRIPTION_TYPES.get(kind)
        if not types:
            return
        if wanted not in types:  # a row of another type is another thing's text (106.3), unless a script of this one shows it
            self._texts_left.setdefault(ident, f"a text of type {types[0]} with this id, which the game does not show for {key}: "
                           "not carried, and a script of the piece may show it")
            return
        if self.source.loaded and types[0] != wanted:
            # A gene names a row by its id alone, which is the first row's: the text of another type.
            self.missing.append(f"{DESCRIPTIONS} [{ident}] of type {wanted} ({key} description): a {types[0]} row of the same id stands "
                                "before it, and a gene can name only the first")
            return
        self._add("csv-row", f"{DESCRIPTIONS} [{ident}]", f"{key} description")

    # ---------------------------------------------------------------- what each spec names

    def _hull(self, ident: str, spec: dict, key: str) -> None:
        self._need("hull", spec.get("baseHullId", ""), f"{key} skin baseHullId")
        for field, kind in (("builtInMods", "hullmod"), ("builtInWeapons", "weapon"), ("builtInWings", "wing")):
            for named in _strings(spec.get(field)):
                self._need(kind, named, f"{key} {field}")
        for named in _strings(spec.get("removeBuiltInMods")):
            self._need_known("hullmod", named, f"{key} removeBuiltInMods")
        text = spec.get("descriptionId")
        if isinstance(text, str) and text.strip():
            self._description("hull", text.strip(), f"{key} descriptionId")
        # Images the game derives from a phase hull's sprite (RC8-51, 94.G2 slice 21).
        source, vanilla = self.source, self.vanilla
        self.queue += [("file", path, f"{key} phase sprite: {why} (RC8-51)")
                       for path, why in phase_sprite_paths(ident, [source, vanilla], source.phase_systems(vanilla))]

    def _variant(self, spec: dict, key: str) -> None:
        self._need("hull", spec.get("hullId", ""), f"{key} hullId")
        for field, kind in (("hullMods", "hullmod"), ("permaMods", "hullmod"), ("sMods", "hullmod"), ("wings", "wing")):
            for named in _strings(spec.get(field)):
                self._need(kind, named, f"{key} {field}")
        for group in _dicts(spec.get("weaponGroups")):
            for named in _strings(_dict(group.get("weapons"))):
                self._need("weapon", named, f"{key} weaponGroups")

    def _animation_frames(self, spec: dict, key: str) -> None:
        self.queue += [("file", path, f"{key} {why}") for path, why in animation_frames(spec)]


def animation_frames(spec: dict) -> list[tuple[str, str]]:
    """[(image path, why)] of an animated spec: it names frame 0 (`...generic00.png`) plus `numFrames`; the game loads the rest.

    Evidence: thruster_fighter_sm.wpn has numFrames 5 on f_engine_sm_generic00.png, and RevenantLib's
    hand-traced closure (PROVENANCE.md, 2026-09-14) needed frames 00-04.
    """
    frames = spec.get("numFrames")
    if not isinstance(frames, int) or frames < 2:
        return []
    found: list[tuple[str, str]] = []
    for field, value in spec.items():
        match = _FRAME.match(value.replace("\\", "/")) if isinstance(value, str) and _ASSET.search(value) else None
        if match:
            prefix, digits, suffix = match.groups()
            found += [(f"{prefix}{frame:0{len(digits)}d}{suffix}", f"{field} frame {frame} of numFrames {frames}") for frame in range(frames)]
    return found


def jar_label(member: str) -> str:
    """`x.jar!a/B.class` for `jars/x.jar!a/B.class`: how vendor-plan has always named a compiled class."""
    jar, _, entry = member.partition("!")
    return f"{PurePosixPath(jar).name}!{entry}"


__all__ = ["DESCRIPTIONS", "DESCRIPTION_TYPES", "Closure", "Link", "jar_label", "row_links", "spec_links"]
