"""Mod Atlas storage and build (ROADMAP item 67, phases 1-3): one SQLite index of what every mod defines, reads,
mutates and hooks, so mods can be judged against each other (`atlas_rules`, `atlas_report`). Plan: docs/MOD_ATLAS_PLAN.md.

Tables: mods(id, version, name, path, hash, folder), gone_mods (the rows a later build no longer found, `atlas_copies`),
unfinished (the start of a build that has not finished: it re-read mods, but their ids are not resolved), facts(mod, version, kind, id, action, file, line, evidence,
confidence) and literals (string literals in code that may name an id, resolved after every mod is read).
A mod is re-read only when its hash (relative path, size and mtime of its data, scripts and jars) changes. `SCHEMA_VERSION` is
the file's `user_version`: a file of an older layout is refused with "rebuild needed", and the next build brings it up to date.
"""
from __future__ import annotations

from ..source_paths import family_sources

import hashlib
import os
import re
import sqlite3
import time
from pathlib import Path

from .. import progress
from ..game_version import core_game_version
from ..mod_files import read_mod_info
from ..targets import TargetError, load_target, state_dir, target_core
from ..version_order import mod_version_key
from .atlas_census import declared_dependencies, extract_census
from .atlas_code import CALLS, extract_code
from .atlas_constants import resolve_game_constants, vanilla_constant_facts
from .atlas_copies import ARCHIVES, difference, mark_gone, norm, under
from .atlas_data import DATA_KINDS, Fact, extract_data_facts
from .atlas_class_names import vanilla_class_facts
from .atlas_registrations import vanilla_star_system_facts
from bridgeforge.scan.scan_classfile import _loaded_mod_jars, game_loaded_jars
from bridgeforge.scan.scanner import _load_lenient_json_file

VANILLA_ID = "vanilla"
VANILLA_BUILD_UNREAD = "build-unread"  # a core whose starfarer_obf.jar names no build (test fixtures, partial copies)
OLD_RIG_CORE = Path("In operation") / "_rig" / "starsector-core"
ORIGINAL_SUFFIX = "+original"
MAX_PREFIX_MATCHES = 40
MIN_PREFIX_LENGTH = 3
SCHEMA_VERSION = 3  # 2: gone_mods, and the marker and unreadable facts of 106.3. 3: unfinished, and runs keep [id, version] pairs
DEFAULT_DB = Path("reports") / "atlas.sqlite"
HASHED_SUFFIXES = {".csv", ".json", ".java", ".faction", ".jar", ".variant", ".skin", ".ship", ".wpn", ".proj", ".kt"}
NEVER_READ_DIRS = {".git", "__pycache__"}
SKIPPED_DIRS = {"graphics", "sounds", "native"}  # outside data/ only: data/scripts/graphics/A.java is a script like any other
# The other modules whose code decides what an indexed mod's facts are, beside this folder's own: a fix in one of them must
# re-read every mod too (106.3). `tests/test_atlas_freshness.py` finds what the extractors import and holds this list to it.
EXTRACTOR_SOURCES = ("game_csv.py", "game_version.py", "linkage.py", "mod_files.py", "zipsafe.py", "scan/scan_classfile.py",
                     "scan/scan_javatext.py", "scan/scan_json.py", "scan/scan_spec_files.py")
REFERENCE_KINDS = ("hull", "weapon", "wing", "hullmod", "system", "commodity", "industry", "condition",
                   "special_item", "submarket", "ability", "skill", "faction")
