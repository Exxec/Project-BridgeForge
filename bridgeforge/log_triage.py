from __future__ import annotations

import re
import sys
import zipfile
from dataclasses import dataclass, field, replace
from itertools import takewhile
from pathlib import Path
from typing import Any

from bridgeforge.bytecode.jar_audit import _resolve_jar_classes
from bridgeforge.scan.scanner import _load_lenient_json_file, _loaded_mod_jars

DEFAULT_MOD_PREFIXES = ("data.scripts", "exigency")

# Vanilla/library namespaces a stack frame's class may live in even when it appears inside a mod's
# jar (e.g. a bundled org.json copy); these are never attributed to a mod.
VANILLA_FRAME_PREFIXES = ("com.fs.", "java.", "sun.", "org.lwjgl.", "org.json.")

_FRAME_CLASS_RE = re.compile(r"^\s*at\s+(?P<qualified>[\w.$]+)\(")

LINE_RE = re.compile(r"^(?P<millis>\d+)\s+\[(?P<thread>[^\]]*)\]\s+(?P<level>INFO|WARN|ERROR|DEBUG|FATAL)\s+(?P<logger>\S+)\s+-\s+(?P<message>.*)$")

# Lines/stack traces that end the game outright.
FATAL_PATTERNS = (
    # Live run SK13-1d: setPersonality() with an id RC8 does not define (0.6.x's "suicidal"/"fearless")
    # leaves the officer's personality null; the ship AI then NPEs on deploy (scanner: personality-id-unknown).
    ("Null officer personality (unknown personality id)", re.compile(r'rpg\.Person\.getPersonality\(\)" is null')),
    ("Fatal error dialog", re.compile(r"\bFatal:")),
    ("SecurityException", re.compile(r"java\.lang\.SecurityException")),
    ("Spec not found", re.compile(r"RuntimeException: Spec of class \[.+?\] with id \[.+?\] not found")),
    # Loose scripts (missions, data/**/*.java) are compiled at runtime by Janino; a failure there is
    # a Fatal dialog before the main menu (live bug PRB-MISSION-02), logged only as these two lines.
    ("Janino script compile error", re.compile(r"org\.codehaus\.commons\.compiler\.CompileException")),
    ("Script class load error", re.compile(r"RuntimeException: Error loading \[[\w.$]+\]")),
    ("NoClassDefFoundError", re.compile(r"NoClassDefFoundError")),
    ("AbstractMethodError", re.compile(r"AbstractMethodError")),
    ("NoSuchMethodError", re.compile(r"NoSuchMethodError")),
    ("ClassCastException", re.compile(r"ClassCastException")),
    ("XStream conversion error", re.compile(r"CannotResolveClassException|com\.thoughtworks\.xstream\.[\w.]*ConversionException")),
    # 106.3: every other java.lang Error (NoSuchFieldError, IllegalAccessError, IncompatibleClassChangeError, ExceptionInInitializerError,
    # VerifyError, OutOfMemoryError ..., java.lang.Error itself): the class or the JVM is broken, not the data. Only OTHER before, which stops no verdict.
    ("Java error", re.compile(r"\bjava\.lang\.(?:[A-Z]\w*)?Error\b")),
)

