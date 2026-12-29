from __future__ import annotations

from bridgeforge.safeio import safe_rmtree

import json
import re
import shutil
from pathlib import Path

from bridgeforge.boot_test import _is_link
from bridgeforge.build_tag import _find_mod_info
from bridgeforge.campaign_layout import mod_body_types, survey_systems
from bridgeforge.probe.class_sweep import class_sweep
from bridgeforge.probe.code_loadouts import code_loadouts
from bridgeforge.probe.probe_expectations import bounty_ids, bounty_required_mods, entity_checks, gene_checks
from bridgeforge.probe.probe_mod_build import RELEASE_RELATIVE
from bridgeforge.probe.probe_sections import ship_sections, variant_index
from bridgeforge.game_csv import game_rows  # a row whose first character is `#` does not exist for the game (RC8-47)
from bridgeforge.scan.scan_spec_files import spec_files
from bridgeforge.scan.scanner import _hull_hints, _load_lenient_json_file, _wing_ids_set

DEFAULT_CAMPAIGN_INTERVAL_DAYS = 5.0
DEFAULT_COMBAT_SECONDS = 60.0
DEFAULT_COMBAT_CAP_PER_SIDE = 30  # owner 2026-10-05 (was 12)

# On-disk names under <runtime_dir>/saves/common/. Starsector's SettingsAPI common-file methods
# APPEND ".data" to the name the mod asks for: the probe's Java side reads "bf_probe_rig" and the
# game looks for "bf_probe_rig.data" (every other mod's common file there ends in .data too, and the
# probe's own writeTextFileToCommon("bf_probe_report") produced bf_probe_report.data). Writing the
# bare names left the probe switched off on its first live run (live bug PRB-COMMON-01).
COMMON_FILE_SUFFIX = ".data"
RIG_MARKER_FILE = "bf_probe_rig" + COMMON_FILE_SUFFIX
CONFIG_FILE = "bf_probe_config" + COMMON_FILE_SUFFIX
# roadmap P3c-1: the rig-editable profile, read by Java's ProbeFiles.PROFILE ("bf_probe_profile").
PROFILE_FILE = "bf_probe_profile" + COMMON_FILE_SUFFIX
PROBE_MOD_ID = "bridgeforge_probe"

# Bundled profiles live under bridgeforge/probe_profiles/<name>.txt (roadmap P3c-1).
PROFILE_DIR = Path(__file__).resolve().parent.parent / "probe_profiles"

PROFILE_APPLY_MODES = frozenset({"once-per-save", "every-load"})
DEFAULT_PROFILE_APPLY = "once-per-save"

# Mirrors com.fs.starfarer.api.campaign.RepLevel's enum constants exactly (roadmap P3b-C), so a
# --setup rep:<faction>=<value> spec that validates here is guaranteed parseable in-game by
# probe-mod's ProbeSetup.applyRep (which tries RepLevel.valueOf(...) first, then a float).
REP_LEVELS = frozenset(
    {
        "VENGEFUL", "HOSTILE", "INHOSPITABLE", "SUSPICIOUS", "NEUTRAL",
        "FAVORABLE", "WELCOMING", "FRIENDLY", "COOPERATIVE",
    }
)

# roadmap P3b-C probe setup specs. Each pattern is deliberately the same shape ProbeSetup.java's
# applyOne(...) switches on (see probe-mod/src/com/bridgeforge/probe/ProbeSetup.java), so a spec
# that validates here is guaranteed to be something the in-game applier can parse.
_SETUP_PATTERNS = {
    "rep": re.compile(r"^rep:(?P<faction>[A-Za-z0-9_]+)=(?P<value>.+)$"),
    "credits": re.compile(r"^credits:(?P<amount>-?\d+(?:\.\d+)?)$"),
    "ship": re.compile(r"^ship:(?P<variant>[A-Za-z0-9_\-]+)(?::(?P<count>\d+))?$"),
    "spawn-fleet": re.compile(r"^spawn-fleet:(?P<faction>[A-Za-z0-9_]+):(?P<fp>\d+(?:\.\d+)?)$"),
    "jump": re.compile(r"^jump:(?P<system>.+)$"),
    # Probe 0.2.25: replace industry <from> with <to> on up to <count> markets, optionally only those with a condition id
    # starting <prefix> (DNEEP food through Ashes of the Domain's farms, 2026-10-11).
    "swap-industry": re.compile(r"^swap-industry:(?P<from>[A-Za-z0-9_]+):(?P<to>[A-Za-z0-9_]+):(?P<count>\d+)(?::(?P<prefix>[A-Za-z0-9_]+))?$"),
}

# Probe 0.2.25 supply expectation: "<commodity>@<industry>", FAIL in-game unless that industry supplies the commodity somewhere.
EXPECT_SUPPLY_PATTERN = re.compile(r"^[A-Za-z0-9_]+@[A-Za-z0-9_]+$")


def parse_expect_supply(specs: list[str] | None) -> list[str]:
    """Validate --expect-supply specs (commodity@industry), keeping order."""
    found = []
    for spec in specs or []:
        spec = spec.strip()
        if not EXPECT_SUPPLY_PATTERN.match(spec):
            raise ProbeConfigError(f"--expect-supply {spec!r}: expected <commodity>@<industry>.")
        found.append(spec)
    return found


class ProbeConfigError(ValueError):
    """Raised when a probe config cannot be built or installed."""