SCHEMA = """
CREATE TABLE IF NOT EXISTS mods (id TEXT, version TEXT, name TEXT, path TEXT, hash TEXT, folder TEXT, PRIMARY KEY (id, version));
CREATE TABLE IF NOT EXISTS gone_mods (id TEXT, version TEXT, since TEXT, PRIMARY KEY (id, version));
CREATE TABLE IF NOT EXISTS unfinished (since TEXT);
CREATE TABLE IF NOT EXISTS facts (mod TEXT, version TEXT, kind TEXT, id TEXT, action TEXT, file TEXT, line INTEGER, evidence TEXT, confidence TEXT);
CREATE TABLE IF NOT EXISTS literals (mod TEXT, version TEXT, file TEXT, line INTEGER, value TEXT, ctx TEXT);
CREATE TABLE IF NOT EXISTS census (mod TEXT, version TEXT, area TEXT, kind TEXT, symbol TEXT, count INTEGER, example TEXT);
CREATE TABLE IF NOT EXISTS census_deps (mod TEXT, version TEXT, dep_id TEXT, dep_name TEXT, dep_version TEXT);
CREATE INDEX IF NOT EXISTS census_by_symbol ON census (area, symbol);
CREATE INDEX IF NOT EXISTS census_by_mod ON census (mod, version);
CREATE INDEX IF NOT EXISTS facts_by_id ON facts (kind, id);
CREATE INDEX IF NOT EXISTS facts_by_mod ON facts (mod, version);
CREATE INDEX IF NOT EXISTS facts_unreadable ON facts (file) WHERE action = 'unreadable';
CREATE INDEX IF NOT EXISTS census_unreadable ON census (area, symbol) WHERE kind = 'unreadable';
CREATE INDEX IF NOT EXISTS literals_by_value ON literals (value);
CREATE INDEX IF NOT EXISTS literals_by_mod ON literals (mod, version);
"""


REBUILD = "rebuild needed, run `bridgeforge atlas build`"


class AtlasError(ValueError):
    """The atlas cannot answer. A ValueError, so that a command elsewhere that asks the atlas reports it instead of a traceback."""


def connect(db: Path, create: bool = False) -> sqlite3.Connection:
    """`create`: for a build. It brings the file to this layout and, in the same write, marks it unfinished; `_finish` clears that."""
    if not create and not db.is_file():
        raise AtlasError(f"no atlas at {db}; run `bridgeforge atlas build` first")
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        held = conn.execute("PRAGMA user_version").fetchone()[0]
        if held > SCHEMA_VERSION:
            raise AtlasError(f"{db} was built by a newer bridgeforge (layout {held}, this one knows {SCHEMA_VERSION})")
        if create:
            conn.executescript(f"BEGIN;{SCHEMA}INSERT INTO unfinished SELECT datetime('now') WHERE NOT EXISTS (SELECT 1 FROM unfinished);"
                               f"PRAGMA user_version = {SCHEMA_VERSION};COMMIT;")
        elif held < SCHEMA_VERSION:
            raise AtlasError(f"{db} has an older layout: {REBUILD}")
    except sqlite3.OperationalError as exc:
        conn.close()
        if exc.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise AtlasError(f"{db} cannot be opened ({exc})") from exc
        raise AtlasError(f"{db} is in use by another command, a build perhaps ({exc}); try again when that has finished") from exc
    except sqlite3.DatabaseError as exc:
        conn.close()
        raise AtlasError(f"{db} is not an atlas that can be read ({exc})") from exc
    except AtlasError:
        conn.close()
        raise
    return conn


# ---------------------------------------------------------------- discovery

def default_vanilla(base: Path, state: Path | None = None) -> tuple[Path | None, str]:
    """The core `atlas build` indexes as vanilla when no roots are given, and a note saying where it came from (104.11).

    The current target (`target.json` in `state`, default `<base>/bridgeforge-state`; the CLI passes the folder `@target`
    reads unless --base is given). The old rig's core is used
    only when no target is set: it reported 0.98a-RC8 on 2026-12-20 while the target was 0.98.5a-RC10. A target that is set
    but unreadable, or whose core is gone or not a game core, is an AtlasError rather than a quiet fall back to RC8."""
    state = state or state_dir(base)
    try:
        target = load_target(state)
        core = target_core(state) if target else None
    except TargetError as exc:
        raise AtlasError(f"{exc} (atlas build takes vanilla from the target; name the roots to index instead)") from exc
    if core is not None:
        if not _is_vanilla(core):
            raise AtlasError(f"the target core {core} is not a starsector-core folder with data/config/settings.json; "
                             "name the roots to index instead")
        return core, f"vanilla from the target core {core} ({state / 'target.json'})"
    rig = base / OLD_RIG_CORE
    if not rig.is_dir():
        return None, f"no target set ({state / 'target.json'} missing) and no {rig}: no vanilla indexed"
    return rig, f"no target set ({state / 'target.json'} missing): vanilla from the old rig core {rig}"