# Known-benign noise observed across a week of live RC8 testing; each carries a one-line reason
# so a triage report explains itself instead of just suppressing lines.
KNOWN_NOISE = (
    ("Ship hull spec [flare] not found", re.compile(r"Ship hull spec \[flare\] not found"), "Cosmetic vanilla-shadowed hull spreadsheet lookup miss; non-fatal."),
    ("module_hightech_decor hull spec", re.compile(re.escape("[module_hightech_decor]")), "Known vanilla-file-shadowing hull id miss; non-fatal."),
    ("LunaLib setting missing", re.compile(r"LunaSettings: Value .* not found in JSONObject"), "LunaLib settings key absent from a mod's modSettings.json; falls back to a default."),
    ("Music source AL error", re.compile(r"Error initializing music source - AL error"), "OpenAL device/driver hiccup starting a music source; playback recovers, non-fatal."),
    ("Version-checker master file", re.compile(r"Failed to load master version file"), "Version-checker network/URL failure reaching an update endpoint; no gameplay effect."),
    ("Version-checker malformed URL", re.compile(r"MalformedURLException"), "Version-checker malformed update URL; non-fatal network-check failure."),
    ("Nexerelin quest-skip JSON", re.compile(r"Failed to load quest skip list|QuestChainSkipEntry"), "Nexerelin quest-skip list JSON parse hiccup; known non-fatal first-run/format issue."),
    ("Nexerelin first-run setup", re.compile(r"Failed to load setup data|ExerelinSetupData"), "Nexerelin first-run setup-data initialization notice; non-fatal."),
    ("MagicLib subsystemInfoKey", re.compile(r"subsystemInfoKey"), "MagicLib subsystem settings key type warning; falls back to a default, non-fatal."),
    ("Fast Rendering BaseSpawnPoint plugin", re.compile(re.escape("Error while initializing plugin [data.scripts.world.BaseSpawnPoint]")), "Logged by the script store at every Fast Rendering start, for any mod set and on Java 25 and 28 (found in 187 mass-test logs of unrelated mods, 2026-10-11; never at java 25 without FR); vanilla's abstract BaseSpawnPoint is not a plugin, the main menu and campaign are unaffected."),
    # Owner 2026-12-20 ("yes to all"; ROADMAP-3 95.11 "Smoke noise rulings", 104.13): plugins the script store builds at load,
    # before what they read exists. Vanilla's own LocalResourcesSubmarketPlugin logs the factory-null line in every RC10 run.
    ("Plugin built before the factory (submarkets)", re.compile(r"Error while initializing plugin \[[\w.$]+\]: " + re.escape(
        'Cannot invoke "com.fs.starfarer.api.FactoryAPI.createCargo(boolean)" because the return value of '
        '"com.fs.starfarer.api.Global.getFactory()" is null')),
     "The script store builds submarket plugins at load, while Global.getFactory() is still null; vanilla's LocalResourcesSubmarketPlugin logs the same line in every run (RC10LV-G17, RC10RV-G61). Owner 2026-12-20: harmless."),
    ("RevenantLib drone system init", re.compile(re.escape(
        'Error while initializing plugin [data.scripts.shipsystems.example.dl_FiverDroneSystem]: Cannot read field "maxDeployedDrones"')),
     "Built before dl_ModPlugin.onApplicationLoad fills droneSystemSpecHashMap (RC10RV-G61-0985a-20261219). Owner 2026-12-20: harmless."),
    ("Arma Armatura counter-shield init", re.compile(re.escape(
        "Error while initializing plugin [data.scripts.weapons.armaa_counterShieldScript]: data.scripts.weapons.armaa_counterShieldScript")),
     "Logged when Arma Armatura is a staged provider (RC10RV-G19-0985a-20261219, G30R2). Owner 2026-12-20: harmless."),
    # Owner 2026-12-26 ("yes", for every mod; ROADMAP-3 104.50). The message is the exception's: an InstantiationException's is the class
    # name alone. A class that cannot be loaded fails earlier, and one whose own code fails names something else.
    ("Script the store cannot build by itself", re.compile(r"Error while initializing plugin \[([\w.$]+)\]: \1\s*$"),
     "Fast Rendering's ScriptStore.loadModClasses calls newInstance on every script (javap, 2026-12-26); a spawn point whose constructor takes arguments, or an abstract class, cannot be built that way. The mod builds its own later: Cobalt Arms' fleets were in the sector (RC10P-20261226-G10)."),
    # Owner 2026-12-26 ("yes to all", for every mod; ROADMAP-3 104.53). Only the 401 answer to this one request.
    ("New Game Plus online rule list", re.compile(r"Error loading rules' pick times, but it doesn't matter\.\.\.\s*\njava\.io\.IOException: Server returned HTTP response code: 401 "),
     "Unofficial New Game Plus asks its web address how often each rule is picked; the server answers 401 and the mod carries on (RC10V-20261226-G2, and in other mods' runs with it enabled)."),
    ("CJY's Toy Box harpoon gun init", re.compile(re.escape(
        'Error while initializing plugin [data.scripts.weapons.CTBHarpoonGunEffect]: Cannot invoke '
        '"com.fs.starfarer.api.combat.CombatEngineAPI.getElapsedInLastFrame()"')),
     "Built at load, when there is no combat engine; in battle the script ran and the hook fired without a fault (CTBHOOK-20261225-hook). Owner 2026-12-18: judge it by that run."),
    ("Vanilla lightmortar_fighter row", re.compile(r"Weapon \[lightmortar_fighter\] from weapon_data\.csv not found in store"), "RC8's own weapon_data.csv keeps a '#'-named Light Mortar (Fighter) row with no .wpn file; logged every run, no effect."),
)

