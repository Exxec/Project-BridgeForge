"""Played balance battles as versioned records, each setting with a rating (ROADMAP-3 110.9 a).

A test mod logs one `BALANCE` line per battle: `...|BALANCE|limit=10 type=PURE salvo=30 turned=24 left=6`. A person writes
the target file: which numbers describe the battle, which one was measured, and where each rating ends. This command puts
the two together with the build that was played, so a later tool (VoidSmith) can learn from the record without the log.
It proposes nothing and changes no mod. Records name mods: they go under `bridgeforge-state/balance/`, which git ignores.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from .manifest_echo import MATCH, MISMATCH, echo_state
from .paths import state_dir
from .safeio import atomic_write_json

SCHEMA_VERSION = 1
RATINGS = ("weak", "balanced", "strong", "overtuned")  # each ends below its number in the target file
BEYOND = "beyond overtuned"
NOT_ENOUGH = "not enough battles"
FEW_BATTLES = 3  # below this many battles of one kind the spread is unknown, and the record says so
_LINE = re.compile(r"\|BALANCE\|(.+)$")
_PAIR = re.compile(r"(\w+)=(\S+)")
_BUILD = re.compile(r"Starting Starsector (\S+)")


class BalanceError(ValueError):
    pass


def _value(text: str) -> int | float | str:
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            continue  # not that kind of number: the next one, or the text itself
    return text


def read_numbers(text: str) -> dict:
    """The name=value words of a line; what is none is left out, unless `read_only_numbers` is asked."""
    return {key: _value(value) for key, value in _PAIR.findall(text)}


def read_only_numbers(text: str) -> dict:
    """As `read_numbers`, for a field that must hold nothing else: a name with a blank in it would lose its second half and be taken for another."""
    numbers = read_numbers(text)
    if len(numbers) != len(text.split()) or not all(_PAIR.fullmatch(word) for word in text.split()):
        raise BalanceError(f"write each as name=value, one word, each name once: {text}")
    return numbers


def read_targets(path: Path) -> dict:
    """The person's target file, checked: a rating from a half-written file would look as good as a real one."""
    try:
        targets = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise BalanceError(f"{path}: cannot read the target file: {error}") from error
    needed = {"schema_version", "subject", "mod", "measured", "out_of", "targets"}
    if not isinstance(targets, dict) or needed - set(targets):
        raise BalanceError(f"{path}: the target file needs {', '.join(sorted(needed))}")
    if targets["schema_version"] != SCHEMA_VERSION:
        raise BalanceError(f"{path}: schema_version {targets['schema_version']!r} is not {SCHEMA_VERSION}")
    if not isinstance(targets["targets"], list) or not targets["targets"]:
        raise BalanceError(f"{path}: 'targets' is empty")
    for row in targets["targets"]:
        ends = [row.get("below", {}).get(name) for name in RATINGS] if isinstance(row, dict) else []
        if not ends or not row.get("when") or not all(isinstance(end, (int, float)) for end in ends) or ends != sorted(set(ends)):
            raise BalanceError(f"{path}: each target needs 'when' and rising 'below' numbers for {', '.join(RATINGS)}: {row}")
    if len({frozenset(row["when"]) for row in targets["targets"]}) != 1:
        raise BalanceError(f"{path}: every 'when' must name the same numbers")
    return targets


def read_battles(text: str, targets: dict, run_id: str) -> list[dict]:
    """One entry per BALANCE line: the settings under test, the battle, and the measured share."""
    battle_keys = set(targets["targets"][0]["when"]) | {targets["out_of"]}
    battles = []
    for line in text.split("\n"):
        found = _LINE.search(line.rstrip("\r"))
        if not found:
            continue
        numbers = read_numbers(found[1])
        measured, whole = numbers.get(targets["measured"]), numbers.get(targets["out_of"])
        if battle_keys - set(numbers) or not isinstance(measured, (int, float)) or not isinstance(whole, (int, float)) or whole <= 0:
            raise BalanceError(f"{run_id}: this BALANCE line lacks a number the target file names: {found[1]}")
        results = {targets["measured"], *targets.get("also_measured", [])}
        battles.append({"run_id": run_id,
                        "settings": {key: value for key, value in numbers.items() if key not in battle_keys | results},
                        "battle": {key: numbers[key] for key in sorted(battle_keys)},
                        "measured": {key: numbers[key] for key in sorted(results) if key in numbers},
                        "share": round(measured / whole, 4)})
    return battles