def default_roots(base: Path, vanilla: Path | None = None) -> list[Path]:
    """`vanilla` (see `default_vanilla`) first, so no other full core under the roots is taken for it; then Done/, every
    workspace's working/ and the old rig's mods."""
    roots = ([vanilla] if vanilla else []) + [base / "Done"]
    roots += sorted(base.glob("In operation/*/working"))
    roots += [base / "In operation" / "_rig" / "mods"]
    return [root for root in roots if root.is_dir()]


def original_roots(base: Path) -> list[Path]:
    """`In operation/*/original` folders (67c): each holds the untouched mod, usually one folder down."""
    return sorted(root for root in base.glob("In operation/*/original") if root.is_dir())


def _is_vanilla(path: Path) -> bool:
    """A game core: `data/config/settings.json` too, so a partial copy named starsector-core (`Done/DDSCache/starsector-core`,
    missions only, 94.G5 slice 2) is neither taken for vanilla nor lets the real core, listed later, be dropped as a duplicate."""
    return path.name.lower() == "starsector-core" and (path / "data" / "config" / "settings.json").is_file() \
        and not (path / "mod_info.json").is_file()


def discover_mods(root: Path, depth: int = 2, unreadable: list[tuple[Path, str]] | None = None) -> list[Path]:
    """The mod folders at or under `root` (a folder holding mod_info.json), looking at most `depth` levels down.

    With `unreadable`, a folder that cannot be listed is appended to it as (folder, reason) and the walk goes on; without it
    the OSError propagates, as before (104.11: one workspace's working/ denying a listing aborted the whole atlas build)."""
    if _is_vanilla(root) or (root / "mod_info.json").is_file():
        return [root]
    if depth <= 0 or not root.is_dir():
        return []
    try:
        children = sorted(root.iterdir())
    except OSError as exc:
        if unreadable is None:
            raise
        unreadable.append((root, _reason(exc)))
        return []
    found: list[Path] = []
    for child in children:
        if child.is_dir() and not child.name.startswith("_" if root.name == ARCHIVES else ".") and not child.name.startswith("."):
            found.extend(discover_mods(child, depth - 1, unreadable))
    return found


def _reason(exc: OSError) -> str:
    return f"{type(exc).__name__}: {exc.strerror or exc}"


def _version_text(value: object) -> str:
    if isinstance(value, dict):
        return ".".join(str(value.get(key, "")) for key in ("major", "minor", "patch") if value.get(key, "") != "")
    return str(value) if value not in (None, "") else "0"


def mod_identity(path: Path) -> tuple[str, str, str] | None:
    if _is_vanilla(path):  # the build the core's own jar reports; was always "RC8" before 104.11
        return VANILLA_ID, core_game_version(path) or VANILLA_BUILD_UNREAD, "Starsector (vanilla)"
    info = _load_lenient_json_file(path / "mod_info.json")
    if not isinstance(info, dict) or not isinstance(info.get("id"), str) or not info["id"]:
        return None
    return info["id"], _version_text(info.get("version")), str(info.get("name") or info["id"])


def _extractor_digest() -> str:
    """The atlas modules' own source: a changed extractor must re-read every mod. 2026-10-11: after 67a-f the build reported
    all 349 mods unchanged and kept the old class-level facts."""
    digest, package = hashlib.sha1(str(SCHEMA_VERSION).encode()), Path(__file__).parent.parent
    others = [package / name for name in EXTRACTOR_SOURCES if (package / name).is_file()]
    for module in [*family_sources(package, "atlas"), *others]:
        digest.update(module.read_bytes())
    return digest.hexdigest()


def _raise(exc: OSError) -> None:
    raise exc


def _hashed_files(path: Path):
    """The files `mod_hash` covers. Raises OSError for a folder under `path` that cannot be listed (104.11)."""
    walked = set()
    for current, dirs, files in os.walk(path, onerror=_raise):
        in_data = Path(current).relative_to(path).as_posix().split("/")[0].lower() == "data"
        dirs[:] = sorted(d for d in dirs if d.lower() not in NEVER_READ_DIRS and (in_data or d.lower() not in SKIPPED_DIRS))
        found = [Path(current) / name for name in sorted(files) if Path(name).suffix.lower() in HASHED_SUFFIXES]
        walked.update(found)
        yield from found
    if not _is_vanilla(path):  # a jar the mod loads from native/ or another skipped folder is read all the same
        yield from (jar for jar in game_loaded_jars(path) if jar not in walked)


