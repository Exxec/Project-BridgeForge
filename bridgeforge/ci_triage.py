"""`ci-triage PR`: why a pull request's checks are not green, and whether that shows here too (ROADMAP-3 123.1).

It starts from `pr-runs` (every run of the head commit; one that waits for approval, one the head lacks, an older commit's run that does not
count) and reads the log of each failed job, also while the other jobs of its run go on. A failing test is named once, with the jobs it failed in: failing on one system only is another
fault than failing everywhere. A job that failed without naming a test (a list that could not be made, a runner that was lost) keeps its last lines.

`--run-in CHECKOUT` runs the named tests there. On the PR's own commit that is the reproduction; after a change it is the check of the fix, and
the answer says which of the two it was. A test that passes here on the same commit points at what differs: the system, the Python, the clock.
Known cases say how they are usually mended (HINTS). Nothing is changed, re-run or approved.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .merge_plan import PlanError, _gh_json
from .merge_train import Runner, subprocess_runner
from .pr_runs import PAGE, read, render_text

TESTS, SETUP, CANCELLED, OTHER = "TESTS", "RUNNER", "CANCELLED", "OTHER"
LAST_LINES = 6
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
_FAILED = re.compile(r"^(?:FAIL|ERROR): .*?\((?P<id>[\w.]+)\)")
_NOT_LOADED = "unittest.loader._FailedTest."
_ERROR = re.compile(r"^(?:[\w.]+\.)?\w*(?:Error|Exception|Exit|Interrupt|Failure|Stop)\b(?::|$)")
_BLOCK_END = re.compile(r"^(?:=|-){70}$")
_NOISE = re.compile(r"^(?:Test hermeticity PASS|all suite wall time)")
_SET_UP = ("Set up job", "Initialize containers", "Complete job")
_REGEN = "python tools/regen-generated.py, and commit what it writes"
_RATCHET = "a count that grew: change the code, not the list. One that fell: python -m tests.{module} --write"
HINTS = {"test_cli_golden": _REGEN, "test_checks_index": _REGEN,
         **{name: _RATCHET.format(module=name) for name in ("test_silent_handlers", "test_safeio_ratchet", "test_csv_reader_ratchet", "test_duplication_audit")},
         "test_jsonl_readers": "read and add record files with jsonl_log", "test_walk_order": "sort the folder walk it names",
         "test_game_json_reader_ratchet": "read the game's JSON with the game's own rules, not json.loads",
         "test_regress_changed": "decide about the new import: harness file or not (regress_changed.py)",
         "test_module_size": "split the module or function it names"}


def _spoken(log: str) -> list[str]:
    """A job log's own lines: without the job, step and time GitHub puts before each."""
    return [_STAMP.sub("", line.split("\t", 2)[-1]).rstrip() for line in log.splitlines()]


def test_id(found: str) -> str:
    """`test_x.C.test_y` or a module that did not load, as a name `python -m unittest` takes from the checkout."""
    name = found.removeprefix(_NOT_LOADED)
    return name if name.startswith("tests.") else f"tests.{name}"


def failing_tests(lines: list[str]) -> dict[str, str]:
    """{test: the line that says why} from a unittest report."""
    found: dict[str, str] = {}
    current = None
    for at, line in enumerate(lines):
        match = _FAILED.match(line)
        if match:
            current = test_id(match["id"])
            found.setdefault(current, "")
        elif current and _BLOCK_END.match(line) and found[current]:
            current = None
        elif current and _ERROR.match(line) and not found[current]:
            after = lines[at + 1].strip() if at + 1 < len(lines) else ""
            found[current] = f"{line} {after}".strip() if line.endswith(":") else line
    return found


def _last_words(lines: list[str]) -> list[str]:
    end = next((at for at, line in enumerate(lines) if line.startswith("##[error]")), len(lines))
    begin = max((at + 1 for at, line in enumerate(lines[:end]) if line.startswith("##[endgroup]")), default=0)  # after GitHub's list of settings
    return [line for line in lines[begin:end] if line.strip() and not _NOISE.match(line)][-LAST_LINES:]


def judge_job(job: dict, log: str | None) -> dict:
    """What one job that is not green says."""
    steps = [str(step.get("name")) for step in job.get("steps") or [] if step.get("conclusion") == "failure"]
    row: dict = {"job": str(job.get("name")), "url": job.get("html_url"), "conclusion": job.get("conclusion"), "steps": steps, "tests": {}, "said": []}
    if job.get("conclusion") == "cancelled":
        return {**row, "kind": CANCELLED}
    if not steps or steps[0] in _SET_UP:  # no step of ours failed: the machine was lost, or never came up
        return {**row, "kind": SETUP, "said": _last_words(_spoken(log)) if log else []}
    if log is None:
        return {**row, "kind": OTHER, "said": ["its log could not be read"]}
    lines = _spoken(log)
    tests = failing_tests(lines)
    return {**row, "kind": TESTS if tests else OTHER, "tests": tests, "said": [] if tests else _last_words(lines)}