SPEC_STORE_SHIP_SYSTEM_RE = re.compile(r"Ship system \[(?P<system>[^\]]+)\] from (?P<csv>\S+\.csv) not found in store")
MAIN_MENU_RE = re.compile(r"Playing music with id \[miscallenous_main_menu\.ogg\]")
FINISHED_SAVING_RE = re.compile(r"Finished saving")
# The real load line is "CampaignGameManager - Loading ..\saves/save_X..." (then "Loading stage N").
# "Reading save data from [...descriptor.xml]" is NOT a load: RC8 logs it for every save whenever the
# Load menu lists them.
# The path may be absolute and contain spaces (e.g. "...\Project BridgeForge\In operation\...\saves\save_X");
# the save folder name itself never does. Requiring "saves" + a separator keeps "Loading stage N",
# "Loading rule:" and "Loading saved variants for mission" out.
CAMPAIGN_LOAD_RE = re.compile(r"^Loading (?P<path>.*?saves[\\/]\S+?)(?:\.\.\.)?\s*$")
# Not a progress milestone: RC8 logs this for EVERY mission during startup preloading (24+ lines on a
# plain boot), so it says nothing about whether a mission was actually played.
MISSION_PRELOAD_RE = re.compile(r"Loading saved variants for mission (?P<mission>\S+)")

# BF-PROBE|<version>|<check>|<status>|<subject>|<detail>, emitted by the bridgeforge-probe mod
# (roadmap P3) via Global.getLogger(...).info(...); always at log4j level INFO regardless of the
# probe's own OK/FAIL/WARN/INFO status, so it is matched against every line's message, not just
# ERROR/WARN/FATAL ones.
PROBE_LINE_RE = re.compile(
    r"^BF-PROBE\|(?P<version>[^|]*)\|(?P<check>[^|]*)\|(?P<status>[^|]*)\|(?P<subject>[^|]*)\|(?P<detail>.*)$"
)
PROBE_STATUSES = ("OK", "FAIL", "WARN", "INFO")

FATAL_ABSENCE_CAVEAT = (
    "A Java Fatal Error can surface only as a modal dialog and never reach a redirected stdout log; "
    "absence of a FATAL classification here is not proof the run succeeded unless a milestone "
    "(main menu reached, a campaign load, or a save) confirms the process actually progressed."
)


@dataclass
class _Event:
    line_no: int
    level: str
    logger: str
    head_message: str
    frames: list[str] = field(default_factory=list)
    source: str | None = None  # the file it is in, when that is not the log itself

    @property
    def haystack(self) -> str:
        return self.head_message + "\n" + "\n".join(self.frames)

    @property
    def head(self) -> str:
        """The message and the exception's own text, without the stack. What a harmless line says is here; a class it names may be on
        the stack of any other exception (106.3)."""
        return "\n".join([self.head_message, *takewhile(lambda line: not _STACK_FRAME_RE.match(line), self.frames)])


_STACK_FRAME_RE = re.compile(r"^\s*at\s")
_EXCEPTION_HEAD_RE = re.compile(r"^\s*(?P<cls>(?:[\w$]+\.)+[\w$]*(?:Exception|Error))\b:?\s*(?P<msg>.*)$")
# 106.3: an exception no code caught is printed by the JVM without the logger's prefix, mostly to stderr; the parser dropped it.
# Real case: Prepatcher refusing Java 27 (GRP-ARK-AOTD-J27FR-20261012.stderr.log), where the game never started.
UNCAUGHT = "UNCAUGHT"
_UNCAUGHT_RE = re.compile(r'^Exception(?:: (?P<cls>\S+) thrown from the UncaughtExceptionHandler)? in thread "(?P<thread>[^"]*)"\s*(?P<message>.*)$')


def _game_threads(lines: list[str]) -> frozenset[str]:
    """The threads the game itself runs in: `main`, and every one that wrote a line of a `com.fs.starfarer` class. The game loop is `Thread-<N>`
    without Fast Rendering and `main` with it; its loaders have threads of their own (91 rig logs, 2026-12-29)."""
    matches = (LINE_RE.match(line) for line in lines)
    return frozenset({"main", *(match["thread"] for match in matches if match is not None and match["logger"].startswith("com.fs.starfarer."))})


def _uncaught_event(line_no: int, line: str) -> _Event | None:
    match = _UNCAUGHT_RE.match(line)
    return None if match is None else _Event(line_no, UNCAUGHT, match["thread"], match["message"] or match["cls"] or "")


def _first_mod_frame(event: _Event, mod_prefixes: tuple[str, ...]) -> str | None:
    # Prefer an actual "\tat ..." stack frame over exception message text, so an exception whose
    # message happens to mention a mod id (e.g. "...with id [exigency_planetoid] not found") still
    # surfaces the real offending frame (e.g. "at data.scripts.world.exigency.Tasserus.generate").
    stack_frames = [line for line in event.frames if _STACK_FRAME_RE.match(line)]
    for line in (*stack_frames, *event.frames, event.head_message):
        for prefix in mod_prefixes:
            if prefix in line:
                return line.strip()
    return None


