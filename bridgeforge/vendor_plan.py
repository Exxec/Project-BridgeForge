"""`bridgeforge vendor-plan`: trace the closure of one piece of an abandoned mod for RevenantLib (ROADMAP P14 item 4).

When a mod needs one small piece (a hull mod, weapon, wing, hull or ship system) that only a large,
hard-to-revive mod provides, the piece can be copied into RevenantLib instead of reviving the whole
provider (owner decision 2026-09-25: RevenantLib collects content from mods whose authors have
vanished). Copying is only right when the closure is right: RevenantLib's `shields_formshield`
fold found `FormShieldPlugin.java`, a combat plugin that implements the shield's effect, which no
file of the hull mod itself references. A tracer that follows references alone would silently drop
it; one that takes everything nearby would silently add it.

So this only plans. It follows the references the game itself follows (CSV rows, the classes they
name, sprite/sound paths, projectile specs, variant -> hull -> built-ins, ship systems, Java imports
and same-package classes), skips what vanilla provides, and lists every other provider file or class
that mentions one of the closure's ids as SUSPECT, for a person to decide. Nothing is copied.
"""
from __future__ import annotations

import functools
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bridgeforge.analysis_reuse import kept
from bridgeforge.class_uses import ClassNames
from bridgeforge.scan.scan_classfile import _ClassFileInfo, _loaded_mod_jars, declared_mod_jars
from bridgeforge.scan.scan_spec_files import spec_files
from bridgeforge.scan.scanner import _load_lenient_json_file, _parse_class_file, _read_csv_rows_lenient, iter_class_files_in_jars
from bridgeforge.file_hash import sha256_file as _sha256  # 96.5 A10
from bridgeforge.game_csv import game_rows
from bridgeforge.safeio import atomic_write_bytes
from bridgeforge.phase_sprites import VANILLA_PHASE_SYSTEMS, phase_systems
from bridgeforge.vendor_closure import DESCRIPTIONS, Closure, jar_label

SCHEMA_VERSION = 1
KINDS = ("hullmod", "weapon", "wing", "hull", "variant", "shipsystem")
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
_TABLES = {
    "hullmod": "data/hullmods/hull_mods.csv",
    "weapon": "data/weapons/weapon_data.csv",
    "wing": "data/hulls/wing_data.csv",
    "hull": "data/hulls/ship_data.csv",
    "shipsystem": "data/shipsystems/ship_systems.csv",
}
# Files that consume ids (fit, field or list them) rather than implement them: a variant fitting the
# hull mod is a user of the piece, not a part of it.
_CONSUMER_SUFFIXES = {".variant", ".ship", ".skin", ".faction"}
_TEXT_SUFFIXES = {".java", ".json", ".csv", ".ship", ".skin", ".variant", ".wpn", ".proj", ".system", ".faction", ".txt"}


class VendorPlanError(ValueError):
    """Raised for a missing provider, a malformed --id, or a target that is not a mod folder."""


def _mod_root(path: Path) -> Path:
    from .mod_files import ModRootError, workspace_or_mod_root

    try:
        return workspace_or_mod_root(path)
    except ModRootError as exc:
        raise VendorPlanError(str(exc)) from exc


def _rows(root: Path, table: str) -> dict[str, dict[str, str]]:
    """{id: first row} of the rows the game keeps: a row whose line starts with '#' is not there (RC8-47, 94.G2 slice 16)."""
    rows: dict[str, dict[str, str]] = {}
    for row in game_rows(root / table) or []:
        ident = (row.get("id") or "").strip()
        if ident and not ident.startswith("#"):
            rows.setdefault(ident, row)
    return rows


def _specs(root: Path, folder: str, pattern: str, key: str) -> dict[str, Path]:
    found: dict[str, Path] = {}
    base = root / folder
    for path in sorted(base.rglob(pattern)) if base.is_dir() else []:
        data = _load_lenient_json_file(path)
        declared = data.get(key) if isinstance(data, dict) else None
        found.setdefault(declared if isinstance(declared, str) and declared else path.stem, path)
    return found


