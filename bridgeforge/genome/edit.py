"""94.G7: a gene edited on purpose, and the edit's independent verification.

An edit is a departure of a composition (`compose.py`): one passage of one file the genes brought, replaced once.

    {"kind": "edit", "file": "data/config/settings.json", "find": "\\"x_cost\\": 0.25", "replace": "\\"x_cost\\": 0.5",
     "expect": {"ref": "hullmod:x", "cargo": {"food": {"was": -25, "becomes": -50}, "lobster": {"was": 5, "becomes": 5}}},
     "by": "agent", "why": "..."}

Whoever makes the edit (an agent, as a rule) says beforehand what the game will show, before and after. `gene verify-edit CONTROL
RUN EDITED RUN` decides, from files neither side wrote: two compositions alike but for the edit, and one evaluated boot run of
each. It passes only when

1. the two mods differ in the edit's passage, its line in the credits and their name and text, byte for byte nowhere else;
2. each run booted exactly its own composition, unchanged since, passed, and showed everything it was staged to show;
3. both ran under the same conditions: core, game build, Java, launcher, and every other enabled mod, the probe included;
4. the unedited mod did what `was` says and the edited one what `becomes` says, read again from the runs' own logs, and no other
   cargo the runs measured moved differently.

`expect` travels with the check into the probe's config, so the run's evidence holds what was promised before it: a promise
changed afterwards is refused. An edit may not add, remove or rename a row, an id, a class or a top-level key.

Promise whole amounts: the game's cargo moves in whole units (RC8-81). Without the control run an edit that
does nothing could pass, because the donor may always have behaved so.
"""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

KIND = "gene-edit-verification"
FIELDS = ("file", "find", "replace", "expect", "by")
TOLERANCE = 0.05  # the probe prints cargo with one or two decimals
_TEXT = frozenset({".java", ".json", ".csv", ".ship", ".wpn", ".proj", ".variant", ".skin", ".system", ".faction"})
_AMOUNTS = re.compile(r"(?<!\S)(\S+?)=(-?\d+(?:\.\d+)?(?:E\d+)?)->(-?\d+(?:\.\d+)?(?:E\d+)?)->(-?\d+(?:\.\d+)?(?:E\d+)?)(?!\S| \(another)")


class EditError(ValueError):
    """The edit cannot be made, or the two runs cannot be compared."""


def expectation_problem(expect: object) -> str | None:
    if not isinstance(expect, dict) or not str(expect.get("ref", "")).startswith("hullmod:"):
        return "an edit's expect is {ref: 'hullmod:<id>', cargo: {...}}: a hull mod's use of cargo is what the probe can measure"
    cargo = expect.get("cargo")
    if not isinstance(cargo, dict) or not cargo:
        return "an edit's expect names at least one cargo"
    for name, change in cargo.items():
        if not isinstance(change, dict) or set(change) != {"was", "becomes"} or not all(
                isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v) for v in change.values()):
            return f"expect's {name} is {{was: number, becomes: number}}, the change over one day"
    if all(abs(change["was"] - change["becomes"]) <= 2 * TOLERANCE for change in cargo.values()):
        return "an edit whose expected effect is the unedited one cannot be verified"
    return None


def _replaced(text: str, departure: dict) -> str:
    count = text.count(departure["find"])
    if count != 1:
        raise EditError(f"{departure['file']} has the text to replace {count} times, not once")
    return text.replace(departure["find"], departure["replace"])


def _defines(relative: str, text: str) -> object:
    """What a file defines by name: a table's columns and ids, a JSON object's keys and own id, a script's package and classes. A row
    whose line starts with `#` does not exist for the game (RC8-47), so whether it does is part of what the table defines (106.3)."""
    from bridgeforge import game_csv
    from bridgeforge.genome.compose_checks import PACKAGE, table_key
    from bridgeforge.genome.insertion import _SPECS
    from bridgeforge.scan.scan_json import _parse_json

    suffix = Path(relative).suffix.lower()
    if suffix == ".java":
        return PACKAGE.findall(text), re.findall(r"\bclass\s+(\w+)", text)
    try:
        if suffix == ".csv":
            rows = [(cells, commented) for cells, _first, _end, commented in game_csv.records(text.lstrip("\ufeff"))]
            header = [cell.strip() for cell in rows[0][0]]
            return header, [(len(row), row[header.index(table_key(relative))].strip(), commented) for row, commented in rows[1:]]
        data = _parse_json(text.lstrip("\ufeff"))[0]
    except (ValueError, IndexError, csv.Error) as exc:
        raise EditError(f"{relative} cannot be read with the edit made: {exc}") from exc
    if not isinstance(data, dict):
        raise EditError(f"{relative} would not be a JSON object any more")
    return sorted(data), data.get(_SPECS[suffix][0][2]) if suffix in _SPECS else None