def _classify_event(event: _Event, mod_prefixes: tuple[str, ...], game_threads: frozenset[str] = frozenset({"main"})) -> dict[str, object]:
    # Fatal patterns first: the haystack also holds the unprefixed lines after the head line, so a noise rule matched
    # first would hide a Fatal printed right after a line it knows (104.13 review; vanilla's factory-null submarket
    # line is in every RC10 run).
    for label, pattern in FATAL_PATTERNS:
        if pattern.search(event.haystack):
            return {"category": "FATAL", "matched_rule": label}
    # An exception escaping the combat loop is a Fatal dialog (live run SK13-1: SEEKER's
    # ART_thrusterRotation NPE), whatever package its class is in and whatever is on its stack (106.3: before the noise rules).
    # The logger/level live outside `haystack`, so check them directly.
    if event.level == "ERROR" and event.logger.endswith("combat.CombatMain") and _EXCEPTION_HEAD_RE.match(event.head_message):
        return {"category": "FATAL", "matched_rule": "Combat loop exception"}
    if event.level == UNCAUGHT and event.logger in game_threads:
        where = "main thread" if event.logger == "main" else f"game's thread {event.logger}"
        return {"category": "FATAL", "matched_rule": f"Uncaught exception in the {where}"}
    for label, pattern, reason in KNOWN_NOISE:
        if pattern.search(event.head):
            return {"category": "KNOWN-NOISE", "known_noise_rule": label, "reason": reason}
    if _first_mod_frame(event, mod_prefixes) is not None:
        return {"category": "MOD-ERROR"}
    return {"category": "OTHER"}


def _iter_events_and_milestones(
    lines: list[str],
) -> tuple[list[_Event], dict[str, object], list[dict[str, object]], list[dict[str, object]]]:
    events: list[_Event] = []
    milestones = {"main_menu_reached": False, "finished_saving_count": 0, "campaign_loads": [], "mission_variant_preloads": []}
    shadow_symptoms: list[dict[str, object]] = []
    probe_entries: list[dict[str, object]] = []
    current: _Event | None = None
    for line_no, raw in enumerate(lines, start=1):
        line = raw.rstrip("\n")
        match = LINE_RE.match(line)
        if match is not None:
            if current is not None:
                events.append(current)
                current = None
            level = match.group("level")
            message = match.group("message")
            if MAIN_MENU_RE.search(message):
                milestones["main_menu_reached"] = True
            if FINISHED_SAVING_RE.search(message):
                milestones["finished_saving_count"] += 1
            campaign = CAMPAIGN_LOAD_RE.search(message)
            if campaign is not None:
                milestones["campaign_loads"].append(campaign.group("path"))
            mission = MISSION_PRELOAD_RE.search(message)
            if mission is not None:
                milestones["mission_variant_preloads"].append(mission.group("mission"))
            shadow = SPEC_STORE_SHIP_SYSTEM_RE.search(message) if "SpecStore" in match.group("logger") else None
            if shadow is not None:
                shadow_symptoms.append({"line": line_no, "ship_system": shadow.group("system"), "csv": shadow.group("csv")})
            probe = PROBE_LINE_RE.match(message)
            if probe is not None:
                status = probe.group("status")
                probe_entries.append(
                    {
                        "line": line_no,
                        "version": probe.group("version"),
                        "check": probe.group("check"),
                        "status": status if status in PROBE_STATUSES else status,
                        "subject": probe.group("subject"),
                        "detail": probe.group("detail"),
                    }
                )
            if level in ("ERROR", "WARN", "FATAL"):
                current = _Event(line_no, level, match.group("logger"), message)
        elif (uncaught := _uncaught_event(line_no, line)) is not None:
            if current is not None:
                events.append(current)
            current = uncaught
        elif current is not None:
            if line.strip():
                current.frames.append(line)
            else:
                events.append(current)
                current = None
    if current is not None:
        events.append(current)
    return events, milestones, shadow_symptoms, probe_entries


def _summarize_probe(entries: list[dict[str, object]]) -> dict[str, object]:
    counts_by_status: dict[str, int] = {}
    counts_by_check: dict[str, int] = {}
    for entry in entries:
        counts_by_status[entry["status"]] = counts_by_status.get(entry["status"], 0) + 1
        counts_by_check[entry["check"]] = counts_by_check.get(entry["check"], 0) + 1
    flagged = [entry for entry in entries if entry["status"] in ("FAIL", "WARN")]
    return {
        "entry_count": len(entries),
        "counts_by_status": counts_by_status,
        "counts_by_check": counts_by_check,
        "flagged": flagged,
        "started": any(entry["check"] == "probe" and entry["detail"] == "START" for entry in entries),
        "ended": any(entry["check"] == "probe" and entry["detail"] == "END" for entry in entries),
    }


def _mod_id_of(mod_info_path: Path) -> str | None:
    data = _load_lenient_json_file(mod_info_path)
    if isinstance(data, dict):
        value = data.get("id")
        if isinstance(value, str) and value:
            return value
    return None


