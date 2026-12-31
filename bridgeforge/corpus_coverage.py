"""How much a whole-corpus command read, what it skipped and why (ROADMAP-3 item 104.1).

done-audit reported 193 of 354 Done/ archives as NO_MOD_ROOT for weeks and checked nothing in them (100.19): a check that says
"nothing found" without saying how much it read. Every command that walks a whole corpus (done-audit, target-impact,
finding-stats, corpus-index build, retarget, dependency-graph, gene census, gene bank alleles) ends with one line from `line`:

    coverage: read 348 of 367; skipped 19 (could not read: no mod_info.json 5; by rule: folder name starts with _ 13, ...)

and puts the same counts (`tally`) in its JSON output. A skip is a `Reason`, declared once with its kind:

- `UNREAD`: the command meant to read the item and could not (no mod root, an unreadable jar, a parse error). These count
  toward the failing share.
- `BY_RULE`: the command skips the item on purpose (history folders starting with `_`, archives the owner closed, a binary
  file, a folder layout a reader does not support yet). Reported, never failing.

The run fails (exit `EXIT_LOW_COVERAGE`) when unread / (read + unread) passes `--max-unread-share`.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

UNREAD, BY_RULE = "unread", "by rule"
KINDS = (UNREAD, BY_RULE)

# 10%: done-audit's 193 unread of 354 (55%, 2026-12-18) fails by a wide margin, while the owner's corpus after 100.19 leaves
# 5 of 353 Done/ folders unreadable (DDSCache, TriOS and three source checkouts: 1.4%) and 2 of 334 queue workspaces
# (0.6%), so a healthy run passes with room. A tenth of the corpus gone unread is too much to call "nothing found" over.
DEFAULT_MAX_UNREAD_SHARE = 0.10
# Distinct from 1 (findings, a failed item) and 2 (bad arguments, an error), so a caller can tell "ran, but read too little".
EXIT_LOW_COVERAGE = 3


@dataclass(frozen=True)
class Reason:
    """Why an item was skipped. `text` is what the coverage line and the JSON say; `kind` is UNREAD or BY_RULE."""
    text: str
    kind: str

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"a skip reason's kind is {UNREAD!r} or {BY_RULE!r}, not {self.kind!r}")
        if not self.text:
            raise ValueError("a skip reason needs a text")


# Reasons more than one command gives.
UNDERSCORE = Reason("folder name starts with _ (history, rigs, tools)", BY_RULE)
CLOSED = Reason("closed by the owner (SUPERSEDED or NOT_REVIVABLE)", BY_RULE)
LOCKED = Reason("folder could not be opened", UNREAD)
NO_MOD_ROOT = Reason("no mod_info.json found", UNREAD)
# 188 of 354 Done/ folders keep the mod at the top (no Done/X/X/); some readers accept only the nested layout. Which readers
# should accept it waits on the owner (ROADMAP-3 100.20), so until then it is visible but does not fail a run.
FLAT_UNSUPPORTED = Reason("flat folder, reader does not support it (100.20)", BY_RULE)


def tally(read: int, skips: Iterable[Reason]) -> dict:
    """{"total", "read", "skipped", "unread", "by_rule": {text: n}, "could_not_read": {text: n}, "unread_share"}.
    `read + skipped == total`; the share is unread / (read + unread): skips by rule leave the denominator."""
    if read < 0:
        raise ValueError("read must not be negative")
    counts: Counter[Reason] = Counter()
    for reason in skips:
        if not isinstance(reason, Reason):
            raise TypeError(f"a skip must be a declared Reason, not {reason!r}")
        counts[reason] += 1
    unread = {r.text: n for r, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].text)) if r.kind == UNREAD}
    by_rule = {r.text: n for r, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].text)) if r.kind == BY_RULE}
    skipped = sum(counts.values())
    unread_total = sum(unread.values())
    considered = read + unread_total
    return {"total": read + skipped, "read": read, "skipped": skipped, "unread": unread_total,
            "could_not_read": unread, "by_rule": by_rule,
            "unread_share": round(unread_total / considered, 4) if considered else 0.0}


def merge(*tallies: dict) -> dict:
    """One tally from several (target-impact over Done/ and In operation)."""
    read, unread, by_rule = 0, Counter[str](), Counter[str]()
    for one in tallies:
        read += one["read"]
        unread.update(one["could_not_read"])
        by_rule.update(one["by_rule"])
    skips = [Reason(text, UNREAD) for text, n in unread.items() for _ in range(n)]
    skips += [Reason(text, BY_RULE) for text, n in by_rule.items() for _ in range(n)]
    return tally(read, skips)


def _reasons(counts: dict) -> str:
    return ", ".join(f"{text} {n}" for text, n in counts.items())


def line(coverage: dict) -> str:
    """`coverage: read 348 of 354; skipped 6 (could not read: no mod_info.json 5; by rule: closed ... 1)`."""
    text = f"coverage: read {coverage['read']} of {coverage['total']}"
    if not coverage["skipped"]:
        return text + "; nothing skipped"
    parts = []
    if coverage["could_not_read"]:
        parts.append("could not read: " + _reasons(coverage["could_not_read"]))
    if coverage["by_rule"]:
        parts.append("by rule: " + _reasons(coverage["by_rule"]))
    return text + f"; skipped {coverage['skipped']} ({'; '.join(parts)})"


def exceeded(coverage: dict, max_share: float) -> bool:
    """True when more than `max_share` of the items the command meant to read could not be read, and when there was no item at all: a
    wrong or empty folder is no clean result (106.3). A run whose items were all left out by rule is one."""
    return coverage["total"] == 0 or coverage["unread"] > 0 and coverage["unread_share"] > max_share


def failure_message(coverage: dict, max_share: float) -> str:
    if coverage["total"] == 0:
        return "bridgeforge: coverage too low: nothing was found to read, so nothing was checked. Check the folder that was given."
    considered = coverage["read"] + coverage["unread"]
    return (f"bridgeforge: coverage too low: {coverage['unread']} of {considered} item(s) could not be read "
            f"({coverage['unread_share']:.1%}; {_reasons(coverage['could_not_read'])}), above the limit of {max_share:.0%} "
            "(--max-unread-share). Fix what made them unreadable, or pass a higher share to accept the run.")


def finish(coverage: dict, max_share: float, stream=None) -> int:
    """Print the coverage line (stderr by default, so --json output stays one document) and, when the share is passed, the
    failure; 0 or EXIT_LOW_COVERAGE."""
    stream = stream or sys.stderr
    print(line(coverage), file=stream, flush=True)
    if exceeded(coverage, max_share):
        print(failure_message(coverage, max_share), file=stream, flush=True)
        return EXIT_LOW_COVERAGE
    return 0


def _share(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number between 0 and 1") from None
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError(f"{text} is not between 0 and 1")
    return value


def add_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-unread-share", type=_share, default=DEFAULT_MAX_UNREAD_SHARE, metavar="SHARE",
                        help=f"exit {EXIT_LOW_COVERAGE} when more than this share of the items could not be read (skips by rule, "
                             f"such as _ folders or closed archives, do not count; default {DEFAULT_MAX_UNREAD_SHARE}; 1 never fails)")


def limit(args: argparse.Namespace) -> float:
    """The run's --max-unread-share; the default for a handler called with a namespace built without it."""
    return getattr(args, "max_unread_share", DEFAULT_MAX_UNREAD_SHARE)
