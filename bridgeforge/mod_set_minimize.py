"""`minimize-mods`: the smallest set of mods that still shows one failure (ROADMAP-3 112.2).

A set always holds what its mods need: taking a library out takes the mods that declare it out with it, and what `--keep` names stays with its own
libraries. The full set must fail first; its failure (`--match` in the output and the same exit code, or with --boot the same error text) is the one looked
for, and any other failure is no answer. Groups of mods are taken out first, then smaller ones, then single mods, until a whole round of single mods takes
nothing out.

- MINIMAL: the set that is left fails, and without any one of its optional mods (and the mods that need it) the command passes.
- UNRESOLVED: the set that is left fails, but without the named mods it fails in another way, is stopped or does not answer the same twice.
- BUDGET: --runs is used up; the same command goes on from there. The set named is the smallest one that was seen to fail.
- ENDS: the full set did not fail, so nothing was taken out.
- CHANGED: an answer of an earlier call that MINIMAL rests on did not come again; that call is forgotten.

Minimal means that no single mod can go, not that no smaller set fails: another pair may fail too, and is not looked for. --boot sees only what stops the
game before its main menu; a fault at New Game or in combat needs --run. The mods are only read; with --boot the game runs in a rig, one start at a time, and
with the launcher the rig uses now: keep a mod that this launcher itself loads (`--keep starsector_prepatcher`). The search ends when a mod, the rig or the test changes under it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from .agent_command import agent_environment, run_to_end
from .bytecode.java_toolchain import declared_dependencies
from .file_hash import sha256_file
from .mod_files import read_mod_info
from .progress import Checkpoint
from .safeio import atomic_write_json
from .suite_bisect import BUDGET, CHANGED, ENDS, FAILED, KEPT_OUTPUT, NO_CURRENT_FOLDER, PASSED, REPEAT, RUNS, UNRESOLVED, Row, Test, judge, named_files, remembering

MINIMAL = "MINIMAL"
MINUTES = 10.0
ENABLED = "{enabled}"
Needs = Mapping[str, frozenset[str]]  # what each enabled mod declares, of what is enabled
OneRun = Callable[[list[str]], tuple["int | str | None", str]]  # (exit code or error text, None when stopped, 0 when it passed; the output)


class MinimizeError(ValueError):
    """The question cannot be asked: a mod list, folder, command or rig that is not usable."""


def with_needs(mods: Iterable[str], needs: Needs) -> set[str]:
    """`mods` and everything they need."""
    found, left = set(), list(mods)
    while left:
        if (mod := left.pop()) not in found:
            found.add(mod)
            left += needs[mod]
    return found


def without(mods: Iterable[str], gone: Iterable[str], needs: Needs) -> set[str]:
    """`mods` less `gone` and everything that needs one of those."""
    out = set(gone)
    return {mod for mod in mods if not with_needs([mod], needs) & out}


def _groups(mods: list[str], number: int) -> list[list[str]]:
    size = -(-len(mods) // number)
    return [mods[start:start + size] for start in range(0, len(mods), size)]


def minimize(order: Sequence[str], needs: Needs, keep: Iterable[str], test: Test, *, runs: int, repeat: int, again: Test) -> dict:
    """{"stop", "why", "mods": the smallest set seen to fail, "optional": those of it that may go, "undecided", "tested", "runs"}. `test` gets a JSON list of ids. What
    MINIMAL rests on and came from an earlier call (a row without runs) is asked `again` first."""
    base = with_needs(keep, needs)
    rows: dict[str, Row] = {}
    used, code = 0, None
    current = set(order)

    def listed(mods: set[str]) -> list[str]:
        return [mod for mod in order if mod in mods]

    def outcome(mods: set[str]) -> str:
        nonlocal used
        key = json.dumps(listed(mods))
        if key not in rows:
            if used + repeat > runs:
                raise _Spent
            rows[key] = test(key, code)
            used += rows[key]["runs"]
        return rows[key]["outcome"]

    def answer(stop: str, why: str | None = None, undecided: Iterable[str] = ()) -> dict:
        return {"stop": stop, "why": why, "mods": listed(current), "optional": listed(current - base), "undecided": list(undecided), "tested": list(rows.values()), "runs": used}

    try:
        if (first := outcome(current)) != FAILED:
            return answer(ENDS, f"the full set is {first}, not {FAILED}")
        code = rows[json.dumps(listed(current))]["exit"]
        if current - base and outcome(base) == FAILED:
            current = base
        number = 2
        while optional := listed(current - base):
            number, smaller = min(number, len(optional)), False
            for group in _groups(optional, number):
                left = without(current, group, needs)
                if left != current and outcome(left) == FAILED:
                    current, smaller = left, True
            if smaller:
                continue  # what was needed beside a mod that is gone now may not be needed any more
            if number == len(optional):
                break
            number *= 2
        open_ones = [mod for mod in listed(current - base) if outcome(without(current, [mod], needs)) != PASSED]
        proof = [current, *(without(current, [mod], needs) for mod in listed(current - base))]
        old = [key for key in dict.fromkeys(json.dumps(listed(mods)) for mods in proof) if not rows[key]["runs"]] if not open_ones else []
        if used + len(old) * repeat > runs:
            return answer(BUDGET, f"what earlier calls found out must be seen again before the set is called minimal: that takes {len(old) * repeat} runs in one call")
        for key in old:
            row = again(key, code)
            used += row["runs"]
            if row["outcome"] != rows[key]["outcome"]:
                return answer(CHANGED, f"a set of {len(row['mods'])} mods was {rows[key]['outcome']} in an earlier call and is {row['outcome']} now; ask again to start anew")
            rows[key] = row
    except _Spent:
        return answer(BUDGET, f"{used} of {runs} runs used") if rows else answer(BUDGET, "not even the full set could be tested")
    if open_ones:
        return answer(UNRESOLVED, "without these the failure was neither seen nor gone: " + ", ".join(open_ones), open_ones)
    return answer(MINIMAL)


class _Spent(Exception):
    """No runs are left for another set."""


def tester(run: OneRun, match: re.Pattern | None, repeat: int, unchanged: Callable[[], None] = lambda: None) -> Test:
    """`unchanged` raises when what is tested is no longer what was asked about: that answer is not kept."""
    def test(key: str, code: int | str | None) -> Row:
        mods: list[str] = json.loads(key)
        exits: list[tuple[int | str | None, str]] = []
        while len(exits) < repeat and (not exits or judge(exits, match, code) in (PASSED, FAILED)):
            exits.append(run(mods))
        unchanged()
        return {"mods": mods, "outcome": judge(exits, match, code), "runs": len(exits), "exit": exits[0][0], "said": exits[-1][1][-KEPT_OUTPUT:]}
    return test


def by_command(command: str, folder: Path, seconds: float) -> OneRun:
    """Runs the command where bridgeforge was started, with the path of a mod list in place of {enabled}."""
    if ENABLED not in command:
        raise MinimizeError(f"--run must hold {ENABLED}: the path of the enabled_mods.json to use")
    listing = folder / "enabled_mods.json"
    environment = {name: value for name, value in agent_environment().items() if name.upper() != NO_CURRENT_FOLDER.upper()}  # a script here may be named without its folder

    def run(mods: list[str]) -> tuple[int | None, str]:
        atomic_write_json(listing, {"enabledMods": mods})  # each time: the command may have changed it
        return run_to_end(command.replace(ENABLED, f'"{listing}"'), Path.cwd(), seconds, env=environment)
    return run


def error_texts(boot: dict) -> list[str]:
    """What each Fatal of a boot says, without what differs from one start to the next."""
    fatals = (boot.get("triage") or {}).get("fatal") or []
    texts = (" | ".join(str(each[key]) for key in ("message", "top_mod_frame") if each.get(key)) for each in fatals)
    return [re.sub(r"(@|0x)[0-9a-fA-F]{4,}\b|\bThread-\d+|(?<=\b[pt]id=)\d+", "*", text) for text in texts]


def error_text(boot: dict) -> str:
    """What stopped a boot: the last error on the screen, or the last Fatal in the log when the game ended by itself. A game that still ran logs errors that
    did not stop it, so without a dialog that could be read there is no answer."""
    triage = boot.get("triage") or {}
    texts, levels = error_texts(boot), [each.get("level") for each in triage.get("fatal") or []]
    shown = [text for text, level in zip(texts, levels, strict=True) if level == "DIALOG"]
    if triage.get("unknown_dialogs"):
        return ""
    return (shown or (texts if boot["status"] == "FAIL" else []) or [""])[-1]


def by_boot(rig: Path, seconds: float, bat: str | None, direct: object) -> OneRun:
    """Starts the game in the rig with the mods and waits for its main menu. A start that cannot be judged ends the whole search or is no answer."""
    from .boot_test import LAUNCH_NO_PROCESS, run_boot_test
    from .rig.default_launcher import launcher_for
    from .run_manifest import refuse_if_owned

    named = launcher_for(rig, bat)

    def run(mods: list[str]) -> tuple[int | str | None, str]:
        refuse_if_owned(rig, "minimize-mods")
        boot = run_boot_test(rig, mods, timeout=int(seconds), log_name=f"MINIMIZE-{hashlib.sha256(json.dumps(mods).encode()).hexdigest()[:8]}", bat_name=named, auto_click=True, direct=direct)
        if boot["status"] in ("REFUSED", LAUNCH_NO_PROCESS):
            raise MinimizeError(boot["reason"])
        if boot["status"] == "PASS":
            return 0, "\n".join(error_texts(boot))
        text = error_text(boot)
        seen = [f"{dialog['title']}: {dialog['message']}" for dialog in (boot.get("triage") or {}).get("unknown_dialogs") or []]
        return text or None, text or "\n".join([str(boot["reason"]), *seen])  # no error text: a slow start and a dialog nobody could read look the same
    return run


def read_mods(folder: Path, enabled: Path) -> tuple[list[str], dict[str, frozenset[str]], dict[str, str], list[str]]:
    """(the enabled ids in their order, what each needs, a stamp of each one's files, notes)."""
    folders: dict[str, Path] = {}
    for child in sorted(folder.iterdir()):
        mod = (read_mod_info(child) or {}).get("id") if child.is_dir() else None
        if isinstance(mod, str) and folders.setdefault(mod, child) != child:
            raise MinimizeError(f"two folders hold the mod {mod}: {folders[mod].name} and {child.name}")
    try:
        order = json.loads(enabled.read_text(encoding="utf-8-sig"))["enabledMods"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise MinimizeError(f"{enabled} is no enabled_mods.json: {error}") from None
    if not isinstance(order, list) or not order or not all(isinstance(mod, str) for mod in order) or len(set(order)) != len(order):
        raise MinimizeError(f"{enabled} must list each enabled mod once")
    if gone := [mod for mod in order if mod not in folders]:
        raise MinimizeError(f"enabled but not in {folder}: {', '.join(gone)}")
    needs, notes = {}, []
    for mod in order:
        declared = set(declared_dependencies(folders[mod]))
        needs[mod] = frozenset(declared & set(order))
        notes += [f"{mod} declares {other}, which is not enabled" for other in sorted(declared - set(order))]
    return order, needs, {mod: _stamp(folders[mod]) for mod in order}, notes


_LOG = re.compile(r"\.log(\.\d+)?$", re.IGNORECASE)


def _stamp(folder: Path) -> str:
    """Changes with any file of the mod that is written, added or taken away; the contents are not read. A log is no part of the mod: Prepatcher
    writes `logs/prepatcher.log` into its own folder at every start, which ended the first real search after one run (MINIMIZE-20261230)."""
    files = sorted((path.relative_to(folder).as_posix(), path.stat().st_size, path.stat().st_mtime_ns) for path in folder.rglob("*") if path.is_file() and not _LOG.search(path.name))
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()[:16]


def render(result: dict) -> str:
    lines = [f"{result['stop']}{': ' + result['why'] if result['why'] else ''}, {result['runs']} run(s) in this call", *(f"note: {note}" for note in result["notes"])]
    if result["stop"] != ENDS:
        kept = [mod for mod in result["mods"] if mod not in result["optional"]]
        lines.append(f"{len(result['mods'])} of {len(result['enabled'])} mods still fail: {', '.join(result['mods']) or 'none, it fails without mods'}")
        lines += [f"kept by --keep: {', '.join(kept)}"] if kept else []
    failed = next((row for row in result["tested"] if row["outcome"] == FAILED), None)
    if failed:
        lines.append(f"the failure: {failed['exit'] if isinstance(failed['exit'], str) else 'exit code ' + str(failed['exit']) + ' with ' + result['match']}")
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    from .probe.cmd_probe_group import _add_direct_args

    parser = subcommands.add_parser("minimize-mods", help="take mods out of a failing set, groups first, until none can go without the failure going too; libraries stay as long as a mod needs them; "
                                    "exit 0 only for a proved minimal set")
    parser.add_argument("mods_dir", type=Path, help="the folder with the mods")
    parser.add_argument("--enabled", type=Path, metavar="FILE", help="the failing set (default: enabled_mods.json in that folder)")
    parser.add_argument("--keep", action="append", default=[], metavar="ID", help="never take this mod out, nor what it needs")
    how = parser.add_mutually_exclusive_group(required=True)
    how.add_argument("--run", metavar="COMMAND", help="the test, run by the shell; 0 means passed. {enabled} is the path of the mod list to use; needs --match")
    how.add_argument("--boot", action="store_true", help="the test is a start of the game to its main menu, in the rig whose mods folder this is")
    parser.add_argument("--match", metavar="REGEX", help="with --run: what the output of this failure holds; a run that fails without it counts as another failure")
    parser.add_argument("--bat", metavar="NAME", help="with --boot: the rig's launcher (default: the one the rig's other runs use)")
    _add_direct_args(parser)
    parser.add_argument("--repeat", type=int, default=REPEAT, help=f"runs per set (default {REPEAT})")
    parser.add_argument("--runs", type=int, default=RUNS, help=f"runs this call may start in all (default {RUNS}); the same call again goes on")
    parser.add_argument("--minutes", type=float, default=MINUTES, help=f"stop one run after this long (default {MINUTES:.0f})")
    parser.add_argument("--to", type=Path, metavar="DIR", help="where the result goes (default: bridgeforge-state/minimize-mods)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="no line per tested set")


def _asked(args: argparse.Namespace, folder: Path) -> tuple[OneRun, re.Pattern | None]:
    from .probe.cmd_probe_group import _direct_from

    if args.repeat < 1 or args.runs < 1 or not 0 < args.minutes < float("inf"):
        raise MinimizeError("--repeat, --runs and --minutes must be above 0")
    if args.runs < args.repeat:
        raise MinimizeError("--runs must be --repeat or more: no set could be tested")
    direct = _direct_from(args)
    if args.boot:
        if args.match:
            raise MinimizeError("--match goes with --run; --boot compares the error text itself")
        if args.mods_dir.name != "mods":
            raise MinimizeError("--boot needs a rig's own mods folder")
        return by_boot(args.mods_dir.parent, args.minutes * 60, args.bat, direct), None
    if args.bat or direct:
        raise MinimizeError("--bat and --direct go with --boot")
    if not args.match:
        raise MinimizeError("--run needs --match: without it every failure would count as this one")
    try:
        return by_command(args.run, folder, args.minutes * 60), re.compile(args.match)
    except re.error as error:
        raise MinimizeError(f"--match: {error}") from None


def _rig_now(args: argparse.Namespace) -> dict:
    """What a start in the rig depends on beside the mods."""
    from .rig.default_launcher import launcher_for
    from .run_manifest import core_identity

    rig = args.mods_dir.parent
    bat = rig / launcher_for(rig, args.bat)
    return {"launcher": bat.name, "launcher_sha256": sha256_file(bat) if bat.is_file() else None, "core": core_identity(rig / "starsector-core"), "resolution": args.resolution, "client_top": args.client_top}


def _question(args: argparse.Namespace) -> tuple[dict, dict[str, frozenset[str]], list[str]]:
    """(everything an answer depends on, what each mod needs, notes)."""
    order, needs, stamps, notes = read_mods(args.mods_dir, args.enabled or args.mods_dir / "enabled_mods.json")
    return {"mods_dir": str(args.mods_dir), "enabled": order, "stamps": stamps, "keep": sorted(set(args.keep)), "run": args.run, "files": named_files(args.run, Path.cwd()) if args.run else {},
            "rig": _rig_now(args) if args.boot else None, "direct": args.direct, "match": args.match, "repeat": args.repeat, "minutes": args.minutes}, needs, notes


def _minimize(args: argparse.Namespace, work: Path, out: Path) -> dict:
    args.mods_dir = args.mods_dir.expanduser().resolve()
    if not args.mods_dir.is_dir():
        raise MinimizeError(f"{args.mods_dir} is no folder")
    run, match = _asked(args, work)
    asked, needs, notes = _question(args)
    order = asked["enabled"]
    if unknown := [mod for mod in args.keep if mod not in needs]:
        raise MinimizeError(f"--keep names what is not enabled: {', '.join(unknown)}")

    def unchanged() -> None:
        now = _question(args)[0]
        if parts := [part for part in asked if now[part] != asked[part]]:
            raise MinimizeError(f"changed during the search: {', '.join(parts)}; ask again")

    name = f"{len(order)}-mods-{hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()[:12]}"
    with Checkpoint(out / f"{name}.partial.jsonl", {"asked": name}) as saved:  # the name stands for all of it: a longer mod list is another question
        once = tester(run, match, args.repeat, unchanged)
        test = remembering(once, saved, max(1, args.runs // args.repeat), args.quiet, lambda key: f"{len(json.loads(key))} mods")
        result = {"schema_version": 1, **asked, "notes": notes, **minimize(order, needs, args.keep, test, runs=args.runs, repeat=args.repeat, again=once)}
        _distrust(result)
        result["written"] = str(atomic_write_json(out / f"{name}.json", result, indent=2))
        if result["stop"] != BUDGET:
            saved.finish()
    return result


def _distrust(result: dict) -> None:
    """An error text that a start which passed logged too does not say what stopped the others."""
    text = next((row["exit"] for row in result["tested"] if row["outcome"] == FAILED), None)
    if result["stop"] == MINIMAL and isinstance(text, str) and any(text in row["said"].splitlines() for row in result["tested"] if row["outcome"] == PASSED):
        result.update(stop=UNRESOLVED, why="a start that passed shows the same error text")


def run_cli(args: argparse.Namespace) -> int:
    from .paths import state_dir

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            result = _minimize(args, Path(folder).resolve(), args.to or state_dir() / "minimize-mods")
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            print(f"minimize-mods: {error}", file=sys.stderr)
            return 2
    print(json.dumps(result, indent=2) + "\n" if args.json else render(result), end="")
    print(f"written: {result['written']}", file=sys.stderr)
    return 0 if result["stop"] == MINIMAL else 1


__all__ = ["MinimizeError", "by_boot", "by_command", "error_text", "error_texts", "minimize", "read_mods", "render", "tester", "with_needs", "without"]