def mod_hash(path: Path) -> str:
    """Raises OSError for a folder or file under `path` that cannot be read (104.11): a hash that silently left it out would
    change, re-read the mod and replace its facts with a partial set. A file gone since the listing is left out."""
    digest = hashlib.sha1(_extractor_digest().encode())
    for full in _hashed_files(path):
        try:
            stat = full.stat()
        except FileNotFoundError:
            continue
        digest.update(f"{full.relative_to(path).as_posix()}|{stat.st_size}|{stat.st_mtime_ns}\n".encode("utf-8", "replace"))
    return digest.hexdigest()


def check_readable(path: Path) -> None:
    """Open every file `mod_hash` covers, so a file that can be listed but not read raises OSError before a changed mod's
    facts are replaced: the extractors read such a file as empty (`_load_lenient_json_file` returns None on OSError)."""
    for full in _hashed_files(path):
        try:
            with open(full, "rb"):
                pass
        except FileNotFoundError:
            continue


def version_key(version: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", version)), version


# ---------------------------------------------------------------- build

def _store(conn: sqlite3.Connection, ident: tuple[str, str, str], path: Path, digest: str, facts: list[Fact],
           literals: list[tuple[str, int, str, str]], census: tuple | None = None) -> None:
    mod_id, version, name = ident
    # One vanilla at a time (104.11): its version is now the core's build, and readers match facts on mod = 'vanilla'
    # alone, so an RC8 row left beside an RC10 one would mix both cores' facts.
    which, key = ("", (mod_id,)) if mod_id == VANILLA_ID else (" AND version = ?", (mod_id, version))
    with conn:
        for table in ("facts", "literals", "census", "census_deps"):
            conn.execute(f"DELETE FROM {table} WHERE mod = ?{which}", key)
        conn.execute(f"DELETE FROM mods WHERE id = ?{which}", key)
        conn.execute(f"DELETE FROM gone_mods WHERE id = ?{which}", key)
        conn.execute("INSERT INTO mods VALUES (?, ?, ?, ?, ?, ?)", (mod_id, version, name, str(path), digest, path.name))
        conn.executemany("INSERT INTO facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [(mod_id, version, *fact) for fact in facts])
        conn.executemany("INSERT INTO literals VALUES (?, ?, ?, ?, ?, ?)", [(mod_id, version, *item) for item in literals])
        rows, deps = census or ([], [])
        conn.executemany("INSERT INTO census VALUES (?, ?, ?, ?, ?, ?, ?)", [(mod_id, version, *row) for row in rows])
        conn.executemany("INSERT INTO census_deps VALUES (?, ?, ?, ?, ?)", [(mod_id, version, *dep) for dep in deps])


def index_mod(path: Path, jars: list[Path] | None = None) -> tuple[list[Fact], list[tuple[str, int, str, str]]]:
    """`jars`: the jars to read (default: every jar the checks read, listed in mod_info.json or not)."""
    facts = extract_data_facts(path)
    if _is_vanilla(path):  # vanilla's code is not indexed, but its star systems (94.G5) and class names (slice 3) are
        return facts + vanilla_star_system_facts(path) + vanilla_class_facts(path) + vanilla_constant_facts(path), []
    code = extract_code(path, jars=jars)
    unlisted = [] if jars is None else [jar.relative_to(path).as_posix() for jar in _loaded_mod_jars(path) if jar not in jars]
    facts += [Fact("jar", rel, "not-loaded", rel, 0, "mod_info.json does not list it, so the game does not load it (RC8-99); not read", "SAFE")
              for rel in unlisted]
    return facts + code.facts, code.literals


def _method_kinds() -> dict[str, dict[str, set[str]]]:
    table: dict[str, dict[str, set[str]]] = {}
    for method, (kind, action) in CALLS.items():
        table.setdefault(kind, {}).setdefault(action, set()).add(method)
    return table


NOT_GONE = "NOT EXISTS (SELECT 1 FROM gone_mods g WHERE g.id = facts.mod AND g.version = facts.version)"


def resolve_references(conn: sqlite3.Connection) -> int:
    """Recompute the facts that depend on other mods: `overrides` (same id as vanilla) and literal-based
    `references`/`reads`/`mutates` (a string constant in code equal to a known id). Returns the literal facts written."""
    resolve_game_constants(conn)
    kinds = ",".join(f"'{kind}'" for kind in sorted(DATA_KINDS))
    with conn:
        conn.execute("DELETE FROM facts WHERE evidence LIKE 'literal:%' OR evidence LIKE 'prefix-resolved:%'")
        conn.execute("UPDATE facts SET action = 'defines' WHERE action = 'overrides'")
        conn.execute(
            f"UPDATE facts SET action = 'overrides' WHERE action = 'defines' AND mod != ? AND kind IN ({kinds}) AND EXISTS ("
            "SELECT 1 FROM facts v WHERE v.mod = ? AND v.action = 'defines' AND v.kind = facts.kind AND v.id = facts.id)",
            (VANILLA_ID, VANILLA_ID))
    known: dict[str, set[str]] = {}
    for row in conn.execute("SELECT DISTINCT kind, id FROM facts WHERE action IN ('defines', 'overrides', 'patches') "
                            f"AND version NOT LIKE '%{ORIGINAL_SUFFIX}' AND {NOT_GONE} AND kind IN ({','.join(repr(k) for k in REFERENCE_KINDS)})"):
        known.setdefault(row["id"], set()).add(row["kind"])
    own = {(r["mod"], r["version"], r["kind"], r["id"]) for r in conn.execute(
        "SELECT mod, version, kind, id FROM facts WHERE action IN ('defines', 'overrides', 'patches')")}
    direct = {(r["mod"], r["version"], r["file"], r["kind"], r["id"]) for r in conn.execute(
        "SELECT mod, version, file, kind, id FROM facts WHERE action IN ('reads', 'mutates') AND evidence LIKE 'method=%'")}
    methods = _method_kinds()
    out = []
    for row in conn.execute("SELECT mod, version, file, line, value, ctx FROM literals"):
        for kind in known.get(row["value"], ()):
            if (row["mod"], row["version"], kind, row["value"]) in own or (row["mod"], row["version"], row["file"], kind, row["value"]) in direct:
                continue
            out += _literal_facts(row, kind, methods.get(kind, {}), set(filter(None, row["ctx"].split(","))))
    out += _prefix_facts(conn, known)
    with conn:
        conn.executemany("INSERT INTO facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", out)
    return len(out)


def _prefix_facts(conn: sqlite3.Connection, known: dict[str, set[str]]) -> list[tuple]:
    """67f: `getIndustry("aotd_" + x)` resolves to the known ids that start with the literal prefix (REVIEW, not guessed
    beyond that set); the `<dynamic>` fact itself stays UNKNOWN and keeps the prefix for `atlas show`."""
    out: list[tuple] = []
    for row in conn.execute("SELECT mod, version, kind, action, file, line, evidence FROM facts "
                            "WHERE id = '<dynamic>' AND evidence LIKE '%prefix=%'"):
        found = re.search(r"method=(\w+).*?prefix=(\S+)", row["evidence"])
        if not found or len(found.group(2)) < MIN_PREFIX_LENGTH:
            continue
        method, prefix = found.groups()
        ids = sorted(ident for ident, kinds in known.items() if row["kind"] in kinds and ident.startswith(prefix))
        out += [(row["mod"], row["version"], row["kind"], ident, row["action"], row["file"], row["line"],
                 f"prefix-resolved: method={method} prefix={prefix} + a variable may name this id"
                 f"{' (first %d of %d)' % (MAX_PREFIX_MATCHES, len(ids)) if len(ids) > MAX_PREFIX_MATCHES else ''}", "REVIEW")
                for ident in ids[:MAX_PREFIX_MATCHES]]
    return out


def _literal_facts(row: sqlite3.Row, kind: str, by_action: dict[str, set[str]], ctx: set[str]) -> list[tuple]:
    base = (row["mod"], row["version"], kind, row["value"])
    mutating, reading = sorted(ctx & by_action.get("mutates", set())), sorted(ctx & by_action.get("reads", set()))
    # ctx is only set for a class whose bytecode could not be scanned (atlas_jar): the weak guess is UNKNOWN, never REVIEW
    if mutating:
        return [(*base, "mutates", row["file"], row["line"], f"literal: class-level co-occurrence with {m} (bytecode not scanned)", "UNKNOWN") for m in mutating]
    if reading:
        return [(*base, "reads", row["file"], row["line"], f"literal: class-level co-occurrence with {reading[0]} (bytecode not scanned)", "UNKNOWN")]
    return [(*base, "references", row["file"], row["line"], "literal: string constant equal to a known id", "REVIEW")]


def build_atlas(roots: list[Path], db: Path, quiet: bool = False, originals: list[Path] | None = None,
                covered: list[Path] | None = None) -> dict:
    """Index every mod under `roots`; each mod under `originals` (67c) is indexed too, as version `<v>+original`.

    A folder that cannot be read is not indexed and does not stop the build (104.11): it gets its own progress line, is
    counted in `unreadable` and listed in `unreadable_folders` with the atlas rows it still holds. Nothing is pruned, so a
    mod indexed before keeps its earlier facts until a later build can read it again. A mod that is no longer where the atlas
    found it, under a root of this build or a folder in `covered` (what the roots were chosen from), is marked as gone, listed in
    `gone_mods` and no longer answered from (106.3)."""
    started = time.monotonic()
    folders = _discover_all(roots, False) + _discover_all(originals or [], True)
    conn = connect(db, create=True)
    header = {"atlas": SCHEMA_VERSION, "roots": [str(root) for root in roots],
              "mods": [str(f) + (" (original)" if original else "") + (" (unreadable)" if error else "")
                       for f, original, error in folders]}
    stats: dict = {"mods": 0, "indexed": 0, "unchanged": 0, "duplicates": 0, "skipped": 0, "unreadable": 0, "facts": 0,
             "vanilla": None, "gone": 0, "differing_copies": []}
    unreadable: list[dict] = []
    seen: dict[tuple[str, str], tuple[str, Path]] = {}
    with progress.Checkpoint(db.with_suffix(".partial.jsonl"), header) as checkpoint:
        for number, item in enumerate(folders, 1):
            _build_one(conn, checkpoint, item, number, len(folders), seen, stats, quiet, unreadable)
        gone = mark_gone(conn, [*roots, *(originals or []), *(covered or [])], {(mod, held[0]) for (mod, _v), held in seen.items()},
                         [Path(entry["path"]) for entry in unreadable], _holds)
        literal_facts = resolve_references(conn)
        stats["facts"] = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        stats["literal_facts"] = literal_facts
        with conn:  # only now is an id read from a mod resolved against all of them
            conn.execute("DELETE FROM unfinished")
    checkpoint.finish()
    conn.close()
    stats.update(gone=len(gone), gone_mods=gone)
    stats.update(seconds=round(time.monotonic() - started, 1), db=str(db), unreadable_folders=unreadable)
    return stats


def _discover_all(roots: list[Path], original: bool) -> list[tuple[Path, bool, str | None]]:
    """(folder, original, reason) per mod folder, and per folder that could not be listed (reason set)."""
    items: list[tuple[Path, bool, str | None]] = []
    for root in roots:
        unread: list[tuple[Path, str]] = []
        items += [(folder, original, None) for folder in discover_mods(root, unreadable=unread)]
        items += [(folder, original, reason) for folder, reason in unread]
    return items


def _kept_rows(conn, folder: Path) -> list[str]:
    """The atlas rows indexed from `folder` or below it by an earlier build: they stay, as nothing is pruned."""
    here = norm(folder)
    return sorted(f"{row['id']} {row['version']}" for row in conn.execute("SELECT id, version, path FROM mods") if under(norm(row["path"]), here))


def _holds(folder: Path, mod_id: str, version: str) -> bool:
    """Whether `folder` still holds this version of this mod, as far as can be told: a mod_info.json that is there and cannot be read
    does not show that the mod is gone. A vanilla row always counts as held: only another core replaces it."""
    if mod_id == VANILLA_ID:
        return True
    try:
        os.stat(folder / "mod_info.json")
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    ident = mod_identity(folder)
    return ident is None or ident[:2] == (mod_id, version.removesuffix(ORIGINAL_SUFFIX))


def _duplicate(kept: Path, folder: Path, name: str, stats: dict) -> str:
    """The progress detail for a second copy of a version already indexed from `kept`, which stays the one indexed."""
    stats["duplicates"] += 1
    try:
        what = difference(list(_hashed_files(kept)), list(_hashed_files(folder)), kept, folder)
    except OSError as exc:
        what = f"one of them cannot be read ({_reason(exc)})"
    if what is None:
        return f"duplicate copy at {folder} ignored"
    stats["differing_copies"].append({"mod": name, "indexed": str(kept), "ignored": str(folder), "difference": what})
    return f"duplicate copy at {folder} ignored, but it DIFFERS from the indexed one at {kept}: {what}"


def _unreadable(conn, folder: Path, reason: str, stats: dict, unreadable: list[dict]) -> str:
    kept = _kept_rows(conn, folder)
    stats["unreadable"] += 1
    unreadable.append({"path": str(folder), "reason": reason, "kept": kept})
    return f"UNREADABLE, not indexed ({reason}); " + (f"earlier facts kept: {', '.join(kept)}" if kept else "not in the atlas")


def _unread_info(conn, folder: Path) -> str | None:
    """Why the mod_info.json of a folder that gave no mod id cannot be read, or None when it is not there or simply has no id. One that
    is damaged counts only where a mod was indexed before: elsewhere the folder is skipped, as ever."""
    try:
        with open(folder / "mod_info.json", "rb"):
            pass
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        return _reason(exc)
    return "mod_info.json is not readable JSON" if _kept_rows(conn, folder) and read_mod_info(folder) is None else None


def _build_one(conn, checkpoint, item: tuple[Path, bool, str | None], number: int, total: int, seen: dict, stats: dict,
               quiet: bool, unreadable: list[dict]) -> None:
    folder, original, reason = item

    def say(name: str, detail: str, seconds: float | None) -> None:
        if not quiet:
            progress.report(number, total, name, detail, seconds)

    if reason is not None:
        say(str(folder), _unreadable(conn, folder, reason, stats, unreadable), 0.0)
        return
    ident = mod_identity(folder)
    unread = _unread_info(conn, folder) if ident is None else None
    if unread:
        say(str(folder), _unreadable(conn, folder, unread, stats, unreadable), 0.0)
        return
    if ident is None:
        stats["skipped"] += 1
        say(folder.name, "skipped: mod_info.json has no id", 0.0)
        return
    if original and ident[0] == VANILLA_ID:  # stored as vanilla, it would replace the real vanilla's rows
        stats["skipped"] += 1
        say(str(folder), "skipped: a game core under an original/ folder is not indexed", 0.0)
        return
    if original:
        ident = (ident[0], ident[1] + ORIGINAL_SUFFIX, ident[2])
    key = (VANILLA_ID, "") if ident[0] == VANILLA_ID else ident[:2]  # one vanilla, whatever build a second core reports
    if key in seen:
        name = f"{ident[0]} {ident[1]}"
        say(name, _duplicate(seen[key][1], folder, name, stats), 0.0)
        return
    began, label = time.monotonic(), f"{ident[2]} {ident[1]}"
    try:
        digest, detail = _index_one(conn, checkpoint, folder, ident, stats)
    except OSError as exc:  # not added to `seen`: a readable copy of the same mod later in the run is still indexed
        say(str(folder), _unreadable(conn, folder, _reason(exc), stats, unreadable), 0.0)
        return
    seen[key] = (ident[1], folder)
    stats["mods"] += 1
    if ident[0] == VANILLA_ID:
        stats["vanilla"] = f"{folder} ({ident[1]})"
    if detail is None:  # unchanged
        previous = checkpoint.get(f"{ident[0]}@{ident[1]}")
        say(label, "unchanged", None if previous and previous.get("hash") == digest else time.monotonic() - began)
        return
    say(label, detail, time.monotonic() - began)


def _index_one(conn, checkpoint, folder: Path, ident: tuple[str, str, str], stats: dict) -> tuple[str, str | None]:
    """Read one mod into the atlas: its hash, and None when that is unchanged, else the progress detail. Raises OSError,
    before anything is stored, when part of the mod cannot be read."""
    digest = mod_hash(folder)
    row = conn.execute("SELECT hash FROM mods WHERE id = ? AND version = ?", (ident[0], ident[1])).fetchone()
    if row and row["hash"] == digest:
        stats["unchanged"] += 1
        with conn:  # the files are the same, but the folder may have moved, and `gene collisions` reads the hosts' files there
            conn.execute("UPDATE mods SET path = ?, folder = ? WHERE id = ? AND version = ?", (str(folder), folder.name, *ident[:2]))
        return digest, None
    check_readable(folder)
    facts, literals = index_mod(folder, None if ident[0] == VANILLA_ID else game_loaded_jars(folder))
    census = None if ident[0] == VANILLA_ID else (extract_census(folder), declared_dependencies(folder))
    _store(conn, ident, folder, digest, facts, literals, census)
    checkpoint.add(f"{ident[0]}@{ident[1]}", {"hash": digest, "facts": len(facts)})
    stats["indexed"] += 1
    return digest, f"{len(facts)} fact(s), {len(literals)} literal(s)"


# ---------------------------------------------------------------- lookup

def latest_mods(conn: sqlite3.Connection) -> list[dict]:
    """One row per mod id: the highest indexed version among those the last builds did not find gone."""
    best: dict[str, dict] = {}

    def rank(version: str) -> tuple:
        # An indexed original never beats the working copy; the shared order leaves out `+bf.N`, which the second key adds.
        return not version.endswith(ORIGINAL_SUFFIX), mod_version_key(version), version_key(version)

    if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:  # opened without `connect` (`gene collisions`, read-only)
        raise AtlasError(f"the atlas has an older layout: {REBUILD}")
    gone = {tuple(row) for row in conn.execute("SELECT id, version FROM gone_mods")}
    for row in conn.execute("SELECT id, version, name, path, folder FROM mods"):
        mod = dict(row)
        if (mod["id"], mod["version"]) in gone:
            continue
        if mod["id"] not in best or rank(mod["version"]) > rank(best[mod["id"]]["version"]):
            best[mod["id"]] = mod
    return sorted(best.values(), key=lambda m: m["id"])


def _acronym(text: str) -> str:
    return "".join(word[0] for word in re.findall(r"[A-Za-z0-9]+", text.replace("'", ""))).lower()


def match_mods(mods: list[dict], query: str) -> list[dict]:
    """Mods named by `query`: exact id, then exact name or folder, then acronym of the name (DNEEP), then substring."""
    needle = query.strip().lower()
    tiers = (
        lambda m: m["id"].lower() == needle,
        lambda m: needle in (m["name"].lower(), m["folder"].lower()),
        lambda m: needle == _acronym(m["name"]) or needle == _acronym(m["folder"]),
        lambda m: needle in m["id"].lower() or needle in m["name"].lower() or needle in m["folder"].lower(),
    )
    for tier in tiers:
        hits = [m for m in mods if tier(m)]
        if hits:
            return hits
    return []


def _gone_text(conn: sqlite3.Connection, query: str) -> str:
    rows = [dict(row) for row in conn.execute("SELECT mods.*, gone_mods.since FROM mods JOIN gone_mods USING (id, version)")]
    hits = match_mods(rows, query)
    return "; indexed before, but gone since: " + ", ".join(f"{m['id']} {m['version']} ({m['path']}, {m['since']})" for m in hits) if hits else ""


def resolve_mods(conn: sqlite3.Connection, queries: list[str]) -> list[dict]:
    mods, chosen = latest_mods(conn), []
    for query in queries:
        hits = match_mods(mods, query)
        if not hits:
            raise AtlasError(f"no indexed mod matches {query!r}{_gone_text(conn, query)}")
        for hit in hits:
            if hit not in chosen:
                chosen.append(hit)
    return chosen


GROUPS = {"aotd": ("aotd", ("ashes of the domain", "aotd"))}


def group_mods(conn: sqlite3.Connection, group: str) -> list[dict]:
    """Every indexed mod of a family treated as one set (`aotd`: id starts with aotd, or name says Ashes of the Domain)."""
    prefix, names = GROUPS.get(group.lower(), (group.lower(), (group.lower(),)))
    return [m for m in latest_mods(conn)
            if m["id"].lower().startswith(prefix) or any(n in m["name"].lower() for n in names)]


