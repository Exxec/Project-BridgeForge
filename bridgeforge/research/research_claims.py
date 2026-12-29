"""Claims, hypotheses and unknowns of `research report` (82.1). Every statement is derived by a fixed rule from the collected evidence.

A claim carries a label (STATIC / OBSERVED / VALIDATED) and evidence locations. A hypothesis is a reading the evidence is consistent
with and does not prove; its label is the weakest label of its basis. An unknown names the test that would settle it: an existing
gate when one matches, else the command or run that would produce the missing evidence, else an explicit "no existing gate".
"""
from __future__ import annotations

from .research_terms import AUTHOR_CLAIM, OBSERVED, STATIC, VALIDATED, weakest

MAX_NAMES = 12


class Ledger:
    """Collects claims, hypotheses and unknowns with stable ids (C1.., H1.., U1..)."""

    def __init__(self) -> None:
        self.claims: list[dict] = []
        self.hypotheses: list[dict] = []
        self.unknowns: list[dict] = []

    def claim(self, section: str, text: str, label: str, evidence: list[str], source: str) -> str:
        ident = f"C{len(self.claims) + 1}"
        self.claims.append({"id": ident, "section": section, "text": text, "label": label, "evidence": evidence, "source": source})
        return ident

    def hypothesis(self, text: str, basis: list[str]) -> str:
        ident = f"H{len(self.hypotheses) + 1}"
        labels = [c["label"] for c in self.claims if c["id"] in basis]
        self.hypotheses.append({"id": ident, "text": text, "basis": basis, "status": "UNPROVEN", "label": weakest(labels)})
        return ident

    def unknown(self, text: str, test: dict, about: list[str]) -> str:
        ident = f"U{len(self.unknowns) + 1}"
        self.unknowns.append({"id": ident, "text": "unknown: " + text, "about": about, "test": test})
        return ident


def _names(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_NAMES])
    return shown + (f" (+{len(items) - MAX_NAMES} more)" if len(items) > MAX_NAMES else "")


def _test_for(gates: list[dict], fallback: str, commands: list[str] | None = None, names: list[str] | None = None) -> dict:
    """The test that settles an unknown: matching open gates first, else the commands/proposal given (never invented gate ids).

    `names` are the things the unknown is about; each gate lists which of them its id, title or commands mention, so a gate that matches
    the feature but never names the item is not presented as settling it."""
    term_gates = [g for g in gates if g["open"] and any(r.startswith("term") for r in g["reasons"])]
    mod_gates = [g for g in gates if g["open"] and g not in term_gates]
    chosen = term_gates or mod_gates
    if chosen:
        def mentioned(gate: dict) -> list[str]:
            text = f"{gate['id']} {gate['title']} {' '.join(gate['commands'])}".lower()
            return [n for n in (names or []) if n.lower() in text]
        listed = [{"id": g["id"], "state": g["state"], "title": g["title"], "names_mentioned": mentioned(g)} for g in chosen]
        unnamed = bool(names) and not any(g["names_mentioned"] for g in listed)
        proposed = f"no listed gate names these items: confirm that {listed[0]['id']}'s run observes them, extend it, or record a decision that they stay dropped" if unnamed else None
        return {"kind": "gate", "gates": listed, "commands": commands or [], "proposed": proposed}
    return {"kind": "none-existing", "gates": [], "commands": commands or [], "proposed": fallback}


def _where(row: dict, compare: dict) -> str:
    """`tree-id:file` of a concept row: the working copy's files when it has any, else the baseline's, else the first tree's."""
    for tree_id in (compare["working"], compare["baseline"], *row["files"]):
        if tree_id in row["files"]:
            return f"{tree_id}:{', '.join(row['files'][tree_id][:2])}"
    return "(no file)"


def feature_claims(ledger: Ledger, trees: list[dict]) -> None:
    for tree in trees:
        for term, info in tree["term_summary"].items():
            ledger.claim("feature", f"`{term}` occurs {info['hits']} time(s) in {info['files']} file(s) or jar entries of the {tree['label']} tree ({tree['rel']})", STATIC,
                         [f"{tree['rel']}/{e}" for e in info["examples"]], "text-search")
        absent = [t for t in tree["terms"] if t not in tree["term_summary"]]
        if absent:
            ledger.claim("feature", _absence(absent, tree), STATIC, [tree["rel"]], "text-search")