def _spec_index(root: Path, suffix: str, key: str) -> dict[str, Path]:
    """{declared id: file} of the specs the game reads (RC8-100: weapons and projectiles stand under data/shipsystems too)."""
    found: dict[str, Path] = {}
    for path in spec_files(root, suffix):
        data = _load_lenient_json_file(path)
        declared = data.get(key) if isinstance(data, dict) else None
        found.setdefault(declared if isinstance(declared, str) and declared else path.stem, path)
    return found


def _through_link(root: Path, path: Path) -> bool:
    """Whether a folder between `root` and `path` is a link or junction, which leads out of the mod."""
    folders = [root.joinpath(*path.relative_to(root).parts[:depth]) for depth in range(1, len(path.relative_to(root).parts))]
    return any(folder.is_symlink() or folder.is_junction() for folder in folders)


def loaded_jars(root: Path) -> list[Path]:
    """The jars a gene's classes come from: those the game loads. Without a list in mod_info.json every jar of the mod counts,
    as for the scanner's checks, but not one behind a link."""
    jars = _loaded_mod_jars(root)
    return jars if declared_mod_jars(root) else [jar for jar in jars if not _through_link(root, jar)]


def jar_path(root: Path, jar: Path) -> str:
    """The jar's path in the mod, spelled as on disk (mod_info.json may write another letter case)."""
    try:
        return jar.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:  # reached through a link
        return jar.relative_to(root).as_posix()


class _Index:
    """What one mod folder defines, keyed the way the game resolves it. With `loaded`, its code is what the game runs: classes only
    from the jars it loads (an old jar left beside the listed one gave a gene the old class, ROADMAP-3 106.3), and of two
    sources of one class the one at its package path."""

    def __init__(self, root: Path | None, *, loaded: bool = False):
        self.root = root
        self.loaded = loaded
        present = root if root is not None and root.is_dir() else None
        self.rows = {kind: _rows(present, table) for kind, table in _TABLES.items()} if present else {kind: {} for kind in _TABLES}
        self.description_types: dict[str, list[str]] = {}
        for row in (game_rows(present / DESCRIPTIONS) or []) if present else []:
            self.description_types.setdefault((row.get("id") or "").strip(), []).append((row.get("type") or "").strip().upper())
        self.wpn = _spec_index(present, ".wpn", "id") if present else {}
        self.proj = _spec_index(present, ".proj", "id") if present else {}
        self.ship = _spec_index(present, ".ship", "hullId") if present else {}
        self.skin = _spec_index(present, ".skin", "skinHullId") if present else {}
        self.variant = _spec_index(present, ".variant", "variantId") if present else {}
        self.system = _spec_index(present, ".system", "id") if present else {}
        self.sources: dict[str, Path] = {}
        self.jar_classes: dict[str, tuple[str, _ClassFileInfo]] = {}
        self._phase: dict[str, tuple[str, str]] | None = None
        self.below: _Index | None = None  # the game's own index, when it is known (`index_pair`)
        if present:
            self._read_sources(present)
            self._read_jars(present)

    def _read_sources(self, root: Path) -> None:
        # Every .java in the mod: loose scripts under data/ and a jar's own source (commonly src/),
        # so a jar class whose source ships with the mod is vendored as source.
        for source in sorted(root.rglob("*.java")):
            text = _COMMENTS.sub("", source.read_text(encoding="utf-8-sig", errors="replace"))
            package = _PACKAGE.search(text)
            name = f"{package.group(1)}.{source.stem}" if package else source.stem
            held = self.sources.get(name)
            if held is None or not (self.loaded and held == root / f"{name.replace('.', '/')}.java"):
                self.sources[name] = source

    def _read_jars(self, root: Path) -> None:
        listed = declared_mod_jars(root) or []  # first, so a copy of a class in a spare jar is not taken for it
        jars = loaded_jars(root) if self.loaded else [*listed, *(jar for jar in sorted(root.rglob("*.jar")) if jar not in listed)]
        names = {jar: jar_path(root, jar) for jar in jars}
        for jar, member, data in iter_class_files_in_jars(jars):
            info = _parse_class_file(data)
            if info is not None and info.this_class:
                self.jar_classes.setdefault(info.this_class.replace("/", "."), (f"{names[jar]}!{member}", info))

    @functools.cached_property
    def classes(self) -> ClassNames:
        return ClassNames({*self.sources, *self.jar_classes})

    def member_name(self, name: str) -> str:
        """How a plan names compiled class `name`: a gene by its jar's path in the mod, vendor-plan by the jar's name."""
        member = self.jar_classes[name][0]
        return member if self.loaded else jar_label(member)

    def phase_systems(self, vanilla: "_Index") -> dict[str, tuple[str, str]]:
        """The phase systems of this mod and `vanilla` (RC8-51), read once, at the first hull that asks."""
        if self._phase is None:
            known = phase_systems([self, vanilla])
            self._phase = known if vanilla.root is not None else {**VANILLA_PHASE_SYSTEMS, **known}
        return self._phase

    def defines(self, kind: str, ident: str) -> bool:
        if kind == "variant":
            return ident in self.variant
        if kind == "hull":
            return ident in self.rows["hull"] or ident in self.skin or (ident in self.ship and self._row_below(kind, ident))
        if kind == "shipsystem":
            return ident in self.rows[kind] or (ident in self.system and self._row_below(kind, ident))
        if kind == "weapon":
            return ident in self.rows["weapon"] or ident in self.wpn
        return ident in self.rows.get(kind, {})

    def _row_below(self, kind: str, ident: str) -> bool:
        """Whether a .ship or .system without a row of its own has the game's: a mod's changed copy of a vanilla hull ships the
        file alone, and the tables are merged. Without any row the game drops a .ship (RC8-97). Without a core it is undecided,
        and the file stays."""
        return self.below is None or ident in self.below.rows[kind]

    def has_file(self, relative: str) -> bool:
        return self.root is not None and (self.root / relative).is_file()


