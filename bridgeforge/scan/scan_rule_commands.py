"""rules.csv commands no loaded class provides (ROADMAP-3 item 100.9).

The game reads every rules.csv row while SpecStore loads (`Expression.getCommandClass` <- `Rules` <- `SpecStore.init_vanilla`),
before any mod plugin runs, and a command it cannot load is a Fatal there (RC8-71). A mod's Java can guard an optional
integration with `isModEnabled`; its rules.csv cannot. One finding per command, not per row.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from bridgeforge.cut_list import first_items
from ..game_csv import game_rows
from ..mod_files import read_mod_info
from ..models import ScanResult
from .scan_classfile import _dependency_jar_class_names
from .scan_common import LIBRARY_DEPENDENCY_IDS, _relative
from .scan_content import _in_its_own_file, _source_class_index
from .scan_jarchecks import _vanilla_api_jar_class_info, _vanilla_loose_script_fqns
from .scan_json import _load_lenient_json_file
from .scan_references import _RULE_COMMAND_PATTERN, _dependency_roots, _rule_command_packages

FINDING_ID = "rule-command-not-provided"

# Command-name prefixes a known mod's rule commands use, by the library name `LIBRARY_DEPENDENCY_IDS` maps to a mod id.
# Nexerelin's commands are `Nex_*`: CTB 0.5.8a's `Nex_RebellionActions`/`Nex_StabilizePackage` (RC10-CTB1-0985a-20261217)
# and Hiver Swarm 1.07's `Nex_Commission` (GRP8B-20261005) were each a Fatal without Nexerelin. Mapped by name prefix only:
# that Nexerelin's jar holds these exact classes was not read (no Nexerelin copy was open to this check), so the finding is
# REVIEW at MEDIUM confidence, never DETERMINISTIC.
KNOWN_RULE_COMMAND_PREFIXES = {"Nex_": "Nexerelin"}

# Script words that are not commands: vanilla RC10's rules.csv starts 313 script lines with `unset $x` and 6 with `unsetAll`,
# and none of them names a class (2026-12-18).
_SCRIPT_KEYWORDS = frozenset({"unset", "unsetAll"})

_EVIDENCE_ROWS = 5


def _rule_commands(rules_path: Path) -> dict[str, list[str]]:
    """{command: [rule ids, in file order]} for every command a script or condition line calls, over the rows the game keeps
    (`game_csv.game_rows`: a row whose raw text starts with `#` does not exist for it, RC8-47). `$` lines are memory tests
    or assignments, not commands, and a condition's leading `!` negates the command after it. Undecodable bytes are
    replaced: a command name is ASCII, and vanilla's own rules.csv is not valid UTF-8."""
    commands: dict[str, list[str]] = defaultdict(list)
    for row in game_rows(rules_path) or []:
        values = list(row.values())
        first = str(values[0] or "").strip() if values else ""
        for column in ("script", "conditions"):
            for line in str(row.get(column) or "").splitlines():
                line = line.strip()
                if column == "conditions":
                    line = line.lstrip("!").strip()
                if not line or line[0] in "#$":
                    continue
                match = _RULE_COMMAND_PATTERN.match(line)
                if match and match.group(1) not in _SCRIPT_KEYWORDS:
                    rows = commands[match.group(1)]
                    if first not in rows:
                        rows.append(first)
    return commands


def _vanilla_lists_packages(vanilla_core: Path) -> bool:
    """True when the core's settings.json lists `ruleCommandPackages` (every real core does)."""
    settings = _load_lenient_json_file(vanilla_core / "data" / "config" / "settings.json")
    return isinstance(settings, dict) and isinstance(settings.get("ruleCommandPackages"), list)


def _known_provider(command: str) -> str | None:
    """The mod id whose rule commands `command`'s prefix names, or None."""
    for prefix, library in KNOWN_RULE_COMMAND_PREFIXES.items():
        if command.startswith(prefix):
            return LIBRARY_DEPENDENCY_IDS[library]
    return None


def _unseen_dependencies(root: Path, provider_roots: list[Path] | None) -> list[str]:
    """Declared dependency ids no provider root supplied a folder for: their classes cannot be checked."""
    from bridgeforge.bytecode.java_toolchain import declared_dependencies

    declared = declared_dependencies(root)
    found = set()
    for folder in _dependency_roots(root, provider_roots):
        info = read_mod_info(folder)
        if info is not None and info.get("id"):
            found.add(str(info["id"]))
    return [dep for dep in declared if dep not in found]