def _absence(absent: list[str], tree: dict) -> str:
    """Absence is only said of a tree whose code and data were all read; a spreadsheet or an archive that was not is named beside it (106.3 B8)."""
    where = f"the {tree['label']} tree ({tree['rel']})"
    lost, others = ([u["file"] for u in tree["unread"] if u["content"] is content] for content in (True, False))
    if lost:
        return f"{_names(absent)} not found in what could be read of {where}; {len(lost)} file(s) or jar entries were not read ({_names(lost)}), so this does not say it is absent"
    return f"no occurrence of {_names(absent)} in {where}" + (f"; not searched, being neither text nor code: {_names(others)}" if others else "")


def removal_claims(ledger: Ledger, removals: dict, dropped: dict, working_unread: bool = False) -> dict[str, str]:
    """Claims from REMOVALS.json (one per distinct decision) and dropped-features; returns removal target -> claim id."""
    ids: dict[str, str] = {}
    decisions: dict[tuple, list[dict]] = {}
    for entry in removals["entries"]:
        decisions.setdefault((entry["source"], entry["date"], entry["reason"]), []).append(entry)
    for (source, date, reason), entries in sorted(decisions.items()):
        checks = sorted({(c["artifact"], c["exists_in_working"]) for e in entries for c in e["artifact_checks"]})
        extra = "; artifacts named: " + ", ".join(f"{a} {'exists' if ok else 'NOT FOUND'} in working/" for a, ok in checks) if checks else ""
        targets = [f"{e['category']} {e['target']}" for e in entries]
        claim = ledger.claim("removals", f"recorded decision ({source}, {date}) on {len(entries)} item(s): {reason}{extra}. Items: {_names(targets)}", STATIC,
                             [f"{entries[0]['evidence'].split(' (')[0]} ({t})" for t in targets[:3]], "removals")
        ids.update({e["target"]: claim for e in entries})
    unexplained = [f"{i['category']} {i['item']}" for i in dropped["items"] if not i["explained"]]
    explained = [i for i in dropped["items"] if i["explained"]]
    if dropped["items"]:
        ledger.claim("removals", f"dropped-features against the old tree lists {len(dropped['items'])} item(s) naming the feature: {len(explained)} explained by a record, {len(unexplained)} not. Unexplained: {_names(unexplained)}"
                     + ("; the working copy was not read whole, so an item may be in what was not read" if working_unread else ""), STATIC,
                     [f"dropped-features {u}" for u in unexplained[:MAX_NAMES]] or ["dropped-features"], "dropped-features")
    return ids


def parity_claims(ledger: Ledger, parity: dict) -> None:
    row = parity["row"]
    if row is not None:
        stale = f"; {row['stale']}" if row["stale"] else ""
        shown = [f"{i['class']}: {i['item']}" for i in row["items"]]
        ledger.claim("removals", f"content-parity of the shipped {row['shipped']} against its original: verdict {row['verdict']}; {len(shown)} item(s) mention the feature" + (f": {_names(shown)}" if shown else "") + stale,
                     STATIC, ["Done/CONTENT_PARITY.json"], "content-parity")


def _run_scope(run: dict) -> str:
    """What the run may be quoted for. A run that did not pass is no evidence that anything worked, whatever it names (106.3 B13)."""
    if run["verdict"] != "PASS":
        named = "its record of this mod names the feature" if run["names_feature"] else "its record of this mod does not name the feature"
        return f"{named}; the run did not pass, so it is no evidence that the mod or the feature works"
    if run["names_feature"]:
        return "the record of this mod names the feature"
    where = ", only another part of it (another mod of the group, or the set-up) does" if run["named_elsewhere"] else ""
    return f"the record of this mod does not name the feature{where}, so it shows the mod loaded and ran, not that the feature behaved"


def live_claims(ledger: Ledger, live: dict) -> None:
    for run in live["runs"]:
        triage = ", ".join(f"{k} {v}" for k, v in sorted(run["triage"].items()))
        where = f" (workspace {run['workspace']})" if run["workspace"] else ""
        ledger.claim("live", f"run {run['test_id']} ({run['date']}) recorded verdict {run['verdict']} for {run['mod']} {run['version'] or '(version not recorded)'}{where}; {_run_scope(run)}"
                     + (f"; triage {triage}" if triage else ""), OBSERVED, [run["evidence"]], "live-record")


