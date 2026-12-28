"""Kill long commands at chosen moments and resume them: the result must be the one of a run nobody interrupted (ROADMAP-3 108.2).

    python tests/run_interrupted.py [--seed N] [--command done-audit] [--rounds 2] [--keep DIR]
    python tests/run_interrupted.py --replay DIR/1-done-audit-torn

Each round makes its own small collection of invented mods, starts the real command with worker processes, and kills it (no warning,
no clean-up) at one of these stop points:

- start:    the checkpoint exists and holds no record yet
- between:  after some records
- torn:     as between, and the last record is then cut at a random byte, as a write stopped half-way leaves it
- last:     after the last record, while the workers shut down and before the result is written
- changed:  as between, and one finished mod then gets other content

It checks that no worker outlives the kill, that the resumed run reuses every whole record of an unchanged mod and no other, and that
every file it leaves (the results too) equals what a clean run over the same content leaves, so no half-written file stays behind.
A failure prints the seed, the stop point and the difference. The weekly workflow runs it with a new seed; the seed repeats the choices,
not the timing of the workers. So `--keep` saves the half-finished state of a failed round (108.4), with the round's folder and the
checkout written as <ROOT> and <REPO>, and resumes that copy once: REPRO.json says whether it fails the same way. Exit code 1 when a round fails, or when the command was never caught running.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODS = 8
JOBS = 3
STOP_POINTS = ("start", "between", "torn", "last", "changed")
TRIES = 4  # a fast machine can finish before the kill
WORKERS_GONE_IN = 30.0
RUN_LIMIT = 300.0
FROM_CHECKPOINT = re.compile(r"^\[\d+/\d+\] (.+?): .*\(from checkpoint\)$", re.M)


@dataclass(frozen=True)
class Command:
    checkpoint: str  # relative to the round's folder

    def line(self, name: str, root: Path) -> list[str]:
        args = {"done-audit": ["done-audit", "--done", str(root / "Done"), "--queue", str(root / "In operation")],
                "finding-stats": ["finding-stats", "--scan", str(root / "In operation"), "--write", str(root / "out")]}[name]
        return [sys.executable, "-m", "bridgeforge", *args, "--jobs", str(JOBS)]


COMMANDS = {"done-audit": Command("Done/DONE_AUDIT.partial.jsonl"), "finding-stats": Command("out/FINDING_STATS.partial.jsonl")}


class Failure(AssertionError):
    """A round's check that did not hold."""


def write_mod(folder: Path, number: int, extra: str = "") -> None:
    """One invented mod; the odd ones hold a file that every scan reports."""
    (folder / "data" / "hulls").mkdir(parents=True, exist_ok=True)
    (folder / "mod_info.json").write_text(json.dumps({"id": f"drill{number}", "name": f"Drill \u4e2d {number}", "version": "1.0", "gameVersion": "0.98a"}), encoding="utf-8")
    (folder / "data" / "hulls" / "ship_data.csv").write_text("name,id\n" + "".join(f"Ship {n}{extra},drill{number}_{n}\n" for n in range(5)), encoding="utf-8")
    if number % 2 or extra:
        (folder / "data" / "hulls" / f"broken{number}.ship").write_text('{"hullId": "x" "hullName": "y"' + extra, encoding="utf-8")


def make_collection(root: Path) -> None:
    (root / "out").mkdir(parents=True)
    for number in range(MODS):
        write_mod(root / "Done" / f"Mod{number}" / f"Mod{number}", number)
        write_mod(root / "In operation" / f"Mod{number}" / "working", number)


def change_mod(root: Path, name: str) -> None:
    number = int(name.removeprefix("Mod"))
    write_mod(root / "Done" / name / name, number, " changed")
    write_mod(root / "In operation" / name / "working", number, " changed")


def tree(root: Path) -> dict[str, str]:
    """{relative path: content}, with the round's own folder replaced by a word; a file that is not text by its hash."""
    found = {}
    names = sorted({str(root), json.dumps(str(root))[1:-1], root.as_posix()}, key=len, reverse=True)
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        data = path.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = hashlib.sha256(data).hexdigest()
        for name in names:
            text = text.replace(name, "<ROOT>")
        found[path.relative_to(root).as_posix()] = text
    return found


def records(checkpoint: Path) -> list[str]:
    """The keys of the whole records, read without the code under test. The last line counts only with its line end."""
    try:
        data = checkpoint.read_bytes()
    except OSError:  # not there yet, or the command is just deleting it
        return []
    keys = []
    for line in data.split(b"\n")[1:-1]:
        try:
            keys.append(json.loads(line)["key"])
        except ValueError:
            continue
    return keys