def index_pair(root: Path, vanilla_core: Path | None, *, loaded: bool = False) -> tuple[_Index, _Index]:
    """The mod's index and the game's (empty without a core), the first knowing the rows the second brings."""
    place, core_place = Path(root), Path(vanilla_core).expanduser().resolve() if vanilla_core else None

    def paired() -> tuple[_Index, _Index]:
        core = kept(("index", core_place), lambda: _Index(core_place))
        own = _Index(place, loaded=loaded)
        if core.root is not None:
            own.below = core.below = core
        return own, core

    return kept(("index pair", place, core_place, loaded), paired)


def _requested(ids: list[str]) -> list[tuple[str, str]]:
    requested = []
    for item in ids:
        kind, _, ident = item.partition(":")
        if kind not in KINDS or not ident:
            raise VendorPlanError(f"--id expects kind:id with kind one of {', '.join(KINDS)}; got {item!r}")
        requested.append((kind, ident))
    return requested


def _dependency_ids(info: object) -> list[str]:
    listed = info.get("dependencies") if isinstance(info, dict) else None
    return [d["id"] for d in listed if isinstance(d, dict) and isinstance(d.get("id"), str)] if isinstance(listed, list) else []


def _mentions(root: Path, source: _Index, closure: Closure) -> tuple[list[dict], list[dict]]:
    """(suspects, used_by): the mod's other files and compiled classes that mention one of the closure's ids."""
    included_files = {entry["path"] for entry in closure.include.values() if entry["what"] == "file"}
    included_classes = {name for name, path in source.sources.items() if path.relative_to(root).as_posix() in included_files}
    included_classes |= {name for name in source.jar_classes if f"jar-class:{source.member_name(name)}" in closure.include}
    suspects = []
    used_by = []
    needles = sorted({ident for _kind, ident in closure.ids}, key=len, reverse=True)
    tables = set(_TABLES.values()) | {DESCRIPTIONS}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if not path.is_file() or path.suffix.lower() not in _TEXT_SUFFIXES or relative in included_files or relative in tables or relative == "mod_info.json":
            continue
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if path.suffix.lower() == ".java":
            text = _COMMENTS.sub("", text)  # a comment naming the id is not code that uses it
        hits = [needle for needle in needles if needle in text]
        if hits and path.suffix.lower() in _CONSUMER_SUFFIXES:
            used_by.append({"path": relative, "mentions": hits})
        elif hits:
            suspects.append({"path": relative, "mentions": hits, "reason": "mentions a closure id but nothing in the closure references this file: decide whether it is part of the piece (it may implement the piece's effect, as FormShieldPlugin did)"})
    for name, (_member, class_info) in sorted(source.jar_classes.items()):
        if name in included_classes:
            continue
        hits = [needle for needle in needles if any(needle in constant for constant in class_info.string_constants or ())]
        if hits:
            suspects.append({"path": source.member_name(name), "mentions": hits, "reason": "compiled class whose string constants mention a closure id; nothing in the closure references it"})
    return suspects, used_by