def gate_claims(ledger: Ledger, gates: list[dict]) -> None:
    for gate in gates:
        missing = f"; evidence not found: {', '.join(gate['evidence_missing'])}" if gate["evidence_missing"] else ""
        missing += f"; evidence that does not count: {', '.join(gate['evidence_rejected'])}" if gate["evidence_rejected"] else ""
        if gate["label"] == VALIDATED:
            covered = f"mod version {', '.join(gate['covered_versions'])}" if gate["covered_versions"] else "the gate does not record which mod version"
            ledger.claim("gates", f"gate {gate['id']} is PASS with evidence ({', '.join(gate['evidence_found'])}), set {gate['updated']}, {covered}: {gate['title']}{missing}", VALIDATED,
                         [f"gates.json {gate['id']}"], "gates")
        else:
            ledger.claim("gates", f"gate {gate['id']} is {gate['state']}: {gate['title']} (not validated{missing})", STATIC, [f"gates.json {gate['id']}"], "gates")


def changelog_claims(ledger: Ledger, changelogs: dict) -> None:
    """One AUTHOR CLAIM per changelog file naming the feature; a hint to confirm in code, never a basis for a hypothesis or an upgrade."""
    for entry in changelogs["files"]:
        tree, file, count = entry["tree"], entry["file"], entry["matching_lines"]
        quotes = [q for q in changelogs["quotes"] if (q["tree"], q["file"]) == (tree, file)]
        if not quotes:
            continue
        versions = sorted({q["version"] for q in quotes if q["version"]})
        shown = len({q["line"] for q in quotes})
        ledger.claim("changelog", f"the author's changelog {file} ({tree} tree) has {count} line(s) naming the feature" + (f" ({shown} quoted)" if shown < count else "")
                     + (f", under version(s) {_names(versions)}" if versions else ", no version heading found")
                     + "; what the author says changed, a hint to confirm in code", AUTHOR_CLAIM, [f"{tree}:{q['file']}:{q['line']}" for q in quotes[:3]], "author-changelog")


def decompiled_claims(ledger: Ledger, decompiled: dict) -> None:
    """One STATIC claim for the readable code: derived from bytecode by a decompiler, so a reading aid and not evidence of behaviour."""
    readable = [c for c in decompiled["classes"] if c["status"] in ("CACHED", "DECOMPILED")]
    if readable:
        ledger.claim("code", f"{len(readable)} class version(s) the feature terms touch were decompiled by Vineflower {decompiled['vineflower']} and are quoted below: {_names(sorted({c['class'] for c in readable}))}; "
                     "a derived reading aid, the bytecode stays authoritative", STATIC, [f"decompiled {c['class']} (jar sha256 {c['jar_sha256'][:12]})" for c in readable[:3]], "decompiler")


# `{base}` is the tree the changes are judged from.
CHANGE_TEXTS = (("absent-in-working", "absent from the working copy but present in the baseline ({base})"),
                ("text-only", "no longer defined or referenced in the working copy, while the name still occurs in its files; present in the baseline ({base})"),
                ("definition-gone", "still named in the working copy, but a class or row that carried the name in the baseline ({base}) is gone"),
                ("undetermined", "found in only part of the two trees, and the other was not read whole: neither dropped nor added is claimed"),
                ("moved", "present in both trees but in different files or another package"),
                ("added-in-working", "defined or referenced in the working copy and not in the baseline ({base})"),
                ("kept", "present in both trees in the same files"))


def _lost_name(row: dict, gone: list[str]) -> str:
    """The concept and, unless one definition of that very name is all there was, the full names of what is gone: `helper` may be two classes."""
    if row["change"] != "definition-gone" and gone == row["definitions_gone"] and len({text.partition(" ")[2].lower() for text in gone}) < 2:
        return row["concept"]
    return f"{row['concept']} (gone: {_names(gone)}" + (f"; new: {_names(row['definitions_new'])}" if row["definitions_new"] else "") + ")"


def _change_names(change: str, rows: list[dict]) -> list[str]:
    if change in ("absent-in-working", "definition-gone"):
        return [_lost_name(row, row["definitions_gone"]) for row in rows]
    if change == "text-only":
        return [f"{row['concept']} (in {', '.join(row['text_in'][:2])}{' and others' if len(row['text_in']) > 2 else ''})" for row in rows]
    return [row["concept"] for row in rows]


