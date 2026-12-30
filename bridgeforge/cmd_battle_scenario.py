"""The `battle-scenario` command (ROADMAP-3 128.2); what it does is in `battle_scenario.py`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .battle_scenario import ScenarioError, battles, compare, compare_lines, note_lines, play, put_back, read_battles, read_scenario
from .rig_guard import RigRefused
from .variant_battles import DEFAULT_BENCHMARK, build, write


def add_parser(subcommands) -> None:
    from .probe.cmd_probe_group import _add_direct_args

    command = subcommands.add_parser("battle-scenario", help="play fleet battles a JSON file describes in a rig (which fleets, which settings on the first ship, how many rounds) and compare the settings; never recorded as a mod's validation")
    sub = command.add_subparsers(dest="battle_command", required=True)
    check = sub.add_parser("check", help="read-only: can this scenario be staged? Names everything that is wrong")
    playing = sub.add_parser("play", help="install the battle mod, play the scenario unattended, put the rig's mod list back and compare the settings; leave the mouse and keyboard alone")
    back = sub.add_parser("put-back", help="after a run that was cut off: the rig's own mod list again, and no battle mod")
    summary = sub.add_parser("summary", help="read-only: compare the settings over the logs of one or more runs of a scenario")
    fits = sub.add_parser("from-variants", help="write a scenario from VoidSmith's legal-variants.json: its best fits, each in turn against the same benchmark fleets; plays nothing")
    fits.add_argument("report", type=Path, nargs="+", help="one or more legal-variants.json of one mod, for example before and after refining")
    fits.add_argument("--to", type=Path, required=True, help="the scenario file to write; an existing one is not replaced")
    fits.add_argument("--benchmark", default=DEFAULT_BENCHMARK, help="the fleets to fight (default: %(default)s)")
    fits.add_argument("--top", type=int, default=3, help="fits to take from each report, best predicted score first (default: 3)")
    fits.add_argument("--rounds", type=int, default=6, help="battles of each fit against each fleet (default: 6)")
    fits.add_argument("--hull", help="only fits of this hull; needed when the report has ships of several sizes")
    for one in (check, playing, summary):
        one.add_argument("scenario", type=Path)
    playing.add_argument("test_id", help="log name: writes <rig>/logs/<TESTID>.stdout.log")
    playing.add_argument("--bat", default="run-j25-direct.bat")
    playing.add_argument("--first-round", type=int, metavar="N", help="continue an earlier run's rounds: a round's number decides the side and the order (default: the file's)")
    _add_direct_args(playing)
    summary.add_argument("log", type=Path, nargs="+")
    check.add_argument("--rig", type=Path, help="also look for the mods, ships, hull mods and classes in this rig")
    for one in (playing, back, fits):
        one.add_argument("--rig", type=Path, required=True)
    for one in (check, playing, summary):
        one.add_argument("--json", action="store_true")


def _play(args: argparse.Namespace) -> int:
    from .probe.cmd_probe_group import _direct_from

    scenario = read_scenario(args.scenario, args.rig)
    if args.first_round is not None:
        if args.first_round < 0:
            raise ScenarioError("--first-round must be 0 or more")
        scenario = {**scenario, "first_round": args.first_round}
    print(f"{battles(scenario)} battles, at most {scenario['real_minutes']:g} minutes: leave the mouse and keyboard alone until they end.", file=sys.stderr)
    result = play(args.rig, scenario, args.test_id, bat=args.bat, direct=_direct_from(args))
    result["table"] = compare(result["battles"], scenario["settings"][0]["values"], set(scenario["settings"][0]["values"]))
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"{len(result['battles'])} of {result['planned']} battles played; log {result['log']}")
        print("\n".join([*(f"FAIL {line}" for line in result["failures"]), *([f"PROBLEM {result['problem']}"] if result["problem"] else []), *compare_lines(result["table"]), *note_lines(scenario)]))
    return 0 if len(result["battles"]) == result["planned"] and not result["problem"] and not result["failures"] else 1


def _summary(args: argparse.Namespace) -> int:
    scenario = read_scenario(args.scenario, None)
    first = scenario["settings"][0]["values"]
    logs = [log.resolve() for log in args.log]
    if len(set(logs)) < len(logs):
        raise ScenarioError("a log is named twice: its battles would count double")
    rows = [row for log in logs for row in read_battles(log.read_text(encoding="utf-8", errors="replace"))]
    table = compare(rows, first, set(first))
    print(json.dumps(table, indent=2, ensure_ascii=False) if args.json else "\n".join([f"{len(rows)} battles", *compare_lines(table), *note_lines(scenario)]))
    return 0 if rows else 1


def _check(args: argparse.Namespace) -> int:
    scenario = read_scenario(args.scenario, args.rig)
    print(json.dumps(scenario, indent=2, ensure_ascii=False) if args.json else f"{battles(scenario)} battles: {len(scenario['fleets'])} fleet(s), {len(scenario['settings'])} settings, "
          f"{scenario['rounds']} round(s)" + ("" if args.rig else "; without --rig no ship, hull mod or mod was looked for"))
    return 0


def _from_variants(args: argparse.Namespace) -> int:
    scenario = build(args.report, args.rig, benchmark=args.benchmark, top=args.top, rounds=args.rounds, hull=args.hull)
    path = write(scenario, args.to)
    try:
        full = read_scenario(path, args.rig)
    except BaseException:
        path.unlink()  # written a moment ago, and of no use
        raise
    print(f"{path}: {len(full['settings']) - 1} fit(s) and the benchmark's own ship, {battles(full)} battles, at most {full['real_minutes']:g} minutes. Nothing was played.")
    return 0


def _put_back(args: argparse.Namespace) -> int:
    print("The rig's own mod list is back." if put_back(args.rig) else "Nothing to put back.")
    return 0


def run_cli(args: argparse.Namespace) -> int:
    from .live.live_run import GameRefused

    try:
        return {"check": _check, "play": _play, "put-back": _put_back, "from-variants": _from_variants, "summary": _summary}[args.battle_command](args)
    except (ScenarioError, RigRefused, GameRefused, OSError, ValueError) as error:
        print(f"battle-scenario: {error}", file=sys.stderr)
        return 2