def validate_setup_spec(spec: str) -> str:
    """Validate one --setup spec string; raise ProbeConfigError with a precise reason if malformed.

    Supported kinds (roadmap P3b-C): rep:<faction>=<RepLevel-or-number>, credits:<N>,
    ship:<variant_id>[:<count>], spawn-fleet:<faction>:<fleet_points>, jump:<star_system_name>.
    Never touches a rig; this is pure string validation, reused by both build_probe_config and the
    CLI before anything is written.
    """
    spec = spec.strip()
    kind = spec.split(":", 1)[0] if ":" in spec else spec
    pattern = _SETUP_PATTERNS.get(kind)
    if pattern is None:
        raise ProbeConfigError(
            f"Unrecognized --setup kind in {spec!r}; expected one of "
            "rep:/credits:/ship:/spawn-fleet:/jump:/swap-industry:."
        )
    match = pattern.match(spec)
    if not match:
        raise ProbeConfigError(f"Malformed --setup spec {spec!r} for kind {kind!r}.")
    if kind == "rep":
        value = match.group("value").strip()
        if value.upper() not in REP_LEVELS:
            try:
                float(value)
            except ValueError:
                raise ProbeConfigError(
                    f"--setup {spec!r}: rep value must be a RepLevel name "
                    f"({sorted(REP_LEVELS)}) or a number."
                ) from None
    return spec


def parse_setups(specs: list[str] | None) -> list[str]:
    """Validate every --setup spec, preserving caller order (repeats are allowed as given)."""
    return [validate_setup_spec(spec) for spec in (specs or [])]


# roadmap P3c-1 profile grammar. Each pattern below produces exactly one --setup spec string,
# which is then re-validated through validate_setup_spec -- one validation path, shared with
# --setup and with the Java-side parser this mirrors (probe-mod/src/.../ProbeProfile.java).
_PROFILE_APPLY_RE = re.compile(r"^apply\s*=\s*(?P<mode>\S+)$", re.IGNORECASE)
_PROFILE_REP_RE = re.compile(r"^rep\s+(?P<faction>\S+)\s*=\s*(?P<value>.+)$", re.IGNORECASE)
_PROFILE_CREDITS_RE = re.compile(r"^credits\s*=\s*(?P<amount>-?\d+(?:\.\d+)?)$", re.IGNORECASE)
_PROFILE_SHIP_RE = re.compile(r"^ship\s+(?P<variant>\S+?)(?:\s+x(?P<count>\d+))?$", re.IGNORECASE)
_PROFILE_SPAWN_RE = re.compile(r"^spawn\s+(?P<faction>\S+)\s+(?P<fp>\S+)$", re.IGNORECASE)
_PROFILE_JUMP_RE = re.compile(r"^jump\s+(?P<system>.+)$", re.IGNORECASE)


def _strip_inline_comment(line: str) -> str:
    """Drop everything from the first '#' onward, then trim whitespace ('#' always starts a
    comment; no profile line form ever needs a literal '#' in a faction/variant/system token)."""
    hash_index = line.find("#")
    if hash_index >= 0:
        line = line[:hash_index]
    return line.strip()


def _profile_body_to_spec(source: str, line_no: int, body: str) -> str:
    """Translate one comment-stripped, non-'apply' profile line into a --setup spec string."""
    match = _PROFILE_REP_RE.match(body)
    if match:
        return f"rep:{match.group('faction')}={match.group('value').strip()}"
    match = _PROFILE_CREDITS_RE.match(body)
    if match:
        return f"credits:{match.group('amount')}"
    match = _PROFILE_SHIP_RE.match(body)
    if match:
        count = match.group("count")
        return f"ship:{match.group('variant')}:{count}" if count else f"ship:{match.group('variant')}"
    match = _PROFILE_SPAWN_RE.match(body)
    if match:
        return f"spawn-fleet:{match.group('faction')}:{match.group('fp')}"
    match = _PROFILE_JUMP_RE.match(body)
    if match:
        return f"jump:{match.group('system').strip()}"
    raise ProbeConfigError(
        f"{source}:{line_no}: Unrecognized profile line {body!r}; expected 'apply = ...', "
        "'rep F = L', 'credits = N', 'ship V [xN]', 'spawn F FP', or 'jump S'."
    )


def parse_profile(text: str, *, source: str = "<profile>") -> dict[str, object]:
    """Parse a Notepad-editable probe profile (roadmap P3c-1) into {apply, setups, disabled}.

    Grammar, one instruction per line (case-insensitive keywords, extra spaces tolerated):
      apply = once-per-save | every-load
      rep <faction> = <RepLevel-or-number>
      credits = <N>
      ship <variant> [xN]
      spawn <faction> <fleet_points>
      jump <star_system_name>
    '#' starts a comment anywhere on the line (inline comments included); blank/comment-only
    lines are ignored. A leading '-' (before any comment is stripped) disables the line: it is
    still parsed and validated, but its spec goes into `disabled` instead of `setups`.

    Every constructed spec is re-validated through validate_setup_spec, so a profile line that
    parses here is guaranteed to be something ProbeSetup.applyOne (Java) can also apply -- the
    same one-validation-path guarantee --setup already has. Raises ProbeConfigError with
    'source:line_no: reason' for anything malformed.
    """
    apply_mode = DEFAULT_PROFILE_APPLY
    setups: list[str] = []
    disabled: list[str] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line
        stripped_leading = line.lstrip()
        line_disabled = stripped_leading.startswith("-")
        if line_disabled:
            leading_ws = line[: len(line) - len(stripped_leading)]
            line = leading_ws + stripped_leading[1:]
        body = _strip_inline_comment(line)
        if not body:
            continue
        apply_match = _PROFILE_APPLY_RE.match(body)
        if apply_match:
            mode = apply_match.group("mode").lower()
            if mode not in PROFILE_APPLY_MODES:
                raise ProbeConfigError(
                    f"{source}:{line_no}: Unrecognized apply mode {mode!r}; expected one of "
                    f"{sorted(PROFILE_APPLY_MODES)}."
                )
            if not line_disabled:
                apply_mode = mode
            continue
        spec = _profile_body_to_spec(source, line_no, body)
        try:
            spec = validate_setup_spec(spec)
        except ProbeConfigError as exc:
            raise ProbeConfigError(f"{source}:{line_no}: {exc}") from exc
        (disabled if line_disabled else setups).append(spec)
    return {"apply": apply_mode, "setups": setups, "disabled": disabled}