def rate(share: float, below: dict) -> str:
    return next((name for name in RATINGS if share < below[name]), BEYOND)


def summarise(battles: list[dict], targets: dict) -> list[dict]:
    """A rating for each setting. The strongest of its battles decides; a target nobody played leaves it unrated."""
    order = (*RATINGS, BEYOND)
    settings = {json.dumps(b["settings"], sort_keys=True): b["settings"] for b in battles}
    rows = []
    for setting in settings.values():
        parts = []
        for target in targets["targets"]:
            shares = [b["share"] for b in battles if b["settings"] == setting and all(b["battle"].get(k) == v for k, v in target["when"].items())]
            mean = sum(shares) / len(shares) if shares else None
            parts.append({"when": target["when"], "battles": len(shares), "share": None if mean is None else round(mean, 4),
                          "lowest": min(shares, default=None), "highest": max(shares, default=None),
                          "rating": NOT_ENOUGH if mean is None else rate(mean, target["below"])})
        complete = all(part["battles"] for part in parts)
        rows.append({"settings": setting, "targets": parts,
                     "rating": max((p["rating"] for p in parts), key=order.index) if complete else NOT_ENOUGH,
                     "few_battles": any(part["battles"] < FEW_BATTLES for part in parts)})
    return rows


def read_run(log: Path, targets: dict) -> tuple[dict, list[dict]]:
    """What was played and its battles."""
    run, text = played_run(log, targets["mod"])
    battles = read_battles(text, targets, run["run_id"])
    if not battles:
        raise BalanceError(f"{run['run_id']}: the log has no BALANCE line")
    return run, battles


