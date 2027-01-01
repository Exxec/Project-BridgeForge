"""One finding per class: a jar class's finding is covered by the same finding on the source the mod ships for it.

A finding raised on a jar class whose source the mod also ships, with the same finding on that source, is fixed in the
source and carried into the jar by src-to-jar (`jar-source-not-rebuilt` keeps the mod from UNATTENDED_DONE until it is).
Bultach Coalition had 6 hull mods packeted twice, jar and src (ROADMAP-3 item 92.3).

An accepted source finding covers its class too (100.8): revive drops baseline-accepted findings before it builds packets,
so CJY's Toy Box's jar twins of three accepted source findings (`hullmod-instance-state` x2, `saved-object-holds-market-ref`)
surfaced as new packets the moment their source findings were accepted.
"""
from __future__ import annotations


def _source_classes(findings: list[dict]) -> set[tuple[str, str]]:
    return {(f.get("id", "?"), f["file"].replace("\\", "/")[:-5]) for f in findings
            if (f.get("file") or "").endswith(".java") and "!" not in f["file"]}


def _covered(finding: dict, sources: set[tuple[str, str]]) -> bool:
    jar, _, member = (finding.get("file") or "").partition("!")
    if not member.endswith(".class") or not jar.endswith(".jar"):
        return False
    stem = member[:-6].split("$", 1)[0]
    return any(fid == finding.get("id", "?") and (src == stem or src.endswith("/" + stem)) for fid, src in sources)


def drop_covered_jar_findings(findings: list[dict], sources: list[dict] | None = None) -> list[dict]:
    """`findings` without the jar-class ones a source finding covers. `sources` (default `findings`) is where the source
    findings are looked up: pass the whole scan to let an accepted source finding cover its class."""
    covering = _source_classes(findings if sources is None else sources)
    return [f for f in findings if not _covered(f, covering)]