def load_profile(name_or_path: str | Path) -> dict[str, object]:
    """Resolve name_or_path to a profile file and parse it (roadmap P3c-1).

    Tries name_or_path as a literal path first, then as a bundled name under
    bridgeforge/probe_profiles/<name>.txt. The returned dict adds 'text' (the raw file contents,
    written verbatim into the rig by write_probe_config) and 'path' (the resolved file) to
    parse_profile's {apply, setups, disabled}.
    """
    candidate = Path(name_or_path).expanduser()
    if candidate.is_file():
        path = candidate.resolve()
    else:
        bundled = PROFILE_DIR / f"{name_or_path}.txt"
        if not bundled.is_file():
            raise ProbeConfigError(
                f"Profile {str(name_or_path)!r} not found as a file, nor as a bundled profile "
                f"under {PROFILE_DIR}."
            )
        path = bundled
    text = path.read_text(encoding="utf-8")
    parsed = parse_profile(text, source=str(path))
    parsed["text"] = text
    parsed["path"] = str(path)
    return parsed


def _spec_to_profile_line(spec: str) -> str:
    """Reverse of _profile_body_to_spec: render a validated --setup spec back as a profile line."""
    kind, _, rest = spec.partition(":")
    if kind == "rep":
        faction, _, value = rest.partition("=")
        return f"rep {faction} = {value}"
    if kind == "credits":
        return f"credits = {rest}"
    if kind == "ship":
        variant, _, count = rest.partition(":")
        return f"ship {variant} x{count}" if count else f"ship {variant}"
    if kind == "spawn-fleet":
        faction, _, fp = rest.partition(":")
        return f"spawn {faction} {fp}"
    if kind == "jump":
        return f"jump {rest}"
    return spec  # pragma: no cover - unreachable, every spec here already passed validate_setup_spec


def _render_profile_text(profile: dict[str, object]) -> str:
    """The raw text write_probe_config writes to the rig's bf_probe_profile common file.

    Prefers the profile's original file text verbatim (present whenever the profile came from
    load_profile). Falls back to a synthesized rendering, in the same grammar parse_profile
    accepts, for a profile dict built directly from parse_profile(text) without going through
    load_profile.
    """
    text = profile.get("text")
    if isinstance(text, str):
        return text
    lines = [f"apply = {profile.get('apply', DEFAULT_PROFILE_APPLY)}"]
    lines.extend(_spec_to_profile_line(str(spec)) for spec in profile.get("setups") or [])
    return "\n".join(lines) + "\n"


def _hull_sizes(mod_root: Path) -> dict[str, str]:
    """hullId -> hullSize from every .ship file the game reads (keyed by the declared hullId, not the file name)."""
    sizes: dict[str, str] = {}
    for path in spec_files(mod_root, ".ship"):
        data = _load_lenient_json_file(path)
        if isinstance(data, dict) and isinstance(data.get("hullId"), str) and isinstance(data.get("hullSize"), str):
            sizes[data["hullId"]] = data["hullSize"].strip().upper()
    return sizes


def _spare_hulls(mod_root: Path) -> set[str]:
    """Hulls whose only .ship file is where the game does not read it (RC8-100): it passes over their ship_data rows (106.5)."""
    ids: dict[bool, set[str]] = {True: set(), False: set()}
    read = set(spec_files(mod_root, ".ship"))
    for path in (mod_root / "data" / "hulls").rglob("*.ship"):
        data = _load_lenient_json_file(path)
        ident = data.get("hullId") if isinstance(data, dict) else None
        ids[path in read].add(ident if isinstance(ident, str) else path.stem)
    return ids[False] - ids[True]


def _hull_inventory(mod_root: Path) -> list[str]:
    """Deployable hull ids from data/hulls/ship_data.csv: no modules, no fighters.

    A fighter is caught by its ship_data `hints` OR by its .ship `hullSize` of FIGHTER. Many mods
    leave `hints` blank for fighters (Exigency's Tarujan/Azata/Naxos), and deploying a fighter variant
    as a SHIP made the game substitute a vanilla Nebula starliner (live bug PRB-FIGHTER-01).
    """
    path = mod_root / "data" / "hulls" / "ship_data.csv"
    sizes = _hull_sizes(mod_root)
    spare = _spare_hulls(mod_root)
    hulls: list[str] = []
    for row in game_rows(path) or []:
        hull_id = (row.get("id") or "").strip()
        if not hull_id or hull_id.startswith("#") or hull_id in spare:
            continue
        hints = _hull_hints(row)  # whole names: SHIP_WITH_MODULES is the parent ship, and as text it holds MODULE (93.11)
        if "MODULE" in hints or "FIGHTER" in hints or sizes.get(hull_id) == "FIGHTER":
            continue
        if _is_wreck_piece(row):
            continue
        hulls.append(hull_id)
    return sorted(set(hulls))


