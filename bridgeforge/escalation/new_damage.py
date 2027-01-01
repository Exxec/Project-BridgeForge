"""What a change made worse: two scans of a mod compared finding by finding and item by item (ROADMAP-3 106.3 C3).

Several checks report one finding per mod or file and list what is wrong in its evidence: `content-reference-unresolved` names every
missing id. Comparing only `id|file`, as `escalation verify` did, an agent that broke another weapon id in a mod already missing one was
VERIFIED. So these count as new damage: a finding that was not there, one more of a kind that was, a higher classification, an evidence item
that was not listed, a count that rose, and a note such as `null-guarded` that is gone. Line numbers are ignored: an edit moves them.

A list the scanner cuts short ("... 3 more") cannot prove that an item seen now was among the hidden ones. It is reported as new, and the
text says so; a person decides.
"""
from __future__ import annotations

import re
from collections import defaultdict

from bridgeforge.cut_list import is_cut_line

RANK = {"SAFE": 0, "REVIEW": 1, "MANUAL": 2, "UNKNOWN": 2}
KEPT_FIELDS = ("id", "file", "classification", "evidence")
COUNTED = "<n>"  # stands for the count in a compared text
CUT_SHORT = "that list was cut short, so it may have been there before: compare by hand"

# What a check adds to say that the finding matters less: new ones are no damage, a lost one is.
NOTES = frozenset({"guard:present", "ownership: defined-locally", "null-guarded", "created-in-same-file", "nothing-reads-lists", "written-or-guarded"})
_NOTE_STARTS = ("resolved-via-skin:",)

_LINE = re.compile(r"(?i)(\bline(?:s|-in-\w+)?[: ]\s*|\bcolumn\s+|\.[a-z]\w*:|^[\w-]+-cell-at:)\d+")
_WHOLE_PATH = re.compile(r"^((?:[\w -]{2,}: ?)?)(?:[A-Za-z]:[\\/]|/|\\\\)(?:[^\\/]*[\\/])*([^\\/]+)$")  # `supplied by:C:\\mods\\X\\jars\\x.jar`: differs between machines
# The counts scanners put in evidence, where fewer is better. Any other number that changes makes the item a new one.
_COUNT = re.compile(r"(?<=\()\d+(?= (?:file\(s\)|ids?\b))|(?<=^\.\.\. )\d+(?= more)|(?<=\.\.\. and )\d+(?= more)|(?<=: )\d+(?= call\(s\)|$)|"
                    r"^\d+(?= commented)|(?<=^count:)\d+$|(?<=^rows:)\d+$|(?<=^overridden:)\d+$|(?<=^differ:)\d+$|(?<=^source-only:)\d+$|(?<=^lost:)\d+$|(?<=^class-count:)\d+$|"
                    r"(?<=^total-op:)\d+(?:\.\d+)?$|(?<=^weapons-op:)\d+(?:\.\d+)?$")
_NAMED_FILES = re.compile(r"(\(\d+ file\(s\)): ([^)]*)\)")


def trimmed(findings: list[dict]) -> list[dict]:
    """The findings with only what `added_damage` and the escalation gates read, for storing beside a packet or an attempt."""
    return [{field: finding.get(field) for field in KEPT_FIELDS} for finding in findings]


def _number(text: str) -> float:
    value = float(text)
    return int(value) if value.is_integer() else value


def is_note(item: str) -> bool:
    return item in NOTES or item.startswith(_NOTE_STARTS)


def evidence_items(evidence: list) -> list[tuple[str, float]]:
    """(text without line numbers and count, that count or 0) of each evidence item; "(2 file(s): a, b)" gives one item per file too."""
    items = []
    for raw in evidence:
        text = _LINE.sub(r"\1#", _WHOLE_PATH.sub(r"\1\2", str(raw)))
        names = _NAMED_FILES.search(text)
        if names:
            text = text[:names.start()] + names.group(1) + ")" + text[names.end():]
        count = _COUNT.search(text)
        shape = _COUNT.sub(COUNTED, text, count=1)
        items.append((shape, _number(count.group()) if count else 0))
        if names:
            items += [(f"{shape.replace(f' ({COUNTED} file(s))', '')} in {name.strip()}", 0) for name in names.group(2).removesuffix(" ...").split(",")]
    return items


def _by_key(findings: list[dict]) -> dict[tuple[str, str], list[dict]]:
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for finding in findings:
        grouped[(finding["id"], finding.get("file") or "")].append(finding)
    return grouped


def _counts(findings: list[dict]) -> dict[str, list[float]]:
    found: dict[str, list[float]] = defaultdict(list)
    for finding in findings:
        for shape, count in evidence_items(finding.get("evidence") or []):
            found[shape].append(count)
    return found


def _worse(before: list[dict], after: list[dict]) -> list[str]:
    """In words, what `after` has beyond `before`; both hold the findings of one id and file."""
    texts = []
    ranks = [[RANK.get(str(f.get("classification")), 2) for f in side] for side in (before, after)]
    for name, rank in (("MANUAL or UNKNOWN", 2), ("REVIEW or higher", 1)):
        old, new = (sum(1 for value in side if value >= rank) for side in ranks)
        if new > old and len(after) <= len(before):
            texts.append(f"{new} now {name}, {old} before")
            break
    if len(after) > len(before):
        texts.append(f"{len(after)} of them, {len(before)} before")
    held, now = _counts(before), _counts(after)
    for note in sorted(name for name in held if is_note(name)):
        if len(after) - len(now.get(note, [])) > len(before) - len(held[note]):
            texts.append(f"no longer {note}")
    cut = any(is_cut_line(item) for finding in before for item in finding.get("evidence") or [])
    for shape, counts in now.items():
        if is_note(shape):
            continue
        old_counts = sorted(held.get(shape, []), reverse=True)
        new_counts = sorted(counts, reverse=True)
        if not old_counts:
            texts.append(shape.replace(COUNTED, str(new_counts[0])))
            if cut:
                texts[-1] += f" ({CUT_SHORT})"
        elif len(new_counts) > len(old_counts):
            texts.append(f"{shape.replace(COUNTED, str(new_counts[0]))}: listed {len(new_counts)} times, {len(old_counts)} before")
        elif any(new > old for new, old in zip(new_counts, old_counts)):
            # The sorted lists may differ past the first place, when one of two equal shapes rose.
            risen, was = next(pair for pair in zip(new_counts, old_counts) if pair[0] > pair[1])
            texts.append(f"{shape.replace(COUNTED, str(risen))}: {risen}, {was} before")
    return texts


def added_damage(before: list[dict], after: list[dict]) -> list[dict]:
    """{"id", "file", "new": the whole finding is new, "worse": texts} for each id and file that is worse in `after`. Pass `before` whole: a
    finding that was only a note there and is work now is worse."""
    held, damage = _by_key(before), []
    for (finding, file), group in sorted(_by_key(after).items()):
        if (finding, file) not in held:
            damage.append({"id": finding, "file": file, "new": True, "worse": []})
        elif worse := _worse(held[(finding, file)], group):
            damage.append({"id": finding, "file": file, "new": False, "worse": worse})
    return damage


def in_words(entry: dict) -> str:
    where = f" in {entry['file']}" if entry["file"] else ""
    return f"`{entry['id']}`{where}: " + "; ".join(entry["worse"][:5]) + (f"; and {len(entry['worse']) - 5} more" if len(entry["worse"]) > 5 else "")