def _enabled_mod_ids(mods_dir: Path) -> set[str] | None:
    """The `enabledMods` list from `enabled_mods.json`, or None if the file is absent/unreadable."""
    enabled_path = mods_dir / "enabled_mods.json"
    if not enabled_path.is_file():
        return None
    data = _load_lenient_json_file(enabled_path)
    ids = data.get("enabledMods") if isinstance(data, dict) else None
    if not isinstance(ids, list):
        return None
    return {value for value in ids if isinstance(value, str)}


def _jar_class_entry_names(jar_path: Path) -> list[str]:
    """Zip-sniff `jar_path` (same non-extension-trusting logic as `jar_audit`) for .class entry names."""
    try:
        classes = _resolve_jar_classes(jar_path, None, "mod jar")
    except (ValueError, OSError, zipfile.BadZipFile):
        return []
    return list(classes)


def class_owner_index(mods_dir: Path, enabled_only: bool = True) -> dict[str, str]:
    """Map a class FQN (and its package, when unambiguous and not a shared `data.*` package) to the mod id whose LOADED jar carries it.

    Built from `mod_info.json`'s "jars" list (via `scanner._loaded_mod_jars`, the same jars the
    game actually loads) for every mod under `mods_dir`, restricted to `enabled_mods.json`'s
    `enabledMods` list when `enabled_only` is True and that file exists; otherwise every mod dir
    under `mods_dir` is considered. Read-only: never writes into `mods_dir`.
    """
    root = Path(mods_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"{root} is not an existing directory.")
    enabled_ids = _enabled_mod_ids(root) if enabled_only else None

    index: dict[str, str] = {}
    package_owners: dict[str, set[str]] = {}
    jar_cache: dict[tuple[str, int, int], list[str]] = {}
    for child in sorted(p for p in root.iterdir() if p.is_dir()):
        mod_info_path = child / "mod_info.json"
        if not mod_info_path.is_file():
            continue
        mod_id = _mod_id_of(mod_info_path)
        if mod_id is None:
            continue
        if enabled_ids is not None and mod_id not in enabled_ids:
            continue
        for jar in _loaded_mod_jars(child):
            try:
                stat = jar.stat()
            except OSError:
                continue
            cache_key = (str(jar), stat.st_size, stat.st_mtime_ns)
            if cache_key not in jar_cache:
                jar_cache[cache_key] = _jar_class_entry_names(jar)
            for entry_name in jar_cache[cache_key]:
                if not entry_name.lower().endswith(".class"):
                    continue
                fqn = entry_name[:-len(".class")].replace("\\", "/").replace("/", ".")
                if not fqn or fqn.startswith("."):
                    continue
                index.setdefault(fqn, mod_id)
                segments = fqn.split(".")
                if len(segments) > 1:
                    package_owners.setdefault(".".join(segments[:-1]), set()).add(mod_id)
        # Loose scripts the game compiles at load (ROADMAP 53): a crash in data/scripts/... named no mod, because
        # only jar classes were indexed (the EPTA report's data.scripts.combat.hydrofoil class, 2026-10-04).
        # Exact class names only: the shared data.* packages never feed the package fallback.
        for source in sorted(child.glob("data/**/*.java")):
            try:
                head = source.read_text(encoding="utf-8", errors="replace")[:4000]
            except OSError:
                continue
            package = re.search(r"^\s*package\s+([\w.]+)\s*;", head, re.M)
            if package:
                index.setdefault(f"{package.group(1)}.{source.stem}", mod_id)
    # Package fallback (for classes a rebuilt jar renamed or a log from another build): only the
    # class's own immediate package, only when exactly one mod uses it, and never the loose-script
    # `data.*` packages (data.scripts, data.hullmods, data.shipsystems...) that nearly every old mod
    # shares -- those once pinned Exigency's frames on SEEKER.
    for package, owners in package_owners.items():
        if len(owners) == 1 and not (package == "data" or package.startswith("data.")):
            index.setdefault(package, next(iter(owners)))
    return index


def _frame_owner(line: str, owner_index: dict[str, str]) -> str | None:
    """The mod id owning a `\tat <class>.<method>(...)` frame, or None for vanilla/unowned frames."""
    match = _FRAME_CLASS_RE.match(line)
    if match is None:
        return None
    qualified = match.group("qualified")
    parts = qualified.split(".")
    if len(parts) < 2:
        return None
    class_name = ".".join(parts[:-1])  # drop the trailing method name
    if any(class_name == prefix.rstrip(".") or class_name.startswith(prefix) for prefix in VANILLA_FRAME_PREFIXES):
        return None
    if class_name in owner_index:
        return owner_index[class_name]
    outer_class = class_name.split("$")[0]
    if outer_class in owner_index:
        return owner_index[outer_class]
    segments = class_name.split(".")
    if len(segments) > 1:
        package = ".".join(segments[:-1])
        if package in owner_index:
            return owner_index[package]
    return None