_WRECK_DESIGNATION_WORDS = ("debris", "wreck", "hulk", "fragment")


def _is_wreck_piece(row: dict[str, str]) -> bool:
    """Hulls a mod spawns only as wreckage (SEEKER's 13 "Debris" hulks), never as fighting ships.

    Deployed as ships they are disabled on the spot ("... debris class disabled") and crowd real
    hulls out of the per-side cap (live run SK13-1c: 13 debris pieces pushed ART_armor, SKR_clipper
    and CIV_titanic out of the battle) (PRB-DEBRIS-01).
    """
    designation = (row.get("designation") or "").strip().lower()
    return any(word in designation for word in _WRECK_DESIGNATION_WORDS)


def _wreck_pieces(mod_root: Path) -> list[str]:
    path = mod_root / "data" / "hulls" / "ship_data.csv"
    return sorted({(row.get("id") or "").strip() for row in game_rows(path) or [] if (row.get("id") or "").strip() and _is_wreck_piece(row)})


# Every hull spec has an empty variant `<hullId>_Hull`: RC7's own code builds such ids for any hull, a skin included
# (CodexDataV2 `spec.getHullId() + "_Hull"`, CustomProductionContract `addFleetMember(getSpecId() + "_Hull")`, BaseSubmarketPlugin;
# starfarer.api.zip sources, 2026-11-22). Owner 2026-11-22: "test all ships hidden or not".
EMPTY_VARIANT_SUFFIX = "_Hull"


def _skin_hulls(mod_root: Path, deployable: list[str]) -> list[str]:
    """Skin hull ids from data/hulls/**/*.skin whose base hull is deployable, or is not one of this mod's hulls (a vanilla base).

    A skin is not in ship_data.csv, so it never fought (Navarchy of Tania's two skins, measured 2026-11-22). A skin of the
    mod's own module, fighter or wreck hull stays out, as its base does (PRB-FIGHTER-01)."""
    hulls_dir = mod_root / "data" / "hulls"
    if not hulls_dir.is_dir():
        return []
    own = {(row.get("id") or "").strip() for row in game_rows(hulls_dir / "ship_data.csv") or []}
    allowed = set(deployable)
    bases: dict[str, str] = {}
    for path in spec_files(mod_root, ".skin"):
        data = _load_lenient_json_file(path)
        if isinstance(data, dict) and isinstance(data.get("skinHullId"), str) and data["skinHullId"] \
                and isinstance(data.get("baseHullId"), str):
            bases[data["skinHullId"]] = data["baseHullId"]
    not_ships = _wing_or_module_hulls(mod_root)
    found = set()
    for skin in bases:
        base, hops = bases[skin], 0
        while base in bases and hops < 8:  # a skin of a skin: judge it by the first real base (review of #217)
            base, hops = bases[base], hops + 1
        # A skin a wing or a module uses is a fighter or a module whatever its base (a vanilla fighter's skin is not in `own`).
        if skin not in not_ships and (base in allowed or base not in own):
            found.add(skin)
    return sorted(found - allowed)


def _wing_or_module_hulls(mod_root: Path) -> set[str]:
    """Hull ids the mod uses as a fighter (a wing_data.csv variant's hull) or as a station module (a variant named in another
    variant's `modules`): never deployable as a ship (PRB-FIGHTER-01). Read from the mod's own data, as a vanilla base's hints
    are not at hand here."""
    hull_of, modules_of = variant_index(mod_root)
    module_variants = {module for modules in modules_of.values() for module in modules}
    wing_variants = {(row.get("variant") or "").strip()
                     for row in game_rows(mod_root / "data" / "hulls" / "wing_data.csv") or []}
    return {hull_of[v] for v in (wing_variants | module_variants) if v in hull_of}


def _variant_by_hull(mod_root: Path, hulls: list[str]) -> dict[str, str]:
    """One variant id per hull from data/variants/**.variant: the one that carries the most modules, so a ship fights whole (review of
    93.11: Dassault-Mikoyan's Preceptor took its damaged variant, four modules of six); of equals, the first by file name."""
    from collections import Counter

    _, modules_of = variant_index(mod_root)
    carried: Counter[str] = Counter()
    variants_root = mod_root / "data" / "variants"
    by_hull: dict[str, str] = {}
    if not variants_root.is_dir():
        return by_hull
    wanted = set(hulls)
    for path in spec_files(mod_root, ".variant"):
        data = _load_lenient_json_file(path)
        if not isinstance(data, dict):
            continue
        hull_id = data.get("hullId")
        # Starsector registers a variant under its declared "variantId", not the file name; "id" and
        # the file stem are fallbacks only (ROADMAP P14 item 50).
        variant_id = data.get("variantId") or data.get("id") or path.stem
        if not isinstance(hull_id, str) or hull_id not in wanted:
            continue
        if isinstance(variant_id, str) and variant_id:
            modules = len(modules_of.get(variant_id, []))
            if hull_id not in by_hull or modules > carried[hull_id]:
                by_hull[hull_id], carried[hull_id] = variant_id, modules
    return by_hull


