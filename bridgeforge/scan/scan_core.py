"""The game core a scan compares with: refuse a folder that is not one, and find the older installs beside it (ROADMAP-3 106.3).

A mistyped `--vanilla-core` used to be dropped, and the install folder was accepted: every check that needs the game then found
nothing, and the report read cleaner than a right one.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

API_JAR = "starfarer.api.jar"
REFERENCE_INSTALLS = ("Starsector62", "Starsector7.2", "Starsector8.1", "Starsector9a", "Starsector9.0", "Starsector9.5.1a")
REFERENCE_CONFIG = "reference-installs.json"


def core_problem(core: Path) -> str | None:
    """Why `core` is not a starsector-core folder, or None."""
    core = Path(core).expanduser()
    if (core / API_JAR).is_file():
        return None
    if not core.is_dir():
        return f"the game core {core} does not exist"
    if (core / "starsector-core" / API_JAR).is_file():
        return f"{core} is an install folder; give its core folder, {core / 'starsector-core'}"
    return f"{core} is not a starsector-core folder (no {API_JAR})"


def scan_core(core: Path | None) -> Path | None:
    """The resolved core for one scan. Raises ValueError for a folder that is plainly not one. A folder with the game's `data/`
    but no API jar is let through here, for callers that compare data only; the command line refuses it (`refuse_bad_core`)
    and the report says so (`core_note`)."""
    if core is None:
        return None
    core = Path(core).expanduser().resolve()
    problem = core_problem(core)
    if problem and (not (core / "data").is_dir() or (core / "mod_info.json").is_file() or (core / "starsector-core").is_dir()):
        raise ValueError(problem[0].upper() + problem[1:] + ".")
    return core


def refuse_bad_core(args: argparse.Namespace) -> str | None:
    """For `cli.main`: why the command cannot use the `--vanilla-core` it was given, or None. Asked for every command that takes
    one, before it starts: a scan is part of most of them, and none has a use for a folder without the game's API."""
    core = getattr(args, "vanilla_core", None)
    return core_problem(core) if core is not None else None


def core_note(core: Path | None) -> str | None:
    """What a report must say about the core: nothing when it was complete."""
    if core is None:
        return ("No game core was given (--vanilla-core): the checks that compare the mod with the game, such as missing methods, "
                "ids and files, did not run.")
    if not (core / API_JAR).is_file():
        return f"The game core {core} has no {API_JAR}: the checks that compare the mod's code with the game did not run."
    return None


def reference_cores(vanilla_core: Path) -> dict[str, Path]:
    """{install name: its starsector-core} of the older installs kept for reference (REFERENCE_INSTALLS). They are looked for in
    the folder `bridgeforge-state/reference-installs.json` names (`{"folder": "..."}`), then in the one holding the core's
    own install. On Test1 the core is in C:\\Games and none stands beside it (106.3)."""
    from ..paths import state_dir

    folders = [Path(vanilla_core).resolve().parent.parent]
    try:
        configured = json.loads((state_dir() / REFERENCE_CONFIG).read_text(encoding="utf-8"))["folder"]
        folders.insert(0, Path(configured).expanduser())
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{state_dir() / REFERENCE_CONFIG} is not {{\"folder\": \"...\"}}: {exc}") from exc
    found: dict[str, Path] = {}
    for name in REFERENCE_INSTALLS:
        core = next((folder / name / "starsector-core" for folder in folders if (folder / name / "starsector-core").is_dir()), None)
        if core is not None:
            found[name] = core
    return found