def shared_entries(root: Path, include: list[dict], vanilla_core: Path | None, target: Path | None) -> tuple[list[str], list[str]]:
    """What the files of `include` need from the provider's sounds.json, engine_styles.json and hull_styles.json: (one MISSING line
    for each entry, the entries the target has with other content). A plan copies whole files and CSV rows, never one entry of a
    shared file, and without them the game stops (RC8-49, RC8-52, RC8-53, RC8-87; 106.3 C5). A gene carries these itself (`genome/gene.py`)."""
    from bridgeforge.genome.combat_needs import donor_needs
    from bridgeforge.scan.scan_hull_needs import HULL_STYLES, _json_object

    # donor_needs opens a jar class by its jar's path in the mod, which a plan for RevenantLib shortens: its code is looked at by a person
    members = [entry for entry in include if entry["what"] == "file" and (root / entry["path"]).is_file()]
    needs = donor_needs(root, members, vanilla_core)
    wanted = [entry.partition("#/")[::2] for entry in needs["donor"] if "#/" in entry]
    provided = _json_object(root / HULL_STYLES)
    known = _json_object(Path(vanilla_core) / HULL_STYLES) if vanilla_core else {}
    hulls = [_json_object(root / m["path"]) for m in members if m["path"].lower().endswith((".ship", ".skin"))]
    styles = sorted({spec["style"] for spec in hulls if isinstance(spec.get("style"), str)} - set(known))
    wanted += [(HULL_STYLES, style.replace("~", "~0").replace("/", "~1")) for style in styles if style in provided]
    held = {file: _json_object(target / file) for file in {HULL_STYLES, *(file for file, _key in wanted)}} if target else {}
    given = {file: _json_object(root / file) for file, _key in wanted}
    lines, differ = [], []
    for file, pointer in wanted:
        key = pointer.replace("~1", "/").replace("~0", "~")
        if key not in held.get(file, {}):
            lines.append(f"{file} [{key}]: the provider defines it in this shared file: copy the entry, and the files it names, by hand")
        elif held[file][key] != given[file].get(key):
            differ.append(f"{file} [{key}]")
    if known:  # without the core's own styles, or with a core that cannot be read, none can be called undefined
        lines += [f"hull style {style}: no hull_styles.json defines it (RC8-49)" for style in styles if style not in provided and style not in held.get(HULL_STYLES, {})]
    return lines + (needs["missing"] if vanilla_core else []), differ