def start(line: list[str]) -> subprocess.Popen:
    # A group of its own, so what the command started can be counted after the kill.
    return subprocess.Popen(line, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")


def children(pid: int) -> list[int]:
    """Processes the command started that still run."""
    if os.name == "nt":
        query = f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={int(pid)}').ProcessId"
        listed = subprocess.run(["powershell", "-NoProfile", "-Command", query], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60, check=False)
        if listed.returncode:
            raise Failure(f"could not list the processes: {listed.stderr.strip()[:200]}")
        return [int(word) for word in listed.stdout.split()]
    listed = subprocess.run(["ps", "-A", "-o", "pid=,pgid=,stat="], capture_output=True, text=True, timeout=60, check=True)
    rows = [line.split() for line in listed.stdout.splitlines()]
    return [int(row[0]) for row in rows if row[1] == str(pid) and int(row[0]) != pid and not row[2].startswith("Z")]


def kill_when(process: subprocess.Popen, checkpoint: Path, wanted: int) -> bool:
    """Kill the command once its checkpoint holds `wanted` records. False when it ended by itself first."""
    deadline = time.monotonic() + RUN_LIMIT
    while process.poll() is None:
        if checkpoint.is_file() and len(records(checkpoint)) >= wanted:
            process.kill()
            process.wait()
            return checkpoint.is_file()  # gone: it had finished
        if time.monotonic() > deadline:
            process.kill()
            raise Failure(f"{wanted} record(s) not written within {RUN_LIMIT:.0f} s")
        time.sleep(0.002)
    return False


def await_no_children(pid: int) -> None:
    deadline = time.monotonic() + WORKERS_GONE_IN
    while left := children(pid):
        if time.monotonic() > deadline:
            for child in left:
                os.kill(child, signal.SIGTERM)
            raise Failure(f"{len(left)} worker(s) still ran {WORKERS_GONE_IN:.0f} s after the kill")
        time.sleep(0.2)


def cut_last_record(checkpoint: Path, rng: random.Random) -> int:
    data = checkpoint.read_bytes()
    begin = data.rstrip(b"\n").rfind(b"\n") + 1
    cut = rng.randrange(begin + 1, len(data.rstrip(b"\n")))
    checkpoint.write_bytes(data[:cut])
    return cut


def first_difference(clean: dict[str, str], resumed: dict[str, str]) -> str | None:
    for path in sorted(clean.keys() | resumed.keys()):
        if clean.get(path) != resumed.get(path):
            if path not in clean:
                return f"the resumed run left {path}, a clean run does not"
            if path not in resumed:
                return f"the resumed run did not write {path}"
            for number, (a, b) in enumerate(zip(clean[path].splitlines(), resumed[path].splitlines()), 1):
                if a != b:
                    return f"{path} line {number}: clean {a.strip()[:120]!r}, resumed {b.strip()[:120]!r}"
            return f"{path}: the same lines, but one is longer"
    return None


def finish(line: list[str]) -> str:
    """Run the command to its end; its progress lines."""
    done = subprocess.run(line, cwd=REPO, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=RUN_LIMIT, check=False)
    if done.returncode:
        raise Failure(f"exit code {done.returncode}: {done.stderr.strip()[-600:]}")
    return done.stderr


def redacted(text: str, root: Path) -> str:
    """`text` without this machine's folders, however a path is written in it."""
    for folder, word in ((root, "<ROOT>"), (REPO, "<REPO>"), (Path.home(), "<HOME>")):
        for spelled in sorted({str(folder), json.dumps(str(folder))[1:-1], folder.as_posix()}, key=len, reverse=True):
            text = text.replace(spelled, word)
    return text


def copy_state(source: Path, target: Path, words: dict[str, str]) -> None:
    """The tree with its file times, and each word replaced in the files the command itself wrote (a checkpoint names its folders)."""
    shutil.copytree(source, target)
    for path in [*target.glob("Done/*.*"), *target.glob("out/*")]:
        data = path.read_bytes()
        for old, new in words.items():
            data = data.replace(old.encode(), new.encode())
        path.write_bytes(data)


def in_json(root: Path) -> str:
    return json.dumps(str(root))[1:-1]


def commit() -> str:
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    return done.stdout.strip() if done.returncode == 0 else "unknown"


def keep_failure(state: Path, folder: Path, facts: dict) -> str:
    """Write REPRO.json beside the saved state, and say whether resuming a copy of it fails the same way."""
    facts = {**facts, "commit": commit(), "python": platform.python_version(), "system": platform.system(),
             "replay": f"python tests/run_interrupted.py --replay {folder.name}",
             "sha256": {path: hashlib.sha256(text.encode()).hexdigest() for path, text in tree(state).items()}}
    (folder / "REPRO.json").write_text(json.dumps(facts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    again = replay(folder)
    facts["replayed"] = "the same failure" if again == facts["failure"] else f"another failure: {again}" if again else "no failure"
    (folder / "REPRO.json").write_text(json.dumps(facts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return facts["replayed"]


def replay(folder: Path) -> str | None:
    """Resume a saved state again: its failure, or None when the round holds now."""
    facts = json.loads((folder / "REPRO.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        base = Path(temp).resolve()
        copy_state(folder / "state", base / "resumed", {"<ROOT>": in_json(base / "resumed"), "<REPO>": in_json(REPO)})
        make_collection(base / "cleaned")
        if facts["changed"]:
            change_mod(base / "cleaned", facts["changed"])
        try:
            resume_and_compare(facts["command"], base, set(facts["kept"]))
        except Failure as failure:
            return str(failure)
    return None


def resume_and_compare(name: str, base: Path, kept: set[str]) -> int:
    """Finish the interrupted run and a clean one; the number of records reused. Failure when they differ."""
    resumed, clean = base / "resumed", base / "cleaned"
    try:
        reused = set(FROM_CHECKPOINT.findall(finish(COMMANDS[name].line(name, resumed))))
        finish(COMMANDS[name].line(name, clean))
    except Failure as failure:
        raise Failure(redacted(redacted(str(failure), resumed), clean)) from None
    if difference := first_difference(tree(clean), tree(resumed)):
        raise Failure(difference)
    if reused != kept:
        raise Failure(f"reused {sorted(reused)}, expected {sorted(kept)}")
    return len(reused)


def one_round(name: str, stop: str, base: Path, rng: random.Random, keep: Path | None = None) -> str | None:
    """What was reused, or None when the command finished before it could be killed. `keep`: where a failed round is saved."""
    command = COMMANDS[name]
    resumed, clean = base / "resumed", base / "cleaned"
    make_collection(resumed)
    checkpoint = resumed / command.checkpoint
    wanted = {"start": 0, "last": MODS}.get(stop, rng.randrange(1, MODS - 1))
    process = start(command.line(name, resumed))
    if not kill_when(process, checkpoint, wanted):
        return None
    await_no_children(process.pid)
    note = f"killed at {len(records(checkpoint))} record(s)"
    if stop == "torn":
        note += f", cut at byte {cut_last_record(checkpoint, rng)}"
    kept = set(records(checkpoint))
    make_collection(clean)
    changed = None
    if stop == "changed":
        changed = rng.choice(sorted(kept))
        for root in (resumed, clean):
            change_mod(root, changed)
        kept.discard(changed)
        note += f", {changed} changed"
    copy_state(resumed, base / "state", {in_json(resumed): "<ROOT>", in_json(REPO): "<REPO>"})
    try:
        return f"{note}, {resume_and_compare(name, base, kept)} reused"
    except Failure as failure:
        if keep is None:
            raise Failure(f"{note}: {failure}") from None
        keep.mkdir(parents=True)
        shutil.copytree(base / "state", keep / "state")
        replayed = keep_failure(keep / "state", keep, {"command": name, "stop": stop, "note": note, "changed": changed, "kept": sorted(kept), "failure": str(failure)})
        raise Failure(f"{note}: {failure}. Kept in {keep.name}; resumed again: {replayed}") from None


def drill(names: list[str], rounds: int, seed: int, base: Path, keep: Path | None = None) -> int:
    failures = 0
    plan = [(name, stop, number) for name in names for number in range(rounds) for stop in STOP_POINTS]
    for index, (name, stop, number) in enumerate(plan, 1):
        rng = random.Random(f"{seed}/{name}/{stop}/{number}")
        started, outcome = time.monotonic(), None
        try:
            for attempt in range(TRIES):
                folder = base / f"{index}-{attempt}"
                outcome = one_round(name, stop, folder, rng, keep / f"{index}-{name}-{stop}" if keep else None)
                shutil.rmtree(folder, ignore_errors=True)
                if outcome:
                    break
            # The gap between the last record and the result is short: missing it is said, not failed.
            verdict = "ok" if outcome else "MISSED" if stop == "last" else "FAIL"
            outcome = outcome or f"the command finished first, {TRIES} times"
        except Failure as failure:
            verdict, outcome = "FAIL", str(failure)
        failures += verdict == "FAIL"
        print(f"[{index}/{len(plan)}] {verdict} {name} {stop}: {outcome} ({time.monotonic() - started:.1f}s)", flush=True)
    print(f"seed {seed}: {len(plan) - failures} of {len(plan)} rounds held")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="kill and resume long commands; the result must be a clean run's")
    parser.add_argument("--seed", type=int, default=None, help="repeat a run's choices (default: a new seed, printed)")
    parser.add_argument("--command", action="append", choices=sorted(COMMANDS))
    parser.add_argument("--rounds", type=int, default=1, help="rounds per stop point")
    parser.add_argument("--keep", type=Path, metavar="DIR", help="save each failed round here, in a new folder, and resume it once more")
    parser.add_argument("--replay", type=Path, metavar="ROUND", help="only resume a saved round again")
    args = parser.parse_args(argv)
    if args.replay:
        saved = json.loads((args.replay / "REPRO.json").read_text(encoding="utf-8"))["commit"]
        if saved != commit():
            print(f"saved at commit {saved}; this is {commit()}, so the checkpoint may start afresh")
        failure = replay(args.replay)
        print(failure or "the round holds")
        return 1 if failure else 0
    if args.keep and args.keep.exists() and any(args.keep.iterdir()):
        parser.error(f"{args.keep} is not empty")
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(10**9)
    print(f"seed {seed}", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        return drill(args.command or sorted(COMMANDS), args.rounds, seed, Path(folder).resolve(), args.keep)


if __name__ == "__main__":
    sys.exit(main())