def _loss_hypotheses(ledger: Ledger, change: str, rows: list[dict], claim: str, removal_ids: dict[str, str], gates: list[dict]) -> None:
    """What a removal record explains, and what none does. A concept that lost two definitions of which one is recorded is in both."""
    recorded = [r for r in rows if r["removal_records"]]
    unrecorded = [r for r in rows if r["unrecorded"] or not r["removal_records"]]
    lost = "concept(s) in part" if change == "definition-gone" else "concept(s)"
    if recorded:
        basis = list(dict.fromkeys([claim] + [removal_ids[t] for row in recorded for t in row["removal_targets"] if t in removal_ids]))
        explained = [_lost_name(r, gone) if (gone := [text for text in r["definitions_gone"] if text not in r["unrecorded"]]) else r["concept"] for r in recorded]
        ledger.hypothesis(f"{len(recorded)} of these {lost} ({_names(explained)}) were removed or re-created on purpose, as a REMOVALS record states; the record is a decision, not proof the replacement behaves the same", basis)
    if unrecorded:
        named = _names([_lost_name(r, r["unrecorded"]) for r in unrecorded])
        where = "or stand where the tools do not read them as a definition (another kind of file, a source beside a jar, a damaged row)" if change == "text-only" else "or now live under a name the feature terms do not match"
        ledger.hypothesis(f"{len(unrecorded)} of these {lost} ({named}) were dropped with no recorded decision, {where}", [claim])
        test = _test_for(gates, "an owner decision recorded in REMOVALS.json, or a name search of working/ for the replacement",
                         ["python -m bridgeforge dropped-features <workspace>", "python -m bridgeforge lookup <class> --mod <working>"], [r["concept"] for r in unrecorded])
        ledger.unknown(f"whether {named} were dropped, renamed or redistributed", test, [claim])


def _change_claim(ledger: Ledger, change: str, text: str, rows: list[dict], compare: dict, removal_ids: dict[str, str], gates: list[dict]) -> None:
    names = _names(_change_names(change, rows))
    claim = ledger.claim("changes", f"{len(rows)} concept(s) {text.format(base=compare['baseline'])}: {names}", STATIC, [f"{r['concept']} @ {_where(r, compare)}" for r in rows[:MAX_NAMES]], "atlas+dseries")
    if change in ("absent-in-working", "text-only", "definition-gone"):
        _loss_hypotheses(ledger, change, rows, claim, removal_ids, gates)
    elif change == "undetermined":
        ledger.unknown(f"whether {names} were dropped or added", {"kind": "command", "gates": [], "commands": [], "proposed": "read the files the `unread files` inputs name, then run the report again"}, [claim])
    elif change == "moved":
        ledger.hypothesis(f"{len(rows)} concept(s) ({names}) were redistributed (same name, different file or package)", [claim])
    elif change == "added-in-working":
        ledger.hypothesis(f"{len(rows)} concept(s) ({names}) were added or re-created after the baseline", [claim])


def change_hypotheses(ledger: Ledger, compare: dict, removal_ids: dict[str, str], gates: list[dict]) -> None:
    """One claim and one hypothesis per kind of change between the baseline and working trees, with the unknown each leaves."""
    if compare["baseline"] is None or compare["working"] is None:
        ledger.unknown("which parts of the feature changed between versions: the case has no baseline (an old tree or an original of this mod) beside working/",
                       _test_for(gates, "intake the original archive beside working/ and rerun the report", []), [])
        return
    groups: dict[str, list[dict]] = {}
    for row in compare["rows"]:
        groups.setdefault(row["change"], []).append(row)
    for tree_id, folders in compare["baseline_gaps"].items():
        borrowed = sum(tree_id in row["judged_from"] for row in compare["rows"])
        ledger.claim("changes", f"the baseline ({compare['baseline']}) is partial: it lacks {_names(folders)}, which the {tree_id} tree has; what stands there ({borrowed} concept(s)) was judged from {tree_id}",
                     STATIC, [f"{tree_id}:{folder}/" for folder in folders[:MAX_NAMES]], "baseline")
    for change, text in CHANGE_TEXTS:
        if groups.get(change):
            _change_claim(ledger, change, text, groups[change], compare, removal_ids, gates)
    for link in compare["replacement_links"]:
        claim = ledger.claim("changes", f"{len(link['records'])} REMOVALS record(s) name {link['artifact']} as where the feature lives now; it exists in working/ and holds {len(link['concepts'])} feature concept(s): {_names(link['concepts'])}", STATIC,
                             [f"{link['artifact']} (concepts), reports/REMOVALS.json"], "removals+atlas+dseries")
        ledger.hypothesis(f"the removed classes were re-created in {link['artifact']} (the records say so and the artifact holds the feature's new classes); that it behaves like the original is not shown", [claim])
    runtime_test = _test_for(gates, "a live run of the revived mod that logs the feature's stages (a gate with needs.scenario would schedule it)", [])
    ledger.unknown("whether the working copy's feature behaves as the original did at runtime (static presence does not show behaviour)", runtime_test, [])