def apply_edit(mod: Path, departure: dict, genes: list[dict]) -> list[str]:
    """Replace the passage in the composed mod. Returns the changed file. Raises EditError, having written nothing."""
    from bridgeforge.licence_ledger import member_file
    from bridgeforge.safeio import atomic_write_text

    relative = departure["file"]
    if relative not in {member_file(m["path"]) for g in genes for m in g["members"]}:
        raise EditError(f"no gene of the design holds {relative}; an edit changes a gene's own file")
    path = mod / relative
    if path.suffix.lower() not in _TEXT:
        raise EditError(f"{relative} is not a text file an edit can change")
    problem = expectation_problem(departure["expect"])
    if problem:
        raise EditError(problem)
    if departure["expect"]["ref"] not in {p for g in genes for p in g["provides"]}:
        raise EditError(f"the edit expects something of {departure['expect']['ref']}, which no gene of the design provides")
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EditError(f"{relative} is not UTF-8: {exc}") from exc
    made = _replaced(text, departure)
    if made == text:
        raise EditError("the edit replaces the text with itself")
    if _defines(relative, text) != _defines(relative, made):
        raise EditError(f"the edit adds, removes or renames something {relative} defines")
    atomic_write_text(path, made, newline="")
    return [relative]


def edits_of(design: dict) -> list[dict]:
    return [d for d in design.get("departures") or [] if d.get("kind") == "edit"]


def cargo_changes(line: str) -> dict[str, float]:
    """{cargo: its change over the day with the hull mod} of a probe line, for the ones that held still the day before."""
    found = {}
    for name, start, still, after in _AMOUNTS.findall(line):
        if abs(float(start) - float(still)) <= TOLERANCE:
            found[name] = float(after) - float(still)
    return found