def _attribute_event(event: _Event, owner_index: dict[str, str]) -> dict[str, object]:
    frames_by_mod: list[str] = []
    top_mod_frame: str | None = None
    suspect: str | None = None
    for line in event.frames:
        if not _STACK_FRAME_RE.match(line):
            continue
        owner = _frame_owner(line, owner_index)
        if owner is None:
            continue
        if top_mod_frame is None:
            top_mod_frame = line.strip()
            suspect = owner
        if owner not in frames_by_mod:
            frames_by_mod.append(owner)
    return {
        "frames_by_mod": frames_by_mod,
        "top_mod_frame": top_mod_frame,
        "suspect": suspect,
        "involved": sorted(frames_by_mod),
    }


def _summarize_attribution(entries: list[dict[str, object]]) -> dict[str, object]:
    counts_by_suspect: dict[str, int] = {}
    unattributed = 0
    for entry in entries:
        suspect = entry.get("suspect")
        if isinstance(suspect, str):
            counts_by_suspect[suspect] = counts_by_suspect.get(suspect, 0) + 1
        else:
            unattributed += 1
    return {
        "counts_by_suspect": counts_by_suspect,
        "attributed_count": sum(counts_by_suspect.values()),
        "unattributed_count": unattributed,
    }


def _exception_of(event: _Event) -> tuple[str, str] | None:
    """(class, message) of the exception an event logs, or None. One the JVM reported is an exception whatever its class is called."""
    for line in (*event.frames[:2], event.head_message):
        match = _EXCEPTION_HEAD_RE.match(line)
        if match is not None:
            return match["cls"], match["msg"]
    if event.level != UNCAUGHT:
        return None
    name, _, message = event.head_message.partition(":")
    return name.strip() or "(no class named)", message.strip()


def _caught_exceptions(events: list[_Event], categories: list[str], owner_index: dict[str, str] | None) -> dict[str, object]:
    """Group the logged-but-survived exceptions (ROADMAP item 4 of the 2026-10-06 ideas).

    A game that logs an ERROR with a stack trace and carries on never shows in a crash check: Nexerelin's
    `StrategicAI` logged a NullPointerException from `RaidIntel.getETA` every time it planned a raid on a market with no
    star system. Events classified FATAL or KNOWN-NOISE are left to their own sections. The rest are grouped by
    (exception class, first stack frame) so a repeating error is one line with a count, not hundreds. The owning mod of the
    nearest mod frame is given when `owner_index` is known; the mod whose DATA caused the exception is often not on the
    stack at all, so `suspect` is where the code threw (in the first event), not necessarily the cause. `involved` holds the mods on
    the stack of any event of the group: one core method can throw for two mods' calls (106.3). An exception that ended a thread which is not
    the game's own is listed here too: the game went on without that thread, and whether it matters is for a person to say.
    """
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for event, category in zip(events, categories):
        if category in ("FATAL", "KNOWN-NOISE"):
            continue
        named = _exception_of(event)
        if named is None:
            continue
        exception, message = named
        first_frame = next((line.strip() for line in event.frames if _STACK_FRAME_RE.match(line)), "")
        key = (exception, first_frame)
        group = groups.get(key)
        if group is None:
            group = {
                "exception": exception, "message": message[:200], "first_frame": first_frame,
                "logger": event.logger, "context": event.head_message[:200], "count": 0,
                "first_line": event.line_no, "last_line": event.line_no,
                **({"source": event.source} if event.source else {}),  # the lines are that file's
            }
            if owner_index is not None:
                group.update({k: v for k, v in _attribute_event(event, owner_index).items() if k in ("suspect", "involved")})
            groups[key] = group
        elif owner_index is not None:
            group["involved"] = sorted({*group["involved"], *_attribute_event(event, owner_index)["involved"]})
        group["count"] += 1
        group["last_line"] = event.line_no
    ordered = sorted(groups.values(), key=lambda g: (-g["count"], g["first_line"]))
    return {"total_events": sum(g["count"] for g in ordered), "distinct": len(ordered), "groups": ordered}


# A Fatal dialog never reaches the redirected log (PRB-CID-FAIL-20260927: "Fatal: Weapon spec
# [ART_dimention_leftGun_BFTYPO] not found!" appeared only on screen and triage said FATAL=0). bf-test.ps1's
# window watcher writes each dialog's text to <TESTID>.windows.txt as "HH:mm:ss dialog: '<title>' text: '<text>'".
_DIALOG_LINE = re.compile(r"^\S+ dialog: '(?P<title>.*?)' text: '(?P<text>.*)'$")