def _mission_fleet_refs(mod_root: Path) -> dict[str, list[str]]:
    """Every fleet member the mod's missions name, by kind (ROADMAP 46c): the probe resolves each. Ironclads'
    missions named 21 variants no Ironclads version ever shipped (2026-10-04), which content_variants (the variants the
    mod defines) cannot see."""
    from bridgeforge.scan.scan_javatext import _blank_mod_guarded_blocks
    from bridgeforge.scan.scan_mission_classes import compiled_mission_members, listed_missions, mission_of
    from bridgeforge.scan.scanner import MISSION_FLEET_REFERENCE_PATTERN, _blank_java_comments

    ships: set[str] = set()
    wings: set[str] = set()
    sources = list((mod_root / "data" / "missions").glob("*/MissionDefinition.java")) if (mod_root / "data" / "missions").is_dir() else []
    for source in sources:
        try:
            text = _blank_mod_guarded_blocks(_blank_java_comments(source.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
        for fleet_id, member_type in MISSION_FLEET_REFERENCE_PATTERN.findall(text):
            (wings if member_type == "FIGHTER_WING" else ships).add(fleet_id)
    # A mission that is only in a jar. One that asks which mods are enabled may name another mod's ships behind that test, which
    # the class file does not tell: the scanner's `mission-variant-not-defined` says so, the probe would fail it.
    listed = listed_missions(mod_root)
    for file, name, tests_mods in compiled_mission_members(mod_root):
        if not tests_mods and (listed is None or mission_of(file) in listed):
            (wings if name.endswith("_wing") else ships).add(name)
    return {"ship": sorted(ships), "wing": sorted(wings)}


def _content_variants(mod_root: Path, deployable_hulls: list[str]) -> dict[str, list[str]]:
    """Every variant id the mod defines, split by what the probe may do with it (ROADMAP P14 item 49).

    `ship`: the variant's hullId is one of the mod's own deployable hulls, so the probe also builds it
    as a SHIP fleet member. `other`: fighter, module and wreck hulls, and hulls the mod does not define
    (a vanilla hull or a skin), which only get an existence check -- building a fighter variant as a
    SHIP made the game substitute a vanilla Nebula (PRB-FIGHTER-01).
    """
    variants_root = mod_root / "data" / "variants"
    ship: set[str] = set()
    other: set[str] = set()
    if variants_root.is_dir():
        deployable = set(deployable_hulls)
        for path in spec_files(mod_root, ".variant"):
            data = _load_lenient_json_file(path)
            if not isinstance(data, dict):
                continue
            variant_id = data.get("variantId") or data.get("id") or path.stem
            if isinstance(variant_id, str) and variant_id:
                (ship if data.get("hullId") in deployable else other).add(variant_id)
    return {"ship": sorted(ship), "other": sorted(other - ship)}


def _content_special_items(mod_root: Path, vanilla_core: Path | None = None) -> list[str]:
    """Special item ids the mod defines in data/campaign/special_items.csv (P15 item 22.7): the probe
    looks each spec up and builds a cargo stack of it, which instantiates the item's plugin class."""
    # `_csv_ids` skips the rows the game skips: Disassemble Reassemble's '#Pirate Conversion Blueprint Package' was reported as
    # a missing item (RC10P-20261226-G3).
    path = mod_root / "data" / "campaign" / "special_items.csv"
    ids = _csv_ids(path) - _blueprint_templates(path)
    # A row copying a vanilla item (Aivon Republic's special_items.csv repeats fighter_bp, ship_bp ... 2026-10-05) is
    # vanilla's item: a blueprint needs its wing/ship id as data, so building it empty threw a false FAIL.
    vanilla = _vanilla_ids(vanilla_core, "special_items.csv")
    return sorted(ids - vanilla)


def _blueprint_templates(path: Path) -> set[str]:
    """The rows that are one blueprint's empty template: tag `single_bp`, no plugin params. The game never makes one without the hull,
    weapon or wing it is for; built empty, Tiandong's fighter template threw on its null wing (RC10P-20261226-G14, a false FAIL)."""
    return {(row.get("id") or "").strip() for row in game_rows(path) or []
            if "single_bp" in {tag.strip() for tag in (row.get("tags") or "").split(",")} and not (row.get("plugin params") or "").strip()}


def _vanilla_ids(vanilla_core: Path | None, name: str) -> set[str]:
    """The ids of the game's own data/campaign/<name>: of the core the probe will run on when it is known, else of the first rig (106.2:
    a machine without `_rig`, or one on another build, took the wrong rows or none)."""
    from bridgeforge.bytecode.java_toolchain import REPO_ROOT

    core = Path(vanilla_core) if vanilla_core is not None else REPO_ROOT / "In operation" / "_rig" / "starsector-core"
    return _csv_ids(core / "data" / "campaign" / name)


def _csv_ids(path: Path) -> set[str]:
    import csv
    import io

    if not path.is_file():
        return set()
    rows = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig", errors="replace")))
    first = (rows.fieldnames or [""])[0]
    # The game skips a row whose first cell starts with '#', whatever its id column holds: Navarchy of Tania 1.0.1's template row
    # "#Weapon Name,id,..." in weapon_data.csv was expected as a weapon named "id" (G4-LIVE-0985a-20261117; no game warning).
    return {i for row in rows if not (row.get(first) or "").lstrip().startswith("#")
            for i in [(row.get("id") or "").strip()] if i and not i.startswith("#")}


def _mod_commodities(mod_root: Path, vanilla_core: Path | None = None) -> list[str]:
    """Commodity ids the mod adds in data/campaign/commodities.csv, minus vanilla's (probe 0.2.25 market-supply): the probe
    reports where each is supplied and demanded, and FAILs demand with no supply (DNEEP food with AoTD, 2026-10-11)."""
    vanilla = _vanilla_ids(vanilla_core, "commodities.csv")
    return sorted(_csv_ids(mod_root / "data" / "campaign" / "commodities.csv") - vanilla)


def _content_ship_hulls(mod_root: Path, deployable_hulls: list[str]) -> dict[str, str]:
    """{variant id: hullId the .variant names} for the variants the probe builds as SHIPs, so it can
    report a built member whose hull differs (the game substituting a default hull: PRB-FIGHTER-01's
    Nebula). Same selection as `_content_variants`' "ship" list."""
    found: dict[str, str] = {}
    variants_root = mod_root / "data" / "variants"
    if variants_root.is_dir():
        deployable = set(deployable_hulls)
        for path in spec_files(mod_root, ".variant"):
            data = _load_lenient_json_file(path)
            if not isinstance(data, dict) or data.get("hullId") not in deployable:
                continue
            variant_id = data.get("variantId") or data.get("id") or path.stem
            if isinstance(variant_id, str) and variant_id:
                found[variant_id] = data["hullId"]
    return found


def _mod_root(mod_dir: Path) -> Path:
    return _find_mod_info(mod_dir).parent


def _mod_faction_ids(mod_root: Path) -> list[str]:
    """Faction ids the mod declares in data/world/factions/*.faction.

    The probe checks these even when they own no markets. In live run EX-7, Exigency's
    market-less faction had 0 fleets for ~20 days and no probe check looked at it.
    """
    ids: set[str] = set()
    for path in sorted((mod_root / "data" / "world" / "factions").glob("*.faction")):
        try:
            data = _load_lenient_json_file(path)
        except (OSError, ValueError):
            continue
        faction_id = data.get("id") if isinstance(data, dict) else None
        if isinstance(faction_id, str) and faction_id:
            ids.add(faction_id)
    return sorted(ids)


def _mod_patched_faction_ids(mod_root: Path) -> list[str]:
    """Factions the mod patches rather than declares: a .faction file with no "id", named after the faction it
    merges into (Amogus-Shipyards' hegemony.faction adds its ships to the Hegemony, GRP-8 2026-09-28). The probe
    builds their fleets too, so the mod's additions are tested in real generated fleets."""
    ids: set[str] = set()
    for path in sorted((mod_root / "data" / "world" / "factions").glob("*.faction")):
        try:
            data = _load_lenient_json_file(path)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and not data.get("id"):
            ids.add(path.stem)
    return sorted(ids)


def build_probe_config(
    mod_dir: Path,
    track_entities: list[str] | None = None,
    combat_seconds: float = DEFAULT_COMBAT_SECONDS,
    campaign_interval_days: float = DEFAULT_CAMPAIGN_INTERVAL_DAYS,
    combat_cap_per_side: int = DEFAULT_COMBAT_CAP_PER_SIDE,
    setups: list[str] | None = None,
    profile: dict[str, object] | None = None,
    vanilla_core: Path | None = None,
) -> dict[str, object]:
    """Build the bf_probe_config payload from a mod's scanner/dossier-style inventory.

    Never modifies the mod directory; this only reads ship_data.csv, mod_info.json, and
    data/variants/*.variant. `setups` (roadmap P3b-C) are validated (see validate_setup_spec) and
    written through verbatim; the probe mod applies each once per save via the public API.
    `profile` (roadmap P3c-1, from parse_profile/load_profile) contributes its own setups merged
    in after `setups`, in order, plus the `apply` mode ('once-per-save' by default, or
    'every-load' when the profile says so). With `vanilla_core`, a planet or star type the game itself has is not counted as
    the mod's: a mod that restyles it does not add it, and the game places it in its own systems (104.40).
    """
    mod_root = _mod_root(mod_dir)
    mod_info_path = mod_root / "mod_info.json"
    mod_info = _load_lenient_json_file(mod_info_path)
    target_mod_id = mod_info.get("id") if isinstance(mod_info, dict) else None
    if not isinstance(target_mod_id, str) or not target_mod_id:
        raise ProbeConfigError(f"{mod_info_path} has no string 'id'.")

    hulls = _hull_inventory(mod_root)
    # Every ship fights, hidden or not (owner 2026-11-22): skins too, and a hull with no variant file as its empty `<id>_Hull`.
    deployable = sorted(set(hulls) | set(_skin_hulls(mod_root, hulls)))
    # 93.68: a ship section, a hull another variant lists under `modules`, fights with its parent and logs its deployment when
    # the parent's ship appears. It stays in `hulls` for the content check but gets no fleet slot of its own: P035-BULTACH-20261122
    # gave 32 of its 108 planned hulls one, and 10 of the 49 hulls that never deployed were sections.
    variants = _variant_by_hull(mod_root, deployable)
    sections = ship_sections(mod_root, variants)
    fleet = [hull for hull in deployable if hull not in sections]
    variants = {hull: variant for hull, variant in variants.items() if hull not in sections}
    empty_variant = sorted(hull for hull in fleet if hull not in variants)
    variants.update({hull: hull + EMPTY_VARIANT_SUFFIX for hull in empty_variant})

    merged_setups, apply_mode = parse_setups(setups), DEFAULT_PROFILE_APPLY
    if profile is not None:
        merged_setups = merged_setups + list(profile.get("setups") or [])
        apply_mode = profile.get("apply", DEFAULT_PROFILE_APPLY)

    from bridgeforge.live.live_content_parity import expected_content

    mod_systems, unreached_systems, composed = survey_systems(mod_root)
    game_types = mod_body_types(Path(vanilla_core)) if vanilla_core is not None else {}
    body_types = {type_id: facts for type_id, facts in mod_body_types(mod_root).items() if type_id not in game_types}
    return {
        "schema_version": 1,
        "target_mod_id": target_mod_id,
        # 77.17: per kind, the ids this mod's data defines, which the probe's content-parity stage looks up in the running game
        "content_parity": {target_mod_id: expected_content(mod_root, systems=mod_systems, body_types=sorted(body_types))},
        # 78.8: a day whose campaign frame-time p95 exceeds this many ms is flagged slow; 0 turns the flag off
        "campaign_perf_p95_ms": 0,
        "hulls": deployable,
        "variants": variants,
        "extra_loadouts": code_loadouts(mod_root, variants),  # 93.30: variants the mod's code names, in extra battles (probe 0.3.15)
        "hulls_empty_variant": empty_variant,  # fight unarmed, as `<id>_Hull`: the mod ships no variant for them
        "hulls_sections": sections,  # 93.68: fight with their parent ship, no fleet slot of their own
        "track_entities": sorted(set(track_entities or [])),
        "factions": _mod_faction_ids(mod_root),
        "patched_factions": _mod_patched_faction_ids(mod_root),
        "content_variants": _content_variants(mod_root, deployable),
        "content_ship_hulls": _content_ship_hulls(mod_root, deployable),  # skins too: the substitution check (review of #217)
        "content_special_items": _content_special_items(mod_root, vanilla_core),
        "mod_systems": mod_systems,
        # systems only unreachable jar code creates (EPTA's retired Alicerce): not expected in the sector; for the report
        "mod_systems_unreached": unreached_systems,
        # probe 0.3.2: spawn the mod's MagicLib bounties; confirm owner-approved entity state (PROBE_EXPECTATIONS.json)
        "bounty_checks": {target_mod_id: ids} if (ids := bounty_ids(mod_root)) else {},
        # 104.17: which of them MagicLib loads only with other mods enabled (their required_mods_id)
        "bounty_required_mods": {target_mod_id: gated} if (gated := bounty_required_mods(mod_root)) else {},
        "entity_checks": entity_checks(mod_root),
        "gene_checks": gene_checks(mod_root),  # probe 0.3.7 (94.G6): a gene boot's workspace only
        "mod_body_types": {t: f["procgen_weight"] for t, f in body_types.items()},
        # probe 0.3.19: the mod names systems in code, so a system of its own cannot be told from another (104.61 b)
        "mod_body_types_composed": sorted(body_types) if composed else [],
        "content_wings": sorted(_wing_ids_set(mod_root / "data" / "hulls" / "wing_data.csv")),
        "mission_fleets": _mission_fleet_refs(mod_root),
        "class_sweep": class_sweep(mod_root),
        "mod_commodities": _mod_commodities(mod_root, vanilla_core),
        "expect_supply": [],
        "campaign_interval_days": campaign_interval_days,
        "combat_seconds": combat_seconds,
        "combat_cap_per_side": combat_cap_per_side,
        "hulls_skipped_no_variant": [],  # since 2026-11-22 such hulls fight with their empty variant (hulls_empty_variant)
        "setups": merged_setups,
        "apply": apply_mode,
    }


def _refuse_non_rig(runtime_dir: Path) -> None:
    core_path = runtime_dir / "starsector-core"
    if not _is_link(core_path):
        raise ProbeConfigError(
            f"{core_path} is not a junction/symlink. probe-config refuses to write into a "
            "non-isolated runtime to avoid touching a real player's saves/common folder."
        )


def write_probe_config(
    mod_dir: Path,
    runtime_dir: Path,
    track_entities: list[str] | None = None,
    combat_seconds: float = DEFAULT_COMBAT_SECONDS,
    campaign_interval_days: float = DEFAULT_CAMPAIGN_INTERVAL_DAYS,
    combat_cap_per_side: int = DEFAULT_COMBAT_CAP_PER_SIDE,
    setups: list[str] | None = None,
    profile: dict[str, object] | None = None,
    dry_run: bool = False,
    install: bool = False,
) -> dict[str, object]:
    """Write bf_probe_config (and bf_probe_profile, bf_probe_rig) into <runtime_dir>/saves/common/,
    and optionally install the probe mod.

    Refuses unless runtime_dir/starsector-core is a junction/symlink (same rig-only guard as
    run_boot_test). --dry-run reports what would be written without touching the rig.
    `profile` (roadmap P3c-1, from parse_profile/load_profile) merges its setups into the config
    (see build_probe_config) AND is written verbatim to the rig's bf_probe_profile common file, so
    the owner can edit that file directly and start a New Game with no further CLI step -- the
    probe mod re-reads it at the first campaign tick and its setups replace the config's when
    present.
    """
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    _refuse_non_rig(runtime_dir)

    config = build_probe_config(
        mod_dir,
        track_entities=track_entities,
        combat_seconds=combat_seconds,
        campaign_interval_days=campaign_interval_days,
        combat_cap_per_side=combat_cap_per_side,
        setups=setups,
        profile=profile,
        vanilla_core=runtime_dir / "starsector-core",
    )

    scenario_info = _apply_scenario(mod_dir, runtime_dir, config, dry_run)
    common_dir = runtime_dir / "saves" / "common"
    config_path = common_dir / CONFIG_FILE
    marker_path = common_dir / RIG_MARKER_FILE
    profile_path = common_dir / PROFILE_FILE

    result: dict[str, object] = {
        "schema_version": 1,
        "mode": "PROBE_CONFIG",
        "runtime_dir": str(runtime_dir),
        "config_path": str(config_path),
        "marker_path": str(marker_path),
        "profile_path": str(profile_path) if profile is not None else None,
        "config": config,
        "dry_run": dry_run,
        "written": False,
        "installed": False,
    }
    if scenario_info is not None:  # absent unless the candidate carries a PROBE_SCENARIO.json
        result["scenario"] = scenario_info

    if dry_run:
        return result

    common_dir.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2, sort_keys=True), encoding="utf-8")
    if not marker_path.is_file():
        marker_path.write_text("rig\n", encoding="utf-8")
    if profile is not None:
        profile_path.write_text(_render_profile_text(profile), encoding="utf-8")
    elif (retired := retire_profile(common_dir)) is not None:
        result["retired_profile"] = str(retired)
    result["written"] = True

    if install:
        result["install"] = _install_probe_mod(runtime_dir)
        result["installed"] = True

    return result