def _system(job: str) -> str:
    return job.split(" / ", 1)[0]


def by_test(jobs: list[dict]) -> list[dict]:
    """Each failing test once. `only_on` names the system when the test's own system is not the only one that ran tests to a failure."""
    systems = {_system(job["job"]) for job in jobs if job["tests"]}
    rows: dict[str, dict] = {}
    for job in jobs:
        for name, why in job["tests"].items():
            row = rows.setdefault(name, {"test": name, "why": why, "jobs": []})
            row["jobs"].append(job["job"])
            row["why"] = row["why"] or why
    for row in rows.values():
        on = {_system(job) for job in row["jobs"]}
        module = next((part for part in row["test"].split(".") if part.startswith("test_")), "")
        row.update(only_on=sorted(on) if len(on) < len(systems) or len(systems) == 1 else [], hint=HINTS.get(module))
    return [rows[name] for name in sorted(rows)]


def _alike(jobs: list[dict]) -> list[tuple[dict, list[str]]]:
    """Jobs that failed without naming a test, those with the same last words together: one fault stops every shard."""
    found: dict[tuple, tuple[dict, list[str]]] = {}
    for job in jobs:
        if job["kind"] != TESTS:
            last = re.sub(r"^\S*python\S*", "python", job["said"][-1]) if job["said"] else None
            key = (job["kind"], last) if last else (job["kind"], job["job"])
            found.setdefault(key, (job, []))[1].append(job["job"])
    return list(found.values())


def _log_of(runner: Runner, repo: str, job: str) -> str | None:
    """The job's log. While other jobs of its run go on, `gh run view` gives none, and the API does."""
    for command in (["gh", "run", "view", "-R", repo, "--job", job, "--log-failed"], ["gh", "api", "--allow-escape-sequences", f"repos/{repo}/actions/jobs/{job}/logs"]):
        log = runner(command)
        if log.returncode == 0 and log.stdout.strip():
            return log.stdout
    return None


def triage(runner: Runner, repo: str, pr: int, expect: tuple[tuple[str, str], ...] = ()) -> dict:
    runs = read(runner, repo, pr, expect)
    jobs: list[dict] = []
    for run in runs["runs"]:
        if run["outcome"] not in ("FAILED", "PENDING"):  # one still running may have jobs that have failed already
            continue
        number = str(run["url"]).rstrip("/").rsplit("/", 1)[-1]
        page = _gh_json(runner, ["gh", "api", f"repos/{repo}/actions/runs/{number}/jobs?per_page={PAGE}"])
        for job in page.get("jobs") or []:
            if job.get("conclusion") in (None, "success", "skipped", "neutral"):
                continue
            jobs.append({**judge_job(job, _log_of(runner, repo, str(job.get("id")))), "workflow": run["workflow"]})
    return {"schema_version": 1, "mode": "CI_TRIAGE", "runs": runs, "jobs": jobs, "tests": by_test(jobs)}


# Run in the checkout: each test's own end, by its id. A run that ends with OK may have skipped the one that was asked about.
_EACH_TEST = """
import json, sys, unittest
class Result(unittest.TextTestResult):
    ends = {}
    def _end(self, test, how):
        self.ends[test.id()] = how if self.ends.get(test.id()) != "FAILS" else "FAILS"
    def addSuccess(self, test): super().addSuccess(test); self._end(test, "PASSES")
    def addExpectedFailure(self, test, err): super().addExpectedFailure(test, err); self._end(test, "PASSES")
    def addSkip(self, test, reason): super().addSkip(test, reason); self._end(test, "SKIPPED")
    def addFailure(self, test, err): super().addFailure(test, err); self._end(test, "FAILS")
    def addError(self, test, err): super().addError(test, err); self._end(test, "FAILS")
    def addUnexpectedSuccess(self, test): super().addUnexpectedSuccess(test); self._end(test, "FAILS")
    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None: self._end(test, "FAILS")
unittest.TextTestRunner(resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]))
print("ENDS " + json.dumps(Result.ends))
"""


def _end_of(test: str, ends: dict[str, str]) -> str:
    """How `test` ended. A class whose setUpClass failed, or a module, has no end of its own once it runs: the ones below it say it."""
    holders = (f"({test})", f"({test.removeprefix('tests.')})")  # `setUpClass (tests.test_x.C)`: a class that fails again names no test below it
    below = {ends[test]} if test in ends else {how for name, how in ends.items() if name.startswith(test + ".") or name.endswith(holders)}
    return next((how for how in ("FAILS", "PASSES", "SKIPPED") if how in below), "UNKNOWN")