def _file_beside(path: Path, ending: str) -> Path | None:
    """The run's other file beside its log: `<TESTID>.windows.txt` or `<TESTID>.stderr.log`."""
    for suffix in (".stdout.log", ".log"):
        if path.name.endswith(suffix):
            candidate = path.with_name(path.name[: -len(suffix)] + ending)
            return candidate if candidate.is_file() and candidate != path else None
    return None


def _dialogs(windows_log: Path) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """(fatal dialogs, dialogs no rule knows). The second kind is listed for a person and never counted: what it means is not known (106.3)."""
    fatals: list[dict[str, object]] = []
    unknown: list[dict[str, object]] = []
    for number, line in enumerate(windows_log.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        match = _DIALOG_LINE.match(line.strip())
        if not match:
            continue
        text, source = match.group("text"), f"{windows_log.name}:{number}"
        rule = next((name for name, pattern in FATAL_PATTERNS if pattern.search(text)), None)
        if rule:
            fatals.append({"line": None, "level": "DIALOG", "logger": windows_log.name, "message": text,
                           "matched_rule": f"{rule} (on-screen dialog)", "source": source})
        else:
            unknown.append({"title": match.group("title"), "message": text, "source": source})
    return fatals, unknown


def unknown_dialog_lines(triage: dict[str, Any]) -> list[str]:
    return [f"Unknown dialog {d['source']} (not counted; read it): '{d['title']}': {d['message']}" for d in triage["unknown_dialogs"]]


def _dialog_fatals(windows_log: Path) -> list[dict[str, object]]:
    return _dialogs(windows_log)[0]


def _stderr_events(log: Path) -> list[_Event]:
    """The uncaught exceptions in the run's `<TESTID>.stderr.log`. The rest is not read: JVM warnings, Prepatcher's lines, and stack traces
    code printed itself after catching the exception (10 NullPointerExceptions of CTBBlueHouse.apply in the rig's logs, 2026-12-29)."""
    path = _file_beside(log, ".stderr.log")
    if path is None:
        return []
    events = _iter_events_and_milestones(path.read_text(encoding="utf-8", errors="replace").splitlines())[0]
    return [replace(event, source=path.name) for event in events if event.level == UNCAUGHT]


SESSION_START = "StarfarerLauncher  - Starting Starsector"


def _rig_fingerprint(mods_dir: Path) -> dict[str, object]:
    """What the triaged run ran on (ROADMAP 36.10): the enabled mods with their versions, and the SHA-256 of the
    recorded core baseline file (None when no baseline was recorded), so a pasted result describes itself."""
    import hashlib

    from bridgeforge.rig.rig_doctor import DEFAULT_CORE_BASELINE_RELATIVE, _repo_root

    enabled = _enabled_mod_ids(mods_dir) or set()
    versions = {}
    for child in sorted(p for p in mods_dir.iterdir() if p.is_dir()) if mods_dir.is_dir() else []:
        info = _load_lenient_json_file(child / "mod_info.json") if (child / "mod_info.json").is_file() else None  # `#` comments are usual (106.3)
        if isinstance(info, dict) and info.get("id") in enabled:
            versions[str(info["id"])] = str(info.get("version") or "")
    baseline = _repo_root() / DEFAULT_CORE_BASELINE_RELATIVE
    core = hashlib.sha256(baseline.read_bytes()).hexdigest() if baseline.is_file() else None
    return {"enabled_mods": dict(sorted(versions.items())), "core_baseline_sha256": core}


def _jvm_crashes_beside(log: Path, owner_index: dict[str, str] | None) -> list[dict[str, object]]:
    """hs_err logs in the log's folder (the JVM's working directory, starsector-core for a game launch; ROADMAP
    35.10). One written after the log was started is a FATAL of this session; older ones are listed, not counted."""
    from .crash_log import attribute_frames, find_crash_logs, parse_crash_log

    try:
        info = log.stat()
    except OSError:
        return []
    # When the log file was created: st_birthtime where the OS keeps it, st_ctime on Windows. Without either a
    # crash is listed but never counted as this session's.
    started = getattr(info, "st_birthtime", None) or (info.st_ctime if sys.platform == "win32" else None)
    crashes = []
    # 100.12: a live run's own file, `<TESTID>.hs_err_pid<pid>.log` beside `<TESTID>.stdout.log` in the rig's logs folder.
    own = find_crash_logs(log.parent, prefix=log.name.split(".stdout.log")[0]) if ".stdout.log" in log.name else []
    for crash_path in [*find_crash_logs(log.parent), *own]:
        crash = parse_crash_log(crash_path)
        try:
            written = crash_path.stat().st_mtime
        except OSError:
            continue
        entry: dict[str, object] = {
            "kind": "jvm-crash", "matched_rule": "JVM crash (hs_err)", "source": crash_path.name, "file": crash_path.name, "message": "; ".join(crash.get("problem_summary") or [])[:400],
            # Without a creation time, a crash ends the session: its file and the log's last write land together.
            "during_this_log": (written >= started) if started is not None else abs(written - info.st_mtime) <= 300, "command_line": crash.get("command_line"),
            "time": crash.get("crash_time_raw"), "java_frames": (crash.get("java_frames") or [])[:20],
        }
        if owner_index is not None:
            entry.update(attribute_frames(crash, owner_index))
        crashes.append(entry)
    return crashes


def triage_log(log_path: Path, mod_prefixes: list[str] | None = None, mods_dir: Path | None = None, all_mods: bool = False,
               last_sessions: int | None = None) -> dict[str, object]:
    """Classify a Starsector log into FATAL / MOD-ERROR / KNOWN-NOISE / OTHER without modifying it.

    Pass `mods_dir` (a `mods/` directory -- the rig's own or a foreign modpack's) to additionally
    attribute each FATAL/MOD-ERROR/OTHER exception block to the mod whose jar owns the stack frame
    closest to the throw; see `class_owner_index`. Never writes anything.
    """
    path = Path(log_path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"{path} is not an existing log file.")
    prefixes = tuple(DEFAULT_MOD_PREFIXES) + tuple(mod_prefixes or ())
    owner_index = class_owner_index(mods_dir, enabled_only=not all_mods) if mods_dir is not None else None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    sessions = None
    if last_sessions:
        # A rolling starsector.log holds every session; a player relaunch (ZG-7) is logged only there. Keep the
        # last N sessions, each starting at the launcher's "Starting Starsector" line (ROADMAP P15 item 20.17).
        starts = [number for number, line in enumerate(lines) if SESSION_START in line]
        first = starts[-last_sessions] if len(starts) >= last_sessions else (starts[0] if starts else 0)
        sessions = {"requested": last_sessions, "found": min(last_sessions, len(starts)), "first_line": first + 1}
        lines = lines[first:]
    events, milestones, shadow_symptoms, probe_entries = _iter_events_and_milestones(lines)
    game_threads = _game_threads(lines)
    events += _stderr_events(path)
    classified: dict[str, list[dict[str, object]]] = {"FATAL": [], "MOD-ERROR": [], "KNOWN-NOISE": [], "OTHER": []}
    event_categories: list[str] = []
    for event in events:
        outcome = _classify_event(event, prefixes, game_threads)
        category = outcome.pop("category")
        event_categories.append(category)
        entry: dict[str, object] = {"line": event.line_no, "level": event.level, "logger": event.logger, "message": event.head_message}
        entry.update(outcome)
        if event.source:
            entry.update(line=None, source=f"{event.source}:{event.line_no}")
        if category in ("FATAL", "MOD-ERROR"):
            entry["top_mod_frame"] = _first_mod_frame(event, prefixes)
        if owner_index is not None and category in ("FATAL", "MOD-ERROR", "OTHER"):
            entry.update(_attribute_event(event, owner_index))
        classified[category].append(entry)
    windows_log = _file_beside(path, ".windows.txt")
    dialog_fatals, unknown_dialogs = _dialogs(windows_log) if windows_log is not None else ([], [])
    classified["FATAL"].extend(dialog_fatals)
    jvm_crashes = _jvm_crashes_beside(path, owner_index)
    classified["FATAL"].extend(crash for crash in jvm_crashes if crash["during_this_log"])
    result = {
        "schema_version": 1,
        "mode": "READ_ONLY_LOG_TRIAGE",
        "log": str(path),
        "mod_prefixes": list(prefixes),
        "counts": {key: len(value) for key, value in classified.items()},
        "fatal": classified["FATAL"],
        "mod_errors": classified["MOD-ERROR"],
        "known_noise": classified["KNOWN-NOISE"],
        "other": classified["OTHER"],
        "caught_exceptions": _caught_exceptions(events, event_categories, owner_index),
        "milestones": milestones,
        "vanilla_shadowing_symptoms": shadow_symptoms,
        "probe": _summarize_probe(probe_entries),
        "jvm_crash_logs": jvm_crashes,
        "unknown_dialogs": unknown_dialogs,
        "caveat": FATAL_ABSENCE_CAVEAT,
    }
    if owner_index is not None:
        result["mods_dir"] = str(Path(mods_dir).expanduser().resolve())
        result["rig_fingerprint"] = _rig_fingerprint(Path(mods_dir))
        result["attribution"] = _summarize_attribution(classified["FATAL"] + classified["MOD-ERROR"] + classified["OTHER"])
    if sessions is not None:
        result["sessions"] = sessions  # line numbers count from sessions["first_line"]
    return result