def _class_resolver(root: Path, result: ScanResult, vanilla_core: Path, provider_roots: list[Path] | None) -> tuple[Callable[[str], bool], list[str]]:
    """A test of whether the game can load `command`: `<package>.<command>` for each package of the merged
    `ruleCommandPackages` (98.9, `_rule_command_packages`), from vanilla's jars or loose scripts, this mod's jars or loose
    scripts, or a declared dependency's jars or loose scripts."""
    packages = sorted(_rule_command_packages(root, vanilla_core, provider_roots))
    # The mod's loose scripts count by their path (`<mod>/<package path>/<Command>.java`) or by their `package` line, as
    # `_loose_script_fqns` reads vanilla's; how the game's script loader finds one was not proven live (unverified), so
    # either is accepted, in a file of its name, rather than risk a false Fatal finding. A dependency's loose scripts count by path.
    script_roots = [root, *_dependency_roots(root, provider_roots)]
    loaded = (set(result.compiled_class_names) | {name for name, file in _source_class_index(root).items() if _in_its_own_file(name, file)} | set(_vanilla_api_jar_class_info(vanilla_core))
              | set(_vanilla_loose_script_fqns(vanilla_core)) | set(_dependency_jar_class_names(root, provider_roots)))
    # A core whose settings.json cannot be read (a test fixture, a damaged install) hides vanilla's own list, which adds
    # its rulecmd sub-packages (salvage, newgame, missions, ...): fall back to any vanilla class in a `.rulecmd.` package.
    vanilla_fallback = set()
    if not _vanilla_lists_packages(vanilla_core):
        vanilla_fallback = {name.rsplit(".", 1)[-1] for name in set(_vanilla_api_jar_class_info(vanilla_core)) | set(_vanilla_loose_script_fqns(vanilla_core))
                            if ".rulecmd." in name}

    def resolves(command: str) -> bool:
        if command in vanilla_fallback:
            return True
        for package in packages:
            fqn = f"{package}.{command}"
            if fqn in loaded:
                return True
            relative = Path(*fqn.split(".")).with_suffix(".java")
            if any((folder / relative).is_file() for folder in script_roots):
                return True
        return False

    return resolves, packages


def _scan_rule_command_not_provided(root: Path, result: ScanResult, vanilla_core: Path | None, provider_roots: list[Path] | None = None) -> None:
    """Every rules.csv command must load from vanilla, this mod or a declared dependency; otherwise the game stops at load
    with "Command [X] not found" (RC8-71: CTB 0.5.8a without Nexerelin, RC10-CTB1-0985a-20261217). Needs the vanilla core:
    without it most commands are vanilla's and cannot be told from missing ones."""
    rules_path = root / "data" / "campaign" / "rules.csv"
    if vanilla_core is None or not rules_path.is_file():
        return
    commands = _rule_commands(rules_path)
    if not commands:
        return
    resolves, packages = _class_resolver(root, result, vanilla_core, provider_roots)
    unresolved = {command: rows for command, rows in commands.items() if not resolves(command)}
    if not unresolved:
        return
    from bridgeforge.bytecode.java_toolchain import declared_dependencies

    declared = set(declared_dependencies(root))
    unseen = _unseen_dependencies(root, provider_roots)
    relative = _relative(root, rules_path)
    for command, rows in sorted(unresolved.items()):
        provider = _known_provider(command)
        if provider is not None and provider in declared and provider in unseen:
            continue  # the declared provider's files were not supplied: assume its jar has the command
        named = [row for row in rows if row]
        evidence = [f"command:{command}", f"rows:{len(rows)}", *first_items([f"rule:{row}" for row in named], _EVIDENCE_ROWS)]
        if provider is not None and provider not in declared:
            result.add(
                id="rule-command-not-provided", category="dependencies", severity="critical", classification="REVIEW", confidence="MEDIUM",
                explanation=(f"rules.csv calls the command {command}, which no loaded class provides; by its name it is one of "
                             f"the '{provider}' mod's rule commands, and this mod does not declare that dependency. The game "
                             f"reads every rule at load, so without '{provider}' it stops with a Fatal \"Command [{command}] not "
                             f"found\" before any mod plugin runs; an isModEnabled guard in the mod's Java cannot cover "
                             f"rules.csv. Declare '{provider}' in mod_info.json's dependencies if the mod needs it, or move "
                             f"these rows out of the shipped rules.csv if the integration is optional."),
                file=relative, evidence=[*evidence, f"provider:{provider}"],
            )
            continue
        if unseen:
            result.add(
                id="rule-command-not-provided", category="dependencies", severity="high", classification="UNKNOWN", confidence="LOW",
                explanation=(f"rules.csv calls the command {command}, which neither vanilla nor this mod provides. A declared "
                             f"dependency ({', '.join(unseen)}) may: its files were not available to this scan (pass "
                             f"--providers). If none of them does, the game stops at load with \"Command [{command}] not found\"."),
                file=relative, evidence=[*evidence, *(f"unseen-dependency:{dep}" for dep in unseen)],
            )
            continue
        result.add(
            id="rule-command-not-provided", category="dependencies", severity="critical", classification="MANUAL", confidence="HIGH",
            explanation=(f"rules.csv calls the command {command}, which no class in vanilla, this mod or its declared "
                         f"dependencies provides in any ruleCommandPackages package. The game stops at load with a Fatal "
                         f"\"Command [{command}] not found\". Find the mod that provides it and declare it, restore the "
                         f"class, or remove the rows."),
            file=relative, evidence=[*evidence, f"packages:{','.join(packages)}"],
        )
