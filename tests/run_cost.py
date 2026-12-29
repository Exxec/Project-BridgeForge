"""What the long commands cost, cold and resumed, against their own history on this machine (ROADMAP-3 108.3).

    python tests/run_cost.py [--command done-audit] [--repeat 3] [--log FILE] [--note "why"]
    python tests/run_cost.py --make-corpus DIR --from DATA_ROOT [--sample 24]
    python tests/run_cost.py --corpus DIR --log FILE

One measurement runs the command twice over the same collection: once from nothing (cold), and once killed when half of its mods are
in the checkpoint and then started again (resumed). It records the time of each, the highest memory of the command and its workers
together, and the repeated work: a mod the checkpoint already held, or one done twice in the same run.

The collection is eight invented mods, or a fixed copy of real ones made once with --make-corpus: the commands write beside what they
read, so they never run on `Done/` itself, and a collection that changed would measure the change. Such a copy and its log hold other
people's mods and their names: keep both on this machine.

A time or a memory figure is compared only with rows of the same machine, Python, command, workers and collection, and only once
there are MIN_HISTORY of them. Until then the result says how many are missing and judges nothing. A row that was above its limit does not count as
usual afterwards, so a lasting slowdown stays an alert until a person starts a new history from it with --accept. Repeated work needs no history: it is always
a fault. Exit code 1 for a figure above its limit or for repeated work, 2 when the command itself failed or could not be stopped half-way.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil

if __package__ in (None, ""):  # started as a file, not as tests.run_cost
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bridgeforge.jsonl_log import append_record, read_records
from bridgeforge.report_status import closed_archive_status
from tests.run_interrupted import COMMANDS, FROM_CHECKPOINT, JOBS, REPO, TRIES, Failure, await_no_children, commit, make_collection, records

MIN_HISTORY = 5
HISTORY = 20  # the newest rows; an old machine state should not hold the limit up for ever
SAMPLE_EVERY = 0.05
RUN_LIMIT = 3600.0
DONE_ITEM = re.compile(r"^\[\d+/\d+\] (.+?): ", re.M)
SAME = ("host", "system", "python", "command", "jobs", "corpus")
FIGURES = {"cold_seconds": ("s", 0.5), "resumed_seconds": ("s", 0.5), "peak_mb": ("MB", 30.0)}  # unit, and a rise too small to matter
MARKS = ("Done", "In operation")
RESULTS = ("DONE_AUDIT.", "FINDING_STATS.")
MADE_HERE = "COST_CORPUS.txt"  # only a folder holding this file is measured: the commands write into it


def tree_memory(process: psutil.Process) -> int:
    """Bytes held by the command and every process below it now."""
    total = 0
    try:
        family = [process, *process.children(recursive=True)]
    except psutil.Error:
        return 0
    for member in family:
        try:
            total += member.memory_info().rss
        except psutil.Error:  # it ended between the two calls
            continue
    return total


def run(line: list[str], checkpoint: Path, stop_at: int | None = None) -> dict:
    """Run the command to its end, or kill it once `stop_at` mods are in its checkpoint: seconds, peak memory, progress lines, killed."""
    with tempfile.TemporaryFile() as said:
        started = time.monotonic()
        process = subprocess.Popen(line, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said, start_new_session=os.name != "nt")
        watched, peak, killed = psutil.Process(process.pid), 0, False
        while process.poll() is None:
            peak = max(peak, tree_memory(watched))
            if stop_at is not None and len(records(checkpoint)) >= stop_at:
                process.kill()
                process.wait()
                killed = checkpoint.is_file()  # gone: it had just finished
                break
            if time.monotonic() - started > RUN_LIMIT:
                process.kill()
                raise Failure(f"still running after {RUN_LIMIT:.0f} s")
            time.sleep(SAMPLE_EVERY)
        seconds = time.monotonic() - started
        said.seek(0)
        text = said.read().decode("utf-8", "replace").replace("\r\n", "\n")  # a pipe on Windows: `$` does not match before "\r"
    if killed:
        await_no_children(process.pid)
    elif process.returncode:
        raise Failure(f"exit code {process.returncode}: {text.strip()[-600:]}")
    return {"seconds": seconds, "peak": peak, "text": text, "killed": killed}


def forget_results(root: Path) -> None:
    """Remove what a command wrote, so the next run starts from nothing. By name: in a real `Done` the archives lie beside the results."""
    for folder in (root / "Done", root / "out"):
        for path in sorted(folder.glob("*")):
            if path.is_file() and path.name.startswith(RESULTS):
                path.unlink()
    (root / "out").mkdir(exist_ok=True)


def twice(text: str) -> list[str]:
    """Mods one run reported more than once."""
    names = DONE_ITEM.findall(text)
    return sorted({name for name in names if names.count(name) > 1})


def never_reused(checkpoint: Path) -> set[str]:
    """Mods the commands look at again on purpose, at no cost: an archive the owner closed and a workspace that could not be scanned."""
    found = read_records(checkpoint).records
    return {str(row["key"]) for row in found if isinstance(row.get("value"), dict) and (row["value"].get("closed") or "unscanned" in row["value"])}


def measure(name: str, root: Path, jobs: int = JOBS) -> dict:
    """One cold and one interrupted run: the figures of a history row."""
    command = COMMANDS[name]
    line, checkpoint = [*command.line(name, root)[:-1], str(jobs)], root / command.checkpoint
    forget_results(root)
    cold = run(line, checkpoint)
    mods = len(set(DONE_ITEM.findall(cold["text"])))
    if not mods:
        raise Failure("the command reported no mod")
    row = {"mods": mods, "cold_seconds": round(cold["seconds"], 2), "peak_mb": round(cold["peak"] / 2**20, 1), "resumed_seconds": None, "reused": None}
    repeated = twice(cold["text"])
    for _attempt in range(TRIES):  # a fast machine can finish before the kill
        forget_results(root)
        if not run(line, checkpoint, stop_at=max(1, mods // 2))["killed"]:
            continue
        kept = set(records(checkpoint)) - never_reused(checkpoint)
        resumed = run(line, checkpoint)
        reused = set(FROM_CHECKPOINT.findall(resumed["text"]))
        row |= {"resumed_seconds": round(resumed["seconds"], 2), "reused": len(reused)}
        repeated += sorted((kept - reused) | set(twice(resumed["text"])))
        break
    forget_results(root)
    return {**row, "repeated": repeated}


def limit(values: list[float], least: float) -> float:
    """The highest value that is still usual: the median and four spreads, never less than a fifth or `least` above the median. The spread is the
    median distance from the median, which one odd run does not move."""
    middle = statistics.median(values)
    spread = 1.4826 * statistics.median(abs(value - middle) for value in values)
    return middle + max(4 * spread, middle / 5, least)


def judge(row: dict, history: list[dict]) -> tuple[list[str], list[str]]:
    """(alerts, notes) for one new row against the earlier rows of the same setup."""
    same = [old for old in history if all(old.get(key) == row[key] for key in SAME)]
    accepted = max((index for index, old in enumerate(same) if old.get("accepted")), default=0)
    same = [old for old in same[accepted:] if old.get("accepted") or not old.get("alerts")][-HISTORY:]
    alerts, notes = [], []
    if row["repeated"]:
        alerts.append(f"{len(row['repeated'])} mod(s) done again though already finished: {', '.join(row['repeated'][:5])}")
    for figure, (unit, least) in FIGURES.items():
        values = [old[figure] for old in same if isinstance(old.get(figure), (int, float))]
        if row[figure] is None:
            notes.append(f"{figure}: not measured, the command finished before it could be stopped")
        elif len(values) < MIN_HISTORY:
            notes.append(f"{figure}: {row[figure]} {unit}; {MIN_HISTORY - len(values)} more run(s) needed before it can be judged")
        else:
            top, middle = limit(values, least), statistics.median(values)
            text = f"{figure}: {row[figure]} {unit}, usually {middle:.1f}, limit {top:.1f} ({len(values)} runs)"
            (alerts if row[figure] > top else notes).append(text)
    return alerts, notes


def fingerprint(root: Path) -> str:
    """One hash over the names and bytes of the collection's mods, without what the commands write."""
    digest = hashlib.sha256()
    for mark in MARKS:
        for folder in sorted(p for p in (root / mark).iterdir() if p.is_dir()):
            for path in sorted(p for p in folder.rglob("*") if p.is_file()):
                digest.update(path.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


def even_sample(names: list[str], wanted: int) -> list[str]:
    """`wanted` of the names, spread evenly over the list, always the same ones."""
    return names if wanted >= len(names) else [names[index * len(names) // wanted] for index in range(wanted)]


def measurable(folder: Path, mark: str) -> bool:
    """Not an archive the owner closed or a workspace without a mod: the commands do no work for those, and too many stop `finding-stats`."""
    return closed_archive_status(folder) is None if mark == "Done" else (folder / "working" / "mod_info.json").is_file()


def _links(folder: str, names: list[str]) -> set[str]:
    """Junctions and symlinks are left out: one may lead to a game install."""
    return {name for name in names if os.path.islink(os.path.join(folder, name)) or os.path.isjunction(os.path.join(folder, name))}


def make_corpus(source: Path, target: Path, sample: int) -> int:
    """Copy a sample of the real mods to a new folder; the number copied. The source is only read; a folder that cannot be read is named."""
    if target.exists():
        raise Failure(f"{target} exists; a collection is made once and then stays as it is")
    if source.resolve() in [target.resolve(), *target.resolve().parents]:
        raise Failure("the copy must lie outside the folder it is taken from")
    copied = 0
    for mark in MARKS:
        found = sorted(p.name for p in (source / mark).iterdir() if p.is_dir() and not p.name.startswith("_") and measurable(p, mark))
        (target / mark).mkdir(parents=True)
        for name in even_sample(found, sample):
            try:
                shutil.copytree(source / mark / name, target / mark / name, ignore=_links)
                copied += 1
            except (OSError, shutil.Error) as exc:
                shutil.rmtree(target / mark / name, ignore_errors=True)
                print(f"left out {mark}/{name}: {str(exc)[:160]}", file=sys.stderr)
    (target / MADE_HERE).write_text("A fixed copy for tests/run_cost.py. It holds other people's mods: do not publish it.\n", encoding="utf-8")
    return copied


def session(names: list[str], root: Path, corpus: str, args: argparse.Namespace) -> int:
    history = read_records(args.log).records if args.log else []
    alerts = unmeasured = 0
    for number in range(1, args.repeat + 1):
        for name in names:
            row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit(), "host": platform.node(), "system": platform.system(),
                   "python": ".".join(platform.python_version_tuple()[:2]), "command": name, "jobs": args.jobs, "corpus": corpus, "note": args.note, **measure(name, root, args.jobs)}
            found, notes = judge(row, history)
            row |= {"alerts": found, "accepted": args.accept, "judged": not any("more run(s) needed" in note or "not measured" in note for note in notes)}
            unmeasured += row["resumed_seconds"] is None
            history.append(row)
            if args.log:
                append_record(args.log, row)
            alerts += bool(found)
            print(f"[{number}/{args.repeat}] {'ALERT' if found else 'NOT MEASURED' if row['resumed_seconds'] is None else 'ok'} {name}: {row['mods']} mods, {row['reused']} reused after the stop", flush=True)
            for text in (*found, *notes):
                print(f"    {text}", flush=True)
    return 1 if alerts else 2 if unmeasured else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="time and memory of the long commands, cold and resumed, against their own history")
    parser.add_argument("--command", action="append", choices=sorted(COMMANDS))
    parser.add_argument("--repeat", type=int, default=1, help="measurements of each command")
    parser.add_argument("--jobs", type=int, default=JOBS)
    parser.add_argument("--corpus", type=Path, metavar="DIR", help="a fixed collection made with --make-corpus (default: invented mods)")
    parser.add_argument("--log", type=Path, metavar="FILE", help="the history: read for the limits, and each measurement is added")
    parser.add_argument("--note", default="", help="kept with each measurement")
    parser.add_argument("--accept", action="store_true", help="this level is the usual one from now on: judge later rows only against this one and those after it")
    parser.add_argument("--make-corpus", type=Path, metavar="DIR", help="only copy a sample of real mods to this new folder")
    parser.add_argument("--from", dest="source", type=Path, metavar="DATA_ROOT", help="where Done and In operation are")
    parser.add_argument("--sample", type=int, default=24, help="mods taken from each of the two folders")
    args = parser.parse_args(argv)
    if min(args.repeat, args.jobs, args.sample) < 1:
        parser.error("--repeat, --jobs and --sample must be at least 1")
    try:
        if args.make_corpus:
            if not args.source:
                parser.error("--make-corpus needs --from")
            print(f"{make_corpus(args.source, args.make_corpus, args.sample)} mod(s) copied to {args.make_corpus}")
            return 0
        names = args.command or sorted(COMMANDS)
        if args.corpus:
            if not (args.corpus / MADE_HERE).is_file():
                parser.error(f"{args.corpus} was not made with --make-corpus; the commands write into the folder they measure")
            return session(names, args.corpus.resolve(), fingerprint(args.corpus), args)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = Path(folder).resolve() / "mods"
            make_collection(root)
            return session(names, root, "invented", args)
    except Failure as failure:
        print(f"FAILED: {failure}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