def vendor_plan(provider: Path, ids: list[str], *, target: Path | None = None, vanilla_core: Path | None = None,
                policy_path: Path | None = None, classes: list[str] | None = None, loaded: bool = False) -> dict:
    """`classes` (dotted names) also seed the closure: a combat-plugin gene starts from its class (ROADMAP-3 94.G2 schema 4).
    `loaded`: follow the code the game runs instead of the shipped source (a gene; vendor_closure.py)."""
    root = _mod_root(provider)
    requested = _requested(ids)
    info = _load_lenient_json_file(root / "mod_info.json")
    mod_id = info.get("id") if isinstance(info, dict) else None
    mod_name = info.get("name") if isinstance(info, dict) else None
    source, vanilla = index_pair(root, vanilla_core, loaded=loaded)
    target_root = _mod_root(target) if target else None
    destination = _Index(target_root) if target_root else None
    closure = Closure(source, vanilla, _TABLES, dependencies=_dependency_ids(info))
    closure.walk(requested, classes or [])
    already = [f"{kind}:{ident}" for kind, ident in closure.ids if destination is not None and destination.defines(kind, ident)]
    suspects, used_by = _mentions(root, source, closure)

    collisions = []
    if target_root is not None:
        for entry in closure.include.values():
            if entry["what"] == "file" and (target_root / entry["path"]).is_file():
                same = (target_root / entry["path"]).read_bytes() == (root / entry["path"]).read_bytes()
                collisions.append({"path": entry["path"], "identical": same})

    shared, differ = ([], []) if loaded else shared_entries(root, list(closure.include.values()), vanilla_core, target_root)
    collisions += [{"path": entry, "identical": False} for entry in differ]

    from .substitutes import revival_licence

    return {
        "schema_version": SCHEMA_VERSION, "mode": "VENDOR_PLAN", "provider": str(root), "provider_mod_id": mod_id,
        "requested": [f"{kind}:{ident}" for kind, ident in requested], "target": str(target_root) if target_root else None,
        "closure_ids": sorted(f"{kind}:{ident}" for kind, ident in closure.ids),
        "include": sorted(closure.include.values(), key=lambda entry: (entry["what"], entry["path"])),
        "suspects": suspects + closure.suspects, "used_by": used_by, "missing": closure.missing + shared, "missing_shared": shared,
        "vanilla_core": str(vanilla_core) if vanilla_core else None,
        "provided_by_vanilla": sorted(set(closure.from_vanilla)),
        "already_in_target": sorted(set(already)), "target_collisions": sorted(collisions, key=lambda entry: entry["path"]),
        "licence": revival_licence(mod_id, mod_name, policy_path),
        "note": "A plan only: nothing is copied. Resolve every SUSPECT (part of the piece, or not) and every MISSING entry before folding into RevenantLib; record the decision in its PROVENANCE.md.",
    }


def render(plan: dict) -> str:
    lines = [f"VENDOR_PLAN {', '.join(plan['requested'])} from {plan['provider_mod_id']} ({plan['provider']})",
             f"  licence: {plan['licence']['decision']}" + (f" ({plan['licence']['reason']})" if plan["licence"].get("reason") else "")]
    lines.append(f"  closure ids: {', '.join(plan['closure_ids']) or 'none'}")
    for entry in plan["include"]:
        lines.append(f"  INCLUDE {entry['what']} {entry['path']}  <- {entry['reason']}")
    for entry in plan["suspects"]:
        lines.append(f"  SUSPECT {entry['path']} (mentions {', '.join(entry['mentions'])})")
    for entry in plan.get("used_by", []):
        lines.append(f"  used by {entry['path']} (not part of the piece)")
    for item in plan["missing"]:
        lines.append(f"  MISSING {item}")
    for item in plan["provided_by_vanilla"]:
        lines.append(f"  vanilla provides {item}")
    for item in plan["already_in_target"]:
        lines.append(f"  ALREADY IN TARGET {item}")
    for entry in plan["target_collisions"]:
        lines.append(f"  TARGET HAS {entry['path']} ({'identical' if entry['identical'] else 'DIFFERENT bytes'})")
    return "\n".join(lines)


def dumps(plan: dict) -> str:
    return json.dumps(plan, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Copying a plan (`vendor-copy --plan`, ROADMAP P15 item 7)
# ---------------------------------------------------------------------------

_CSV_ROW = re.compile(r"^(?P<table>.+?\.csv) \[(?P<id>.+)\]$")



def _with_rows(table: Path, header: list[str], rows: list[dict[str, str]]) -> tuple[bytes, list[str]]:
    """(the CSV with the rows added under its own header, or under `header` when it is absent; the source columns the target header
    has no room for). Nothing is written, and what the table holds stays byte for byte, also where it is not UTF-8."""
    import csv
    import io

    raw = table.read_bytes() if table.is_file() else b""
    existing_header = next(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))), [])
    columns = existing_header or header
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    if not existing_header:
        writer.writerow(columns)
    for row in rows:
        cells = [row.get(column) or "" for column in columns]
        at = buffer.tell()
        writer.writerow(cells)
        if cells[0].startswith("#") and buffer.getvalue()[at] == "#":  # the game drops a line starting with `#`, not one starting with a quote (RC8-47)
            buffer.seek(at)
            buffer.write(f'"{cells[0]}"' + buffer.getvalue()[at + len(cells[0]):])
    prefix = b"" if not raw or raw.endswith(b"\n") else b"\n"  # never glue a row onto the last line
    return raw + prefix + buffer.getvalue().encode("utf-8"), sorted({column for row in rows for column in row} - set(columns) - {None})


