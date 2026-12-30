"""A person's verdict on a setting that was played: too weak, right or too strong (ROADMAP-3 110.9 b).

A rating only says where a number falls between thresholds that were guessed. The verdict says how it felt to play, and where
the two disagree the thresholds, not the person, are the likely error. Verdicts are appended, never changed: a person who
thinks again gives a new one, and the newest counts. No threshold and no mod is changed here.

A playtest mod can take the verdict in the game (129.1): each key press logs one line,
`PLAYTEST|VERDICT|too-weak|mark=Lance fleet=MIXED|turned=12 uses=3`, and `--from-log` turns the run's lines into verdicts.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from .balance_record import BEYOND, NOT_ENOUGH, SCHEMA_VERSION, BalanceError, played_run, read_numbers, read_only_numbers, setting_name
from .jsonl_log import append_record, read_records
from .paths import state_dir

VERDICTS_FILE = "VERDICTS.jsonl"
# Owner, 2026-12-28: "overtuned which is Too strong but not impossible".
AGREES = {"too-weak": ("weak",), "right": ("balanced", "strong"), "too-strong": ("overtuned", BEYOND)}
_PLAYTEST = re.compile(r"\bPLAYTEST\|VERDICT\|([^|]*)\|([^|]*)\|([^|]*)$")
KEY_PRESSED = "pressed a key while playing"


def read_record(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BalanceError(f"{path}: cannot read the balance record: {error}") from error
    if not isinstance(record, dict) or record.get("kind") != "balance-record" or record.get("schema_version") != SCHEMA_VERSION:
        raise BalanceError(f"{path}: not a balance record of version {SCHEMA_VERSION}")
    return record


def _pairs(words: list[str], option: str) -> dict[str, str]:
    pairs = dict(word.split("=", 1) for word in words if "=" in word)
    if len(pairs) != len(words):
        raise BalanceError(f"{option}: write each as name=value, each name once: {' '.join(words)}")
    return pairs


def _matches(numbers: dict, wanted: dict[str, str]) -> bool:
    return all(name in numbers and str(numbers[name]).casefold() == value.casefold() for name, value in wanted.items())


def make_verdict(record: dict, setting: list[str], when: list[str], verdict: str, by: str, words: str, today: str | None = None) -> dict:
    """The verdict as one line for the file, or BalanceError when it is not clear which played setting it is about."""
    if not by.strip() or not words.strip():
        raise BalanceError("a verdict needs who gave it and what they said")
    wanted = _pairs(setting, "--setting")
    rows = [row for row in record["ratings"] if _matches(row["settings"], wanted)]
    if len(rows) != 1:
        raise BalanceError(f"--setting {' '.join(setting)} fits {len(rows)} played settings; the record has: {'; '.join(setting_name(row['settings']) for row in record['ratings'])}")
    row, battle = rows[0], _pairs(when, "--when")
    parts = [part for part in row["targets"] if _matches(part["when"], battle)]
    if when and len(parts) != 1:
        raise BalanceError(f"--when {' '.join(when)} fits {len(parts)} of the record's battles: {'; '.join(setting_name(part['when']) for part in row['targets'])}")
    if not any(part["battles"] for part in parts):
        raise BalanceError(f"{setting_name(row['settings'])} was not played in that battle, so there is nothing to judge")
    rating = parts[0]["rating"] if when else row["rating"]
    return {"schema_version": SCHEMA_VERSION, "date": today or date.today().isoformat(), "subject": record["subject"], "mod": record["mod"], "mod_sha256": record["mod_sha256"],
            "game": record["game"], "runs": [run["run_id"] for run in record["runs"]], "settings": row["settings"], "when": parts[0]["when"] if when else None,
            "verdict": verdict, "by": by.strip(), "words": words.strip(), "rating": rating,
            "shares": [{"when": part["when"], "share": part["share"], "battles": part["battles"]} for part in parts],
            "agrees": None if rating == NOT_ENOUGH else rating in AGREES[verdict]}


def playtest_verdicts(log: Path, mod: str, subject: str, by: str, today: str | None = None) -> list[dict]:
    """The key presses of a playtest as verdicts, one for each setting: whoever presses again in the same run has corrected it."""
    if not by.strip() or not subject.strip():
        raise BalanceError("a verdict needs --by (who played) and --subject (what was judged)")
    run, text = played_run(log, mod)
    found: dict[str, dict] = {}
    for line in text.split("\n"):
        pressed = _PLAYTEST.search(line.rstrip("\r"))
        if not pressed:
            continue
        said, settings = pressed[1], read_only_numbers(pressed[2])
        if said not in AGREES or not settings:
            raise BalanceError(f"{run['run_id']}: this PLAYTEST line names no verdict or no setting: {pressed[0]}")
        found[json.dumps(settings, sort_keys=True)] = {
            "schema_version": SCHEMA_VERSION, "date": today or str(run["played"] or date.today().isoformat())[:10], "played": run["played"], "subject": subject.strip(), "mod": mod,
            "mod_sha256": run["mod_sha256"], "game": run["game"], "runs": [run["run_id"]], "settings": settings, "when": None, "verdict": said, "by": by.strip(),
            "words": KEY_PRESSED, "rating": NOT_ENOUGH, "shares": [], "measured": read_numbers(pressed[3]), "agrees": None}
    if not found:
        raise BalanceError(f"{run['run_id']}: no verdict key was pressed in this run")
    return list(found.values())


def _add_new(path: Path, verdicts: list[dict]) -> list[dict]:
    """Append what the file does not have yet: reading one log twice must not count its verdicts twice."""
    known = read_records(path)[0]
    new = [verdict for verdict in verdicts if verdict not in known]
    for verdict in new:
        append_record(path, verdict)
    return new


def _within_a_day(verdicts: list[dict]) -> list[dict]:
    """Those with a time of play in its order, in the places of the file they had together; the others stay where they are."""
    timed = iter(sorted((v for v in verdicts if v.get("played")), key=lambda v: str(v["played"])))
    return [next(timed) if v.get("played") else v for v in verdicts]


def newest(verdicts: list[dict]) -> list[dict]:
    """The last verdict of each person on each setting and battle of one build of the mod and of the game: by when it was given or played, not by
    which log was read last. Of one day, the one with a time counts by it, and the later line of the file decides the rest."""
    day_of = [(str(v.get("date") or ""), v) for v in verdicts]  # one without a day is the oldest
    verdicts = [v for day in sorted({day for day, _ in day_of}) for v in _within_a_day([v for each, v in day_of if each == day])]
    kept = {json.dumps([v.get(key) for key in ("subject", "game", "mod_sha256", "settings", "when", "by")], sort_keys=True): v for v in verdicts}
    return list(kept.values())


def verdict_text(verdict: dict) -> str:
    battle = f" ({setting_name(verdict['when'])})" if verdict["when"] else ""
    ends = {True: "they agree", False: "THEY DISAGREE: the thresholds in the target file may be wrong", None: "too few battles for a rating"}
    return (f"{verdict['subject']} on {verdict['game']}, {setting_name(verdict['settings'])}{battle}: {verdict['by']} says {verdict['verdict'].replace('-', ' ')}, rated "
            f"{verdict['rating']}; {ends[verdict['agrees']]}. \"{verdict['words']}\" ({verdict['date']})")


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("balance-verdict", help="record what a person who played a setting said about it (too weak, right, too strong), beside its rating; or list the verdicts")
    parser.add_argument("record", nargs="?", type=Path, help="the balance record (balance-record's JSON file) the setting is in; leave it out to list the verdicts")
    parser.add_argument("--setting", nargs="+", default=[], metavar="NAME=VALUE", help="which played setting, for example limit=10 type=PURE")
    parser.add_argument("--when", nargs="+", default=[], metavar="NAME=VALUE", help="only for this battle, for example salvo=30 (default: the setting as a whole)")
    parser.add_argument("--verdict", choices=tuple(AGREES))
    parser.add_argument("--by", default="", help="who played it and said so")
    parser.add_argument("--words", default="", help="their own words; a verdict nobody gave must not be written")
    parser.add_argument("--from-log", type=Path, metavar="LOG", help="take the verdicts from the key presses in a playtest's rig log (<TESTID>.stdout.log); needs --mod, --subject and --by")
    parser.add_argument("--mod", default="", help="with --from-log: the id of the mod that was judged")
    parser.add_argument("--subject", default="", help="with --from-log: what was judged, as the balance record names it")
    parser.add_argument("--to", type=Path, help="folder of the verdicts (default: bridgeforge-state/balance)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")


def run_cli(args: argparse.Namespace) -> int:
    path = (args.to or state_dir() / "balance") / VERDICTS_FILE
    try:
        if args.from_log:
            if args.record or args.verdict or args.setting or args.when or args.words:
                raise BalanceError("--from-log takes the setting and the verdict from the log: leave out the record, --setting, --when, --verdict and --words")
            shown = _add_new(path, playtest_verdicts(args.from_log, args.mod, args.subject, args.by))
            if not shown:
                print("The verdicts of this run are recorded already.")
                return 0
        elif args.record is None:
            if args.verdict or args.setting:
                raise BalanceError("name the balance record the setting is in")
            found, unreadable = read_records(path)
            shown = newest(found)
            if unreadable:
                print(f"balance-verdict: {unreadable} line(s) of {path} cannot be read and are left out", file=sys.stderr)
        else:
            if not args.verdict:
                raise BalanceError("--verdict is missing: too-weak, right or too-strong")
            shown = [make_verdict(read_record(args.record), args.setting, args.when, args.verdict, args.by, args.words)]
            append_record(path, shown[0])
    except (BalanceError, OSError) as error:
        print(f"balance-verdict: {error}", file=sys.stderr)
        return 2
    print(json.dumps(shown, indent=2, ensure_ascii=False) if args.json else "\n".join(map(verdict_text, shown)) or "No verdict yet.")
    return 0