def played_run(log: Path, mod_id: str) -> tuple[dict, str]:
    """The build, the mod's exact files and whether the run finished, and the log's text."""
    if not log.name.endswith(".stdout.log"):
        raise BalanceError(f"{log}: expected a rig log named <TESTID>.stdout.log")
    run_id = log.name.removesuffix(".stdout.log")
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
        manifest = json.loads((log.parent / f"{run_id}.manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BalanceError(f"{run_id}: cannot read the log or its manifest: {error}") from error
    mod = next((entry for entry in manifest.get("enabled", []) if entry.get("id") == mod_id), None)
    if mod is None:
        raise BalanceError(f"{run_id}: the mod {mod_id} was not enabled in this run")
    if manifest.get("run_id", run_id) != run_id:
        raise BalanceError(f"{run_id}: the manifest beside the log is of run {manifest['run_id']}")
    echo, problem = echo_state(text, str(manifest.get("manifest_id")))
    if echo == MISMATCH:
        raise BalanceError(f"{run_id}: {problem}")
    build = _BUILD.search(text)
    # Every other enabled mod counts too: a second mod can change how a battle goes (106.3, D8).
    others = {str(entry.get("id")): entry.get("staged_sha256") for entry in manifest["enabled"] if entry is not mod}
    finished = (log.parent / f"{run_id}.completed.json").is_file()
    return {"run_id": run_id, "manifest_id": manifest.get("manifest_id"), "played": manifest.get("created_at"), "finished": finished,
            "game": build[1] if build else "unknown", "mod_sha256": mod.get("staged_sha256"),
            "manifest_echo": echo, "other_mods": others, "probe_config_sha256": (manifest.get("runtime") or {}).get("probe_config_sha256")}, text


def build_record(logs: list[Path], targets: dict) -> dict:
    runs, battles = [], []
    for log in logs:
        run, found = read_run(log, targets)
        runs.append(run)
        battles += found
    if len({run["run_id"] for run in runs}) != len(runs):
        raise BalanceError("the same run was given twice; its battles would count double")
    if len({(run["game"], run["mod_sha256"]) for run in runs}) != 1:
        raise BalanceError("these runs played different builds of the game or the mod; make one record for each")
    first = runs[0]
    for run in runs[1:]:
        differing = sorted(key for key in set(first["other_mods"]) | set(run["other_mods"]) if first["other_mods"].get(key, "") != run["other_mods"].get(key, ""))
        if differing:
            raise BalanceError(f"{first['run_id']} and {run['run_id']} ran with different other mods ({', '.join(differing)}); make one record for each")
        if first["probe_config_sha256"] != run["probe_config_sha256"]:
            raise BalanceError(f"{first['run_id']} and {run['run_id']} ran with different probe settings; make one record for each")
    return {"schema_version": SCHEMA_VERSION, "kind": "balance-record", "subject": targets["subject"], "mod": targets["mod"], "game": runs[0]["game"],
            "mod_sha256": runs[0]["mod_sha256"], "runs": runs, "targets": targets, "ratings": summarise(battles, targets), "battles": battles}


def _identity(record: dict) -> list:
    """What makes it the same record: the runs in any order, the subject and the target file but for its `basis`, which is a remark."""
    return [sorted((str(run["run_id"]), str(run["manifest_id"])) for run in record["runs"]), record["subject"], {key: value for key, value in record["targets"].items() if key != "basis"}]


def _continues(old: list[dict], new: list[dict]) -> bool:
    """Whether each run's stored battles are the first ones it has now; the order in which the runs were given does not matter."""
    def of(battles: list[dict], run_id: str) -> list[dict]:
        return [battle for battle in battles if battle["run_id"] == run_id]

    return all(of(old, run_id) == of(new, run_id)[:len(of(old, run_id))] for run_id in {battle["run_id"] for battle in old})


def record_path(folder: Path, record: dict) -> Path:
    """Where the record goes. Two subjects, or new thresholds, of one run are two records: named by run alone the second replaced the
    first, which a verdict may quote (106.3, D8). The record of the same runs, subject and targets keeps its file, also one named the old way."""
    for path in sorted(folder.glob("*.json")):
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            same = old.get("kind") == "balance-record" and _identity(old) == _identity(record)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # not a balance record: a target file, or something else in the folder
        if not same:
            continue
        if old["game"] != record["game"] or old["mod_sha256"] != record["mod_sha256"] or not _continues(old["battles"], record["battles"]):
            raise BalanceError(f"{path} holds other battles for these runs; move it away first if the new record is the right one")
        return path
    slug = re.sub(r"[^A-Za-z0-9]+", "-", str(record["subject"])).strip("-").lower()
    digest = hashlib.sha256(json.dumps([record["subject"], record["targets"]], sort_keys=True).encode("utf-8")).hexdigest()[:8]
    path = folder / f"{'+'.join(run['run_id'] for run in record['runs'])}.{slug}.{digest}.json"
    if path.exists():
        raise BalanceError(f"{path} exists and is not this record; it is not replaced")
    return path


def setting_name(numbers: dict) -> str:
    return ", ".join(f"{key} {value}" for key, value in numbers.items()) or "as shipped"


def render_text(record: dict) -> str:
    lines = [f"{record['subject']} on {record['game']}: {len(record['battles'])} battle(s) in {len(record['runs'])} run(s)"]
    lines += [f"  {run['run_id']} did not finish: its battles count, but some may be missing" for run in record["runs"] if not run["finished"]]
    lines += [f"  {run['run_id']}: the log does not name its manifest, so that they belong together is not proven" for run in record["runs"] if run["manifest_echo"] != MATCH]
    for row in record["ratings"]:
        parts = [f"{setting_name(part['when'])}: " + ("not played" if part["share"] is None else f"{part['share']:.0%}") for part in row["targets"]]
        lines.append(f"  {row['rating'].upper():<18} {setting_name(row['settings'])} ({'; '.join(parts)}){' [few battles]' if row['few_battles'] else ''}")
    return "\n".join(lines) + "\n"


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("balance-record", help="turn the BALANCE lines of played battles into one versioned record with a rating per setting; proposes and changes nothing")
    parser.add_argument("logs", nargs="+", type=Path, metavar="LOG", help="a rig log, <TESTID>.stdout.log, with its manifest beside it; several runs of one build may be combined")
    parser.add_argument("--targets", type=Path, required=True, help="the target file a person wrote: what was measured and where each rating ends")
    parser.add_argument("--to", type=Path, help="folder for the record (default: bridgeforge-state/balance)")
    parser.add_argument("--json", action="store_true", help="print the record instead of the summary")


def run_cli(args: argparse.Namespace) -> int:
    try:
        record = build_record(args.logs, read_targets(args.targets))
        folder = args.to or state_dir() / "balance"
        folder.mkdir(parents=True, exist_ok=True)
        path = atomic_write_json(record_path(folder, record), record, indent=2)
    except BalanceError as error:
        print(f"balance-record: {error}", file=sys.stderr)
        return 2
    print(json.dumps(record, indent=2) + "\n" if args.json else render_text(record) + f"Record: {path}\n", end="")
    return 0