def _outside(root: Path, names: list[str]) -> list[str]:
    """The names that do not lie in `root` once resolved: a plan is a file anybody may have edited, and `../x` left the mod (106.3)."""
    top = root.resolve()
    return [name for name in names if not (root / name).resolve().is_relative_to(top)]


def open_quote_reason(table: Path) -> str | None:
    """Why no row can be appended to `table`: the game takes everything after an unclosed quote as text of one cell."""
    from .game_csv import loader_table

    line = loader_table(table.read_bytes().decode("utf-8-sig", errors="replace")).open_quote if table.is_file() else None
    return None if line is None else f"{table}: a quote is still open at the end (the last one is on line {line}), and the game would not read a row after it; close it first. Nothing was copied."


def write_all(target: Path, new: dict[str, bytes], record: Callable[[], None]) -> None:
    """Every file of `new` and then `record`, or none: when one cannot be written, or the copies cannot be recorded, the files are put
    back (106.3 C6)."""
    before = {name: (target / name).read_bytes() if (target / name).is_file() else None for name in new}
    try:
        for name, data in new.items():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(target / name, data)
        record()
    except (OSError, ValueError):
        for name, old in before.items():
            if old is None:
                (target / name).unlink(missing_ok=True)
            elif (target / name).read_bytes() != old:
                atomic_write_bytes(target / name, old)
        raise