def _read(path: Path, what: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EditError(f"cannot read {what} {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise EditError(f"{path} is not a JSON object")
    return data


def _conditions(manifest_file: Path, log: Path, target: str) -> dict:
    """What a run ran under, apart from the mod it tested and that mod's checks."""
    from bridgeforge.genome.insertion import _LAUNCHED

    manifest = _read(manifest_file, "the run manifest")
    runtime = {k: v for k, v in (manifest.get("runtime") or {}).items() if k not in ("enabled_mods_sha256", "probe_config_sha256")}
    return {"game build": sorted(set(_LAUNCHED.findall(log.read_text(encoding="utf-8", errors="replace")))),
            "core": manifest.get("rig_core"), "Java and launcher": runtime,
            "other mods": {str(e.get("id")): e.get("staged_sha256") for e in manifest.get("enabled") or [] if e.get("id") != target}}


def _side(folder: Path, test_id: str) -> dict:
    """One composition with its boot run, checked to belong together and to be as they were."""
    from bridgeforge.genome.boot import BOOT_KIND
    from bridgeforge.genome.compose import RECORD, tree_identity
    from bridgeforge.genome.evidence import check
    from bridgeforge.run_manifest import _tree_hash, check_run_id

    check_run_id(test_id)
    record, gene = _read(folder / RECORD, "the composition record"), _read(folder / "gene.json", "the gene")
    name = f"boot-carrier-{test_id}.json"
    boot = _read(folder / name, "the boot evidence")
    problems = check(boot, gene, root=folder)
    if boot.get("kind") != BOOT_KIND or boot.get("test_id") != test_id or boot.get("boot_half") != "carrier":
        problems.append(f"{name} is not the evidence of the carrier's run {test_id}")
    if boot.get("mod_id") != record["design"]["id"]:
        problems.append(f"run {test_id} was of {boot.get('mod_id')}, not {record['design']['id']}")
    if boot.get("verdict") != "PASS" or record.get("verdict") != "PASS":
        problems.append(f"{folder.name}: the build reads {record.get('verdict')}, run {test_id} {boot.get('verdict')}; both must be PASS")
    if boot.get("composition") != record["design"]["id"] or boot.get("staged_sha256") != _tree_hash(folder / "work" / "carrier"):
        problems.append(f"run {test_id} did not boot {folder.name}'s mod")
    seen = boot.get("expression") or {}
    if seen.get("verdict") != "OBSERVED" or seen.get("problems"):
        problems.append(f"run {test_id} did not show all it was staged to show: {seen.get('verdict')} {'; '.join(seen.get('problems') or [])}")
    if boot.get("gene_checks") != record.get("expression_checks"):
        problems.append(f"run {test_id} was staged with other checks than {folder.name}'s record has now")
    if tree_identity(folder / "work" / "carrier") != record.get("tree"):
        problems.append(f"{folder.name}'s mod changed since it was composed")
    if problems:
        raise EditError("; ".join(problems))
    paths = {row["role"]: folder / row["path"] for row in boot["inputs"]}
    if not {"boot-log", "boot-manifest"} <= set(paths):
        raise EditError(f"{name} names no log or no run manifest")
    return {"conditions": _conditions(paths["boot-manifest"], paths["boot-log"], record["design"]["id"]), "record": record, "gene": gene, "mod": folder / "work" / "carrier", "log": paths["boot-log"], "evidence": name, "test_id": test_id}


def _same_but_for_the_edit(control: dict, edited: dict) -> tuple[list[dict], list[str]]:
    """(the edits, what else differs between the two mods)."""
    from bridgeforge.genome.compose import CHANGES, CREDITS, _tree, change_line

    ours, theirs = control["record"], edited["record"]
    edits = [d for d in edits_of(theirs["design"]) if d not in edits_of(ours["design"])]
    if len(edits) != 1:
        raise EditError(f"the edited design has {len(edits)} edits the control has not; one is verified at a time")
    problems = []
    if [d for d in theirs["design"].get("departures") or [] if d not in edits] != (ours["design"].get("departures") or []):
        problems.append("the designs differ in another departure")
    if ours["genes"] != theirs["genes"]:
        problems.append("the designs hold different genes")
    before, after = _tree(control["mod"]), _tree(edited["mod"])
    relative = edits[0]["file"]
    differ = sorted(p for p in {*before, *after} if before.get(p) != after.get(p) and p not in ("mod_info.json", CREDITS, relative))
    if differ:
        problems.append(f"the mods also differ in {', '.join(differ[:8])}")
    problems += [f"the runs differ in their {name}: {value} and {edited['conditions'][name]}"[:400]
                 for name, value in control["conditions"].items() if value != edited["conditions"][name] or not value]
    text = (control["mod"] / relative).read_bytes().decode("utf-8")
    if _replaced(text, edits[0]).encode("utf-8") != (edited["mod"] / relative).read_bytes():
        problems.append(f"{relative} is not the control's with the edit made")
    said = [(side["mod"] / CREDITS).read_text(encoding="utf-8").split("\n") for side in (control, edited)]
    if [line for line in said[0] if line not in said[1]] or [ln for ln in said[1] if ln not in (*said[0], "", CHANGES, change_line(edits[0]))]:
        problems.append("the credits differ in more than the edit's line")
    infos = [_read(side["mod"] / "mod_info.json", "mod_info.json") for side in (control, edited)]
    ours_info, theirs_info = ({k: v for k, v in info.items() if k not in ("id", "name", "version", "description")} for info in infos)
    if ours_info != theirs_info:
        problems.append("the two mod_info.json differ in more than their name and text")
    return edits, problems


def _measured(side: dict, ref: str) -> dict[str, float]:
    """The hull mod's cargo changes in the run's own log; {} without exactly one OK line and no FAIL."""
    from bridgeforge.genome.expression import CHECK
    from bridgeforge.probe.probe_record import _PROBE_LINE

    lines = []
    for line in side["log"].read_text(encoding="utf-8", errors="replace").splitlines():
        match = _PROBE_LINE.search(line)
        if match and match["check"] == CHECK and match["subject"] == ref:
            lines.append((match["status"], match["detail"]))
    return cargo_changes(lines[0][1]) if len(lines) == 1 and lines[0][0] == "OK" else {}


def verify(control: Path, control_run: str, edited: Path, edited_run: str) -> dict:
    """Judge the edit and write `gene-edit-<edited run>.json` beside the edited composition. Raises EditError when the two cannot be
    compared; an edit that did not do what was said is a FAIL, which is written too."""
    from bridgeforge.file_hash import sha256_file
    from bridgeforge.genome.evidence import header
    from bridgeforge.safeio import atomic_write_json

    control, edited = Path(control).resolve(), Path(edited).resolve()
    if control == edited or control_run == edited_run:
        raise EditError("the control and the edited composition are two builds with a run each")
    out = edited / f"gene-edit-{edited_run}.json"
    if out.exists():
        raise EditError(f"{out.name} exists; an edit is verified once per run")
    sides = (_side(control, control_run), _side(edited, edited_run))
    edits, problems = _same_but_for_the_edit(*sides)
    expect, rows = edits[0]["expect"], []
    staged = next((c.get("expect") for c in sides[1]["record"]["expression_checks"] if c["ref"] == expect.get("ref")), None)
    problem = expectation_problem(expect) or (None if staged == expect["cargo"] else "the edit's expect is not what the run was staged with")
    if problem:
        raise EditError(problem)
    measured = [_measured(side, expect["ref"]) for side in sides]
    for cargo in sorted({*measured[0], *measured[1]} - set(expect["cargo"])):
        ours, theirs = (seen.get(cargo) for seen in measured)
        if ours is None or theirs is None or abs(ours - theirs) > TOLERANCE:
            problems.append(f"{cargo}, which the edit does not mention, changed by {ours} without it and {theirs} with it")
    for key, side, seen in zip(("was", "becomes"), sides, measured, strict=True):
        for cargo, change in sorted(expect["cargo"].items()):
            value = seen.get(cargo)
            held = value is not None and abs(value - change[key]) <= TOLERANCE
            rows.append({"run": side["test_id"], "cargo": cargo, "side": key, "expected": change[key], "measured": value, "held": held})
            if not held:
                problems.append(f"{side['test_id']}: {cargo} changed by {value}, not {change[key]}")
    record = {**header(KIND, sides[1]["gene"], root=edited, inputs=[("composition", "composition.json"), ("boot", sides[1]["evidence"])],
                       verdict="FAIL" if problems else "PASS"),
              "edit": edits[0], "control": {"composition": sides[0]["record"]["design"]["id"], "tree": sides[0]["record"]["tree"], "run": control_run,
                          "sha256": {name: sha256_file(control / name) for name in ("composition.json", sides[0]["evidence"])}},
              "edited": {"composition": sides[1]["record"]["design"]["id"], "tree": sides[1]["record"]["tree"], "run": edited_run},
              "conditions": sides[1]["conditions"],
              "measured": rows, "problems": problems}
    atomic_write_json(out, record, indent=2)
    return {**record, "written": str(out)}


def add_parser(gene_sub) -> None:
    command = gene_sub.add_parser("verify-edit", help="judge an edited gene from two evaluated boot runs, of the composition without the edit "
                                                      "and with it: only the edit differs, and the game showed what the edit said (94.G7)")
    command.add_argument("control", type=Path, help="the composition without the edit")
    command.add_argument("control_run", help="its evaluated boot run")
    command.add_argument("edited", type=Path, help="the composition with the edit; the evidence is written there")
    command.add_argument("edited_run", help="its evaluated boot run")
    command.add_argument("--json", action="store_true")


def run_cli(args) -> int:
    import sys

    try:
        result = verify(args.control, args.control_run, args.edited, args.edited_run)
    except (EditError, OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"edit of {result['edit']['file']}: {result['verdict']}")
        for row in result["measured"]:
            print(f"  {'OK  ' if row['held'] else 'FAIL'} {row['run']}: {row['cargo']} {row['measured']} (said {row['expected']})")
        for text in result["problems"]:
            print(f"  {text}")
        print(f"Written: {result['written']}")
    return 0 if result["verdict"] == "PASS" else 1
