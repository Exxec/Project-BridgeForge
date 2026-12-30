"""Progress and resume for commands that walk a whole queue or archive (house rule since 2026-09-27).

A long run must say what it is doing as it goes and must not lose finished work when it is
interrupted: `finding-stats --scan` ran 44 minutes over 305 workspaces with no output, and
`dependency-graph` and `corpus-index build` did the same, each keeping every result in memory
until the end.

`Checkpoint` is an append-only JSONL file. Its first line is a header naming the run's inputs; a
later run with the same header reuses every record already written and skips that work, and any
other header starts afresh. A line cut short by an interrupted write is ignored, wherever it was cut, and
the next record starts on a line of its own (ROADMAP-3 108.2). `report` prints the
one-line-per-item progress format the commands share.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .safeio import atomic_write_text


class Checkpoint:
    def __init__(self, path: Path | None, header: dict):
        self.path, self.header = path, header
        self._regrown = False
        self.done: dict[str, dict] = self._load(path) if path else {}
        self._out = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not self.done:
                atomic_write_text(path, json.dumps(header) + "\n", newline="")
            elif self._regrown:
                # Same run with more items (ROADMAP 49): keep the finished records under the new header.
                records = "".join(json.dumps({"key": k, "value": v}, ensure_ascii=False) + "\n" for k, v in self.done.items())
                atomic_write_text(path, json.dumps(header) + "\n" + records, newline="")
            cut_short = not path.read_bytes().endswith(b"\n")
            self._out = path.open("a", encoding="utf-8")
            if cut_short:  # else the next record joins the broken line, and both are lost at the next interruption
                self._out.write("\n")

    @staticmethod
    def _grown(old: object, new: dict) -> bool:
        """True when `old` differs from `new` only in list values that grew (every old item still listed): the
        2026-10-04 queue pass restarted from 0 because two workspaces had been added."""
        if not isinstance(old, dict) or set(old) != set(new):
            return False
        for key, value in new.items():
            if old[key] == value:
                continue
            if not (isinstance(old[key], list) and isinstance(value, list) and set(map(str, old[key])) <= set(map(str, value))):
                return False
        return True

    def _load(self, path: Path) -> dict[str, dict]:
        if not path.is_file():
            return {}
        # Bytes, and split at "\n" only: the cut may fall inside a character, and a record may hold U+2028, a line end to splitlines().
        lines = path.read_bytes().split(b"\n")
        try:
            old = json.loads(lines[0])
        except ValueError:
            return {}
        if old != self.header:
            if not self._grown(old, self.header):
                return {}
            self._regrown = True
        records = {}
        for line in lines[1:]:
            try:
                record = json.loads(line)
                records[record["key"]] = record["value"]
            except (ValueError, KeyError, TypeError):
                continue  # a line cut short by an interrupted run, or the empty end of the file
        return records

    def get(self, key: str) -> dict | None:
        return self.done.get(key)

    def add(self, key: str, value: dict) -> None:
        if self._out:
            self._out.write(json.dumps({"key": key, "value": value}, ensure_ascii=False) + "\n")
            self._out.flush()

    def close(self) -> None:
        if self._out:
            self._out.close()
            self._out = None

    def finish(self) -> None:
        """The run completed and its full result was written elsewhere: drop the checkpoint."""
        self.close()
        if self.path and self.path.is_file():
            self.path.unlink()

    def __enter__(self) -> Checkpoint:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def report(done: int, total: int, name: str, detail: str, seconds: float | None) -> None:
    """`[12/305] Batavia: 174 finding(s) (38.2s)`; `seconds=None` marks an item taken from a checkpoint."""
    tail = " (from checkpoint)" if seconds is None else f" ({seconds:.1f}s)"
    print(f"[{done}/{total}] {name}: {detail}{tail}", file=sys.stderr, flush=True)


# Commands that walk a whole queue or archive. Each must print per-item progress (and offer --quiet)
# and resume from a checkpoint; tests/test_progress.py holds every entry to that. Add new ones here.
LONG_RUNNING_COMMANDS = (
    ("merge-plan",),  # one gh call per PR; progress only, no checkpoint (a resumed run would serve stale PR state)
    ("gene", "census"),
    ("gene", "prove-set"),
    ("gene", "compose"),  # progress only: about a minute, and a refused build must leave nothing behind
    ("gene", "impact"),
    ("gene", "bank", "put"),
    ("gene", "bank", "rebuild"),
    ("gene", "bank", "alleles"),
    ("gene", "bank", "put-plan"),
    ("gene", "bank", "lineage-scan"),
    ("portfolio-scan",),
    ("recovery-rehearsal",),  # its restore keeps a checkpoint of its own, in a folder that goes with an interrupted run
    ("maintenance", "run"),  # each job is recorded when it starts and when it ends: what is done is not due again
    ("recipe-trial",),
    ("local-kit", "build"),
    ("finding-stats",),
    ("suite-bisect",),
    ("minimize-mods",),
    ("contract-hunt",),
    ("target-bump",),
    ("dependency-graph",),
    ("corpus-recheck",),
    ("corpus-index", "build"),
    ("corpus", "releases"),
    ("supersession",),
    ("escalation", "queue"),
    ("escalation", "sheet"),
    ("escalation", "run"),
    ("auto-open",),
    ("atlas", "migrations"),
    ("revive-queue",),
    ("live", "run-queue"),
    ("revive-batch", "start"),
    ("revive-batch", "finish"),
    ("check-impact",),
    ("relink",),
    ("port-interfaces",),
    ("translate-batch",),
    ("descriptions", "draft"),
    ("done-audit",),
    ("requalify",),  # its live gate is evidence-audit's, for the same reason
    ("evidence-audit",),  # progress only: a resumed run would answer from files read before the change it is asked about
    ("dropped-features",),
    ("mods-compat",),
    ("java-matrix", "run"),
    ("java-matrix", "mass"),
    ("probe-group", "regress"),
    ("probe-group", "live-queue"),
    ("atlas", "sweep"),
    ("atlas", "build"),
    ("migrate-inventory",),
    ("state-snapshot",),
    ("snapshot-restore-check",),
    ("target-impact",),
    ("library-users",),
    ("migrate-verify", "write"),
    ("migrate-verify", "check"),
)

# Commands that read a whole corpus but are exempt from the rule above, each with the owner's decision. They offer no --quiet,
# so test_progress's check never asks for them; this names the exemption instead of leaving it implicit.
NOT_LONG_RUNNING = {
    ("revalidate-plan",): "owner 2026-12-19 (ROADMAP-3 95.11): the planner reads Done/ in seconds and runs nothing; no "
                          "per-item progress or checkpoint",
}