def copy_plan(plan: dict, to_mod: Path, *, apply: bool = False, allow_partial: bool = False, policy_path: Path | None = None) -> dict:
    """Copy exactly what a `vendor-plan` lists into `to_mod`: files byte for byte, CSV rows appended.

    The plan is re-checked against the provider as it is now, never trusted: every listed file and
    row must still exist (else STALE), and the licence is re-read from release_policy.json (a
    local-only provider, or a local-only path of one, only into a local-only target, `licence_ledger.vendoring`). A plan with MISSING or SUSPECT entries or
    compiled-only classes is INCOMPLETE unless `allow_partial`; what was left out is reported. A
    target file or row that differs is a CONFLICT and nothing is written; identical ones are
    skipped. Dry run unless `apply`. Each copied file's SHA-256 is returned for PROVENANCE.md.
    """
    from .licence_ledger import vendoring

    base = {"schema_version": SCHEMA_VERSION, "mode": "VENDOR_COPY_PLAN", "requested": plan.get("requested"), "apply": apply}
    if plan.get("mode") != "VENDOR_PLAN" or plan.get("schema_version") != SCHEMA_VERSION:
        return {**base, "status": "REFUSED", "reason": "not a schema-1 vendor-plan (run `vendor-plan --json` and pass that file)"}
    provider = Path(plan["provider"])
    target = _mod_root(to_mod)
    info = _load_lenient_json_file(provider / "mod_info.json") if provider.is_dir() else None
    if not isinstance(info, dict):
        return {**base, "status": "STALE", "reason": f"the plan's provider {provider} is no longer a mod folder"}
    named = [match["table"] if (match := _CSV_ROW.match(entry["path"])) else entry["path"] for entry in plan.get("include", []) if entry["what"] != "jar-class"]
    if outside := sorted({*_outside(target, named), *_outside(provider, named)}):
        return {**base, "status": "REFUSED", "reason": f"the plan names a path outside the mod: {', '.join(outside[:3])}"}
    licence = vendoring(info.get("id"), info.get("name"), target, policy_path,
                        [entry["path"] for entry in plan.get("include", [])])
    if not licence["allowed"]:
        return {**base, "status": "REFUSED", "reason": licence["reason"]}
    # Looked up again: the target may have the entries by now, and a plan from before 106.3 never named them.
    core = Path(plan["vanilla_core"]) if plan.get("vanilla_core") else None
    if core is not None and not core.is_dir():
        return {**base, "status": "STALE", "reason": f"the plan was made against {core}, which is not there: styles and sounds cannot be looked up; run vendor-plan again"}
    shared, differ = shared_entries(provider, plan.get("include", []), core, target)
    missing = [item for item in plan.get("missing", []) if item not in plan.get("missing_shared", [])]
    left_out = ([f"MISSING {item}" for item in dict.fromkeys(missing + shared)]
                + [f"SUSPECT {entry['path']}" for entry in plan.get("suspects", [])]
                + [f"COMPILED ONLY {entry['path']}" for entry in plan.get("include", []) if entry["what"] == "jar-class"])
    if left_out and not allow_partial:
        return {**base, "status": "INCOMPLETE", "left_out": left_out,
                "reason": "resolve every MISSING and SUSPECT entry and find source for compiled-only classes, or pass --allow-partial to copy the rest"}

    rows_by_table: dict[str, Any] = {}
    conflicts: list[Any] = []
    files, stale, skipped = [], [], list[str]()
    for entry in plan.get("include", []):
        if entry["what"] == "file":
            source, destination = provider / entry["path"], target / entry["path"]
            if not source.is_file():
                stale.append(entry["path"])
            elif destination.is_file():
                (skipped if destination.read_bytes() == source.read_bytes() else conflicts).append(entry["path"])
            else:
                files.append(entry["path"])
        elif entry["what"] == "csv-row":
            match = _CSV_ROW.match(entry["path"])
            if match is None:
                stale.append(entry["path"])
                continue
            table, ident = match["table"], match["id"]
            source_rows = [row for row in _read_csv_rows_lenient(provider / table) or [] if (row.get("id") or "").strip() == ident]
            target_rows = [row for row in _read_csv_rows_lenient(target / table) or [] if (row.get("id") or "").strip() == ident]
            if not source_rows:
                stale.append(entry["path"])
            elif target_rows:
                same = all(any(all((t.get(k) or "") == (s.get(k) or "") for k in set(s) & set(t) if k) for t in target_rows) for s in source_rows)
                (skipped if same else conflicts).append(entry["path"])
            else:
                rows_by_table.setdefault(table, []).extend(source_rows)
    if stale:
        return {**base, "status": "STALE", "stale": stale, "reason": "the provider changed since the plan was made; run vendor-plan again"}
    if closed := next(filter(None, (open_quote_reason(target / table) for table in rows_by_table)), None):
        return {**base, "status": "REFUSED", "reason": closed}
    if conflicts:
        return {**base, "status": "CONFLICT", "conflicts": conflicts, "reason": f"{target} already has different content for these; nothing was written"}
    result = {**base, "status": "APPLIED" if apply else "PLANNED", "provider": str(provider), "to_mod": str(target),
              "files": files, "rows": {table: [row.get("id") for row in rows] for table, rows in rows_by_table.items()},
              "skipped_identical": skipped, "left_out": left_out, "shared_differ": differ,
              "must_stay_local_only": licence["must_stay_local_only"], "licence_note": licence["reason"],
              "provenance": [{"path": name, "sha256": _sha256(provider / name)} for name in files],
              "note": "Record the provenance (source path, licence status, SHA-256 per file) in the target's PROVENANCE.md, as every RevenantLib fold does."}
    if apply:
        from .explain_proofs import workspace_of_working, writable_ledger
        from .strip_plan import _record_vendored

        workspace = workspace_of_working(target)
        if workspace is not None and files:
            writable_ledger(workspace)  # a damaged COPIES.json stops the copy before anything is written
        dropped, new = {}, {name: (provider / name).read_bytes() for name in files}
        for table, rows in rows_by_table.items():
            header = list(next(iter(_read_csv_rows_lenient(provider / table) or [{}])).keys())
            new[table], lost = _with_rows(target / table, header, rows)
            if lost:
                dropped[table] = lost
        write_all(target, new, lambda: _record_vendored(target, [(name, provider / name) for name in files], "vendor-copy --plan"))
        if dropped:
            result["dropped_csv_columns"] = dropped
    return result