def retire_profile(common_dir: Path) -> Path | None:
    """Move a leftover rig profile to `<name>.prev` (kept, not deleted) and return that path; None when there was none.

    The probe lets a rig profile REPLACE the config's setups, so one left over from an earlier run would silently override this
    run's. Every command that writes a config calls this (106.2: `probe-group install` and `rig-up` did not)."""
    profile = Path(common_dir) / PROFILE_FILE
    if not profile.is_file():
        return None
    retired = profile.with_name(PROFILE_FILE + ".prev")
    profile.replace(retired)
    return retired


def _apply_scenario(mod_dir: Path, runtime_dir: Path, config: dict[str, object], dry_run: bool) -> dict[str, object] | None:
    """A candidate's reports/PROBE_SCENARIO.json (docs/PROBE_SCENARIOS.md): put its steps into `config` and, unless `dry_run`,
    apply its `settings` to the rig's copy of the mod (found by mod id under <runtime_dir>/mods), never to `mod_dir`."""
    from bridgeforge.probe.probe_scenario import ScenarioError, load_for_working, probe_config_keys, stage_settings

    mod_root = _mod_root(mod_dir)
    try:
        scenario = load_for_working(mod_root)
        if scenario is None:
            return None
        config.update(probe_config_keys([scenario]))
        staged: list[dict[str, object]] = []
        if scenario["settings"] and not dry_run:
            from bridgeforge.probe.probe_group import rig_mod_ids

            folder = rig_mod_ids(runtime_dir / "mods").get(str(config["target_mod_id"]))
            if folder is None:
                raise ScenarioError(f"the rig has no copy of mod {config['target_mod_id']} under {runtime_dir / 'mods'} to apply settings to.")
            staged = stage_settings(scenario, runtime_dir / "mods" / folder, mod_root)
    except ScenarioError as exc:
        raise ProbeConfigError(str(exc)) from exc
    return {"steps": len(scenario["steps"]), "expectations": len(scenario["expect"]), "settings": sorted(scenario["settings"]), "settings_staged": staged}