def run_in(runner: Runner, checkout: Path, head: str, tests: list[str], python: str = sys.executable) -> dict:
    """Run the failing tests in a checkout: {"commit", "is_the_head", "changed", "results": {test: FAILS | PASSES | SKIPPED | UNKNOWN}}."""
    def git(*words: str) -> str:
        done = runner(["git", *words], checkout)
        if done.returncode != 0:
            raise PlanError(f"git {' '.join(words)} failed in {checkout}: {(done.stderr or done.stdout).strip()}")
        return done.stdout.strip()

    commit, changed = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    # -B: a source changed within the second of its last run, to the same length, would run as it was; and nothing is left in the checkout.
    done = runner([python, "-B", "-c", _EACH_TEST, *tests], checkout)
    told = next((line[5:] for line in reversed(done.stdout.splitlines()) if line.startswith("ENDS ")), "{}")
    ends = {test_id(name): how for name, how in json.loads(told).items()}
    results = {test: _end_of(test, ends) for test in tests}
    return {"checkout": str(checkout), "commit": commit, "is_the_head": commit == head and not changed, "changed": changed, "results": results,
            "said": [line for line in done.stderr.splitlines() if line.strip()][-LAST_LINES:] if "UNKNOWN" in results.values() else []}


def explained(result: dict) -> bool:
    """Are the named tests all there is? A lint job, a lost machine or a run nobody approved stays red whatever the tests do here."""
    return all(job["kind"] == TESTS for job in result["jobs"]) and all(run["outcome"] in ("GREEN", "FAILED") for run in result["runs"]["runs"])


def lines_of(result: dict) -> list[str]:
    lines = render_text(result["runs"]).splitlines()
    for row in result["tests"]:
        where = f"only on {', '.join(row['only_on'])}" if row["only_on"] else f"{len(row['jobs'])} jobs"
        lines += ["", f"{row['test']} ({where})", f"  {row['why'] or 'no reason found in the log'}"[:400]]
        if row["hint"]:
            lines.append(f"  usually: {row['hint']}")
    for job, names in _alike(result["jobs"]):
        steps = f", in \"{'; '.join(job['steps'])}\"" if job["steps"] else ""
        what = {CANCELLED: "cancelled, so it says nothing", SETUP: "the machine was lost or never came up; run it again"}.get(job["kind"], "failed without naming a test")
        lines += ["", f"{', '.join(names)}: {what}{steps}", *(f"  {line}"[:240] for line in job["said"])]
    local = result.get("local")
    if local:
        what = "the same commit" if local["is_the_head"] else f"{local['commit'][:8]}{' with changes' if local['changed'] else ''}, not the PR's commit as it stands"
        lines += ["", f"In {local['checkout']} ({what}):", *(f"  {answer}: {test}" for test, answer in local["results"].items()), *(f"  {line}"[:240] for line in local["said"])]
        if local["is_the_head"] and "PASSES" in local["results"].values():
            lines.append("  What passes here on the same commit depends on the machine: the system, the Python, the folder or the clock.")
        if not explained(result):
            lines.append("  Not all of it: the PR has something red or missing above that is no test.")
    elif result["tests"]:
        lines += ["", "To try them here: --run-in CHECKOUT"]
    return lines


def add_parser(subcommands) -> None:
    parser = subcommands.add_parser("ci-triage", help="read-only: why a PR's checks are not green: failed tests once each with the jobs and systems they failed on, runs missing or waiting for approval; --run-in runs the failed tests in a checkout")
    parser.add_argument("pr", type=int)
    parser.add_argument("--repo", default="Exxec/Project-BridgeForge", metavar="OWNER/NAME")
    parser.add_argument("--run-in", type=Path, metavar="CHECKOUT", help="run the failed tests in this checkout: on the PR's commit a reproduction, after a change the check of the fix")
    parser.add_argument("--python", help="interpreter for --run-in (default: the one running this command)")
    parser.add_argument("--json", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    try:
        result = triage(subprocess_runner, args.repo, args.pr)
        if args.run_in and result["tests"]:
            result["local"] = run_in(subprocess_runner, args.run_in, result["runs"]["head"], [row["test"] for row in result["tests"]], args.python or sys.executable)
    except (PlanError, OSError) as error:
        print(f"ci-triage: {error}")
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else "\n".join(lines_of(result)))
    if "local" in result:
        return 0 if set(result["local"]["results"].values()) == {"PASSES"} and explained(result) else 1
    return 0 if result["runs"]["verdict"] == "GREEN" else 1