NO_ICON = ("the probe's mission has no icon and the rig's core has none to copy: the game will stop at startup with a Fatal dialog. "
           "Run build-probe-mod --core CORE --install-release.")


def _install_probe_mod(runtime_dir: Path) -> dict[str, object]:
    """Copy the built runtime-only release copy of bridgeforge-probe into <runtime_dir>/mods/.

    The probe mission's icon is the game's own art, which the repository never carries, and a mission without its icon is a Fatal
    at startup: a checkout that never built the probe takes it from the rig's core (ROADMAP-3 98.23 b, WLVAN-A)."""
    from bridgeforge.paths import checkout_root
    from bridgeforge.probe.probe_mod_build import PROBE_MISSION_ICON, VANILLA_MISSION_ICON

    release_dir = checkout_root() / RELEASE_RELATIVE
    if not release_dir.is_dir():
        raise ProbeConfigError(
            f"{release_dir} not found; build the probe mod first (build_probe_mod + install_release)."
        )
    dest = runtime_dir / "mods" / "bridgeforge-probe"
    if dest.exists():
        safe_rmtree(dest, [runtime_dir / "mods"])
    shutil.copytree(release_dir, dest)
    icon, core_icon = dest / PROBE_MISSION_ICON, runtime_dir / "starsector-core" / VANILLA_MISSION_ICON
    if not icon.is_file() and icon.parent.is_dir() and core_icon.is_file():
        shutil.copyfile(core_icon, icon)  # not its read-only flag, which would stop the next install
    return {"source": str(release_dir), "destination": str(dest), "mission_icon": icon.is_file()}
