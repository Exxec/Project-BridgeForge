"""`bridgeforge atlas migrations OLD NEW | --pairs-from QUEUE` (ROADMAP-3 81.2): API replacements mined from mod version pairs.

Per pair of mod folders, each class present in both (matched by class name) yields the API symbols referenced only in OLD
and only in NEW. Replacements are clustered across pairs: an old symbol is paired with a new one when they share the owning
class (1:1 inside that class), share a method/field/class simple name, or (with `--old-api/--new-api`) api-diff lists the
new one as a same-name/same-signature candidate. Output is PROPOSALS ONLY, labelled STATIC (constant pools and import
regexes, nothing is run); a rule seen in >= 3 independent mods is R4-eligible, which still needs an owner ruling.
Independent = distinct mod ids, with mods whose mod_info author matches counted as one family.
"""
from __future__ import annotations

import json
import re
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from .atlas import _extractor_digest, discover_mods, mod_identity, version_key
from .atlas_census import API_PREFIX, dotted, member_symbol, qualified_uses, read_jar_classes, read_loose
from ..progress import Checkpoint
from ..safeio import atomic_write_text
from bridgeforge.scan.scanner import _load_lenient_json_file, _loaded_mod_jars
from ..zipsafe import ENTRY_ERRORS, read_limited

R4_MIN_MODS = 3
EXAMPLES = 3
EXTRACT_SUFFIXES = (".java", ".jar", "mod_info.json")
Symbol = tuple[str, str]  # (kind, dotted symbol)


class Pair(NamedTuple):
    label: str
    old: Path
    new: Path
    old_version: str = ""
    new_version: str = ""


def class_symbols(root: Path, unread: list[str] | None = None) -> dict[str, dict[Symbol, str]]:
    """class name (dotted) -> {(kind, API symbol): first place seen}, from a mod's loaded jars and loose Java. `unread` takes the jars
    and classes that could not be read."""
    out: dict[str, dict[Symbol, str]] = defaultdict(dict)
    for jar in _loaded_mod_jars(root):
        for entry in read_jar_classes(root, jar, frozenset(), unread):
            target = out[dotted(entry.name)]
            for ref in entry.refs:
                if ref.owner.startswith(API_PREFIX) and ref.name not in ("<init>", "<clinit>"):
                    target.setdefault((ref.kind, member_symbol(ref)), entry.rel)
    for item in read_loose(root):
        target = out[(item.package + "." if item.package else "") + item.rel.rsplit("/", 1)[-1].removesuffix(".java")]
        for simple, full in item.imports.items():
            if full.startswith("com.fs."):
                target.setdefault(("class", full), item.rel)
                for kind, name in qualified_uses(item, simple):
                    target.setdefault((kind, f"{full}.{name}"), item.rel)
    return out


def _split(symbol: Symbol) -> tuple[str, str]:
    """(owner, member name); a class has an empty member name."""
    kind, text = symbol
    if kind == "class":
        return text, ""
    owner, _, name = text.rpartition(".")
    return owner, name


def _simple(text: str) -> str:
    return text.rsplit(".", 1)[-1]


def _signature_compatible(entry: dict, cand_owner: str, cand_name: str) -> bool:
    from .atlas_census_report import _owner_of

    return any(_owner_of(text) == (cand_owner, cand_name) for text in entry.get("elsewhere", []))


def api_removal(catalogue: dict | None, symbol: Symbol) -> tuple[bool, set[Symbol], set[Symbol]]:
    """(removed in the new API?, all api-diff candidates, signature-compatible candidates) for an old symbol."""
    from .atlas_census_report import removed_entries

    if not catalogue:
        return True, set(), set()
    owner, member = _split(symbol)
    entries = removed_entries(catalogue, owner, member)
    candidates: set[Symbol] = set()
    compatible: set[Symbol] = set()
    for entry in entries:
        for cand_owner, cand_name in entry["candidates"]:
            candidate = (symbol[0], cand_owner if symbol[0] == "class" else f"{cand_owner}.{cand_name}")
            candidates.add(candidate)
            if symbol[0] == "class" or _signature_compatible(entry, cand_owner, cand_name):
                compatible.add(candidate)
    return bool(entries), candidates, compatible


def _group_by_owner(symbols) -> dict[str, list[Symbol]]:
    groups: dict[str, list[Symbol]] = defaultdict(list)
    for symbol in symbols:
        if symbol[0] != "class":
            groups[_split(symbol)[0]].append(symbol)
    return groups


def class_replacements(only_old: dict[Symbol, str], only_new: dict[Symbol, str], catalogue: dict | None) -> list[tuple]:
    """(old, new, kind, reason, replacement class, old example, new example) for one class's differing API references."""
    removed = {s: api_removal(catalogue, s) for s in only_old}
    olds = [s for s in only_old if removed[s][0]]
    owners_old, owners_new = _group_by_owner(olds), _group_by_owner(only_new)
    found = []
    for old in olds:
        _removed, candidates, compatible = removed[old]
        for new in only_new:
            if new[0] != old[0] or new[1] == old[1]:
                continue
            same_name = _simple(old[1]) == _simple(new[1])
            owner = _split(old)[0]
            same_owner = (old[0] != "class" and owner == _split(new)[0]
                          and len(owners_old[owner]) == 1 and len(owners_new[owner]) == 1)
            listed = new in candidates
            if not (same_name or same_owner or listed):
                continue
            reason = "api-diff" if listed else "same-name" if same_name else "same-owner"
            kind = ("pure-rename" if new in compatible else "needs-code-change") if catalogue else "unknown (no api-diff)"
            found.append((old[1], new[1], old[0], reason, kind, only_old[old], only_new[new]))
    return found


def pair_replacements(old_root: Path, new_root: Path, catalogue: dict | None, unread: list[str] | None = None) -> list[tuple]:
    unread = [] if unread is None else unread
    sides = []
    for side, root in (("old", old_root), ("new", new_root)):
        missed: list[str] = []
        sides.append(class_symbols(root, missed))
        unread += [f"{side} {item}" for item in missed]
    old_classes, new_classes = sides
    found = []
    for name in sorted(old_classes.keys() & new_classes.keys()):
        old, new = old_classes[name], new_classes[name]
        only_old = {s: e for s, e in old.items() if s not in new}
        only_new = {s: e for s, e in new.items() if s not in old}
        if only_old and only_new:
            found += [(*row, name) for row in class_replacements(only_old, only_new, catalogue)]
    return found


def _identity(old: Path, new: Path) -> tuple[str, str]:
    """(mod id, author family key) of a pair; the family is the author text, or the id when none is given."""
    ident = mod_identity(new) or mod_identity(old)
    mod_id = ident[0] if ident else new.name
    for root in (new, old):
        info = _load_lenient_json_file(root / "mod_info.json")
        author = info.get("author") if isinstance(info, dict) else None
        if isinstance(author, str) and author.strip():
            return mod_id, "author:" + " ".join(author.lower().split())
    return mod_id, "id:" + mod_id


def mine(pairs: list[Pair], catalogue: dict | None = None, progress=None, checkpoint: Path | None = None) -> dict:
    """`checkpoint`: a file that keeps each finished pair's replacements, so an interrupted run resumes (long-running rule;
    ROADMAP-3 96.5 A3). It is used only when the pair labels are unique, and removed when the run completes. The header
    names the API jars by the SHA-256 the catalogue records, so a run with other `--old-api`/`--new-api` jars starts
    afresh. A pair is known by its label: a pair whose folders changed between the interrupted run and its resume keeps
    its rows (queue pairs are extracted afresh each run, so their files' times say nothing)."""
    rules: dict[tuple[str, str], dict] = {}
    scanned = []
    labels = [pair.label for pair in pairs]
    # A dict, not a list: Checkpoint takes a list holding the same items for the same run, and swapped jars are not.
    api = {side: (catalogue.get(side) or {}).get("sha256") for side in ("old", "new")} if catalogue else None
    header = {"command": "atlas migrations", "format": 2,  # 2: each pair keeps what could not be read of it
              "pairs": labels, "api_jars_sha256": api, "code": _extractor_digest()}
    with Checkpoint(checkpoint if len(set(labels)) == len(labels) else None, header) as done:
        for index, pair in enumerate(pairs, 1):
            mod_id, family = _identity(pair.old, pair.new)
            cached = done.get(pair.label)
            unread: list[str] = list(cached["unread"]) if cached is not None else []
            rows = [tuple(row) for row in cached["rows"]] if cached is not None else pair_replacements(pair.old, pair.new, catalogue, unread)
            if cached is None:
                done.add(pair.label, {"rows": [list(row) for row in rows], "unread": unread})
            scanned.append({"pair": pair.label, "mod": mod_id, "replacements": len(rows), "unread": unread,
                            "old_version": pair.old_version, "new_version": pair.new_version})
            if progress:
                progress(f"[{index}/{len(pairs)}] {pair.label}: {len(rows)} replacement(s)" + (f", {len(unread)} jar(s) or class(es) NOT READ" if unread else "") + (" (from checkpoint)" if cached is not None else ""))
            _add_rules(rules, rows, mod_id, family)
        done.finish()
    return _rules_report(rules, catalogue, scanned)


def _add_rules(rules: dict, rows: list, mod_id: str, family: str) -> None:
    for old, new, symbol_kind, reason, compat, old_example, new_example, cls in rows:
        rule = rules.setdefault((old, new), {"old": old, "new": new, "symbol_kind": symbol_kind, "reason": reason,
                                             "kind": compat, "mods": {}, "old_examples": [], "new_examples": []})
        rule["mods"].setdefault(mod_id, family)
        for key, example in (("old_examples", old_example), ("new_examples", new_example)):
            text = f"{mod_id}: {example} ({cls})"
            if len(rule[key]) < EXAMPLES and text not in rule[key]:
                rule[key].append(text)


def _rules_report(rules: dict, catalogue: dict | None, scanned: list[dict]) -> dict:
    out = []
    for rule in rules.values():
        independent = len(set(rule["mods"].values()))
        out.append({**{k: rule[k] for k in ("old", "new", "symbol_kind", "reason", "kind", "old_examples", "new_examples")},
                    "mods": sorted(rule["mods"]), "independent_mods": independent, "r4_eligible": independent >= R4_MIN_MODS})
    out.sort(key=lambda r: (-r["independent_mods"], -len(r["mods"]), r["old"], r["new"]))
    return {"label": "STATIC", "status": "PROPOSALS ONLY (never applied)", "api_diff": bool(catalogue), "pairs": scanned,
            "rules": out, "r4_eligible": sum(r["r4_eligible"] for r in out), "r4_min_mods": R4_MIN_MODS}


# ---------------------------------------------------------------- pair discovery

def _extract_zip(archive: Path, target: Path) -> None:
    root = target.resolve()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.lower().endswith(EXTRACT_SUFFIXES):
                continue
            dest = (target / info.filename).resolve()
            if root not in dest.parents:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(read_limited(z, info))


_STAGES = {"dev": 0, "alpha": 1, "beta": 2, "pre": 3, "prerelease": 3, "pre-release": 3, "rc": 3}
_TEST_VERSION = re.compile(r"(?<![A-Za-z])(?P<stage>dev|alpha|beta|pre-?release|pre|rc)(?![A-Za-z])", re.IGNORECASE)


def _identities(folder: Path) -> dict[str, tuple[Path, str]]:
    """{mod id: (its folder, its version)} for each mod in `folder`; the first copy of an id."""
    found: dict[str, tuple[Path, str]] = {}
    for root in discover_mods(folder) if folder.is_dir() else []:
        ident = mod_identity(root)
        if ident:
            found.setdefault(ident[0], (root, ident[1]))
    return found


def _order(version: str) -> tuple:
    """(the numbers, a test version before the final one, its stage, its own numbers). Trailing zeros say nothing."""
    def numbers(text: str) -> tuple[int, ...]:
        found = list(version_key(text)[0])
        while found and not found[-1]:
            found.pop()
        return tuple(found)

    stage = _TEST_VERSION.search(version)
    if stage is None:
        return numbers(version), 1, 0, ()
    before, after = numbers(version[:stage.start()]), numbers(version[stage.end():])
    return (before, 0, _STAGES[stage["stage"].lower()], after) if before else (after, 0, _STAGES[stage["stage"].lower()], ())


def _older(version: str, than: str) -> bool:
    """Whether `version` is the lower one: "1" is not older than "1.0", and "2.0-RC1" comes before "2.0"."""
    return _order(version) < _order(than)


def _same_mods(label: str, old: dict[str, tuple[Path, str]], new: dict[str, tuple[Path, str]], skipped: list[str]) -> list[Pair]:
    """A pair per mod id both sides hold. The first mod of a pack used to be taken, so one mod was compared with another (106.3)."""
    if old and new and not old.keys() & new.keys():
        skipped.append(f"{label}: other mod ids on each side ({', '.join(sorted(old))} / {', '.join(sorted(new))})")
    pairs = []
    for mod_id in sorted(old.keys() & new.keys()):
        (old_root, old_version), (new_root, new_version) = old[mod_id], new[mod_id]
        name = label if len(old.keys() & new.keys()) == 1 else f"{label} {mod_id}"
        if _older(new_version, old_version):
            skipped.append(f"{name}: {new_version} is older than {old_version}, no upgrade")
            continue
        pairs.append(Pair(name, old_root, new_root))
    return pairs


def _shipped(folder: Path, scratch: Path, skipped: list[str]) -> dict[str, tuple[Path, str]]:
    """The mods in an archive folder's shipped zips, extracted under `scratch`: of each id the highest version, by its numbers."""
    best: dict[str, tuple[Path, str]] = {}
    for number, archive in enumerate(sorted(z for z in folder.glob("*.zip") if "with-readme" not in z.name)):
        target = scratch / folder.name / str(number)
        try:
            _extract_zip(archive, target)
        except (*ENTRY_ERRORS, ValueError) as exc:  # encrypted, damaged, or packed in a way Python cannot read
            skipped.append(f"{folder.name}/{archive.name}: cannot be read ({type(exc).__name__}: {exc})")
            continue
        for mod_id, found in _identities(target).items():
            if mod_id not in best or _older(best[mod_id][1], found[1]):
                best[mod_id] = found
    return best


def _done_originals(folder: Path) -> dict[str, tuple[Path, str]]:
    return _identities(folder / "original" / "extracted") or _identities(folder / "original")


def queue_pairs(queue: Path, scratch: Path, skipped: list[str] | None = None) -> list[Pair]:
    """Each workspace's original/ vs working/, and each Done/ original vs its shipped zip (extracted under `scratch`), the same mod id
    on both sides. `skipped` takes what gave no pair, and why."""
    from ..live.live_trust import comparison_root

    skipped, pairs = [] if skipped is None else skipped, []
    for folder in sorted(p for p in queue.iterdir() if p.is_dir() and not p.name.startswith("_")):
        if not (folder / "working" / "mod_info.json").is_file():
            continue
        label, root = f"{folder.name} (original vs working)", comparison_root(folder)
        if root is None:
            if _identities(folder / "original"):
                skipped.append(f"{label}: original/ holds several mods, none with the working copy's id")
            continue
        pairs += _same_mods(label, _identities(root), _identities(folder / "working"), skipped)
    done = queue.parent / "Done"
    for folder in sorted(p for p in done.iterdir() if p.is_dir() and not p.name.startswith("_")) if done.is_dir() else []:
        originals = _done_originals(folder)
        if originals:
            pairs += _same_mods(f"{folder.name} (Done original vs shipped zip)", originals, _shipped(folder, scratch, skipped), skipped)
    return pairs


def json_pairs(path: Path) -> list[Pair]:
    """Pairs listed in a `corpus releases` pairs.json; a pair whose folders are gone or hold no mod_info.json is an error, not skipped."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = data["pairs"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{path} is not a pairs.json ({exc})") from None
    pairs = []
    for row in rows:
        old, new = Path(row["old"]), Path(row["new"])
        for folder in (old, new):
            if not (folder / "mod_info.json").is_file():
                raise ValueError(f"{path}: {folder} holds no mod_info.json (moved or deleted since the inventory?)")
        pairs.append(Pair(str(row["label"]), old, new, str(row.get("old_version", "")), str(row.get("new_version", ""))))
    return pairs


def queue_originals(queue: Path) -> list[Path]:
    """Every mod in the workspaces' and archives' original/ folders."""
    found = [_identities(folder / "original") for folder in sorted(queue.iterdir()) if folder.is_dir() and not folder.name.startswith("_")]
    done = queue.parent / "Done"
    found += [_done_originals(folder) for folder in sorted(done.iterdir())
              if folder.is_dir() and not folder.name.startswith("_")] if done.is_dir() else []
    return [root for mods in found for root, _version in mods.values()]


def installed_pairs(queue: Path, installed: Path, skipped: list[str] | None = None) -> list[Pair]:
    """Queue/Done originals paired with the INSTALLED mod of the same id when that is a later version (upstream evolution).
    `skipped` takes the ones whose installed copy is older: mined backwards, a downgrade reads as an upgrade."""
    skipped = [] if skipped is None else skipped
    by_id = _identities(installed)
    pairs, seen = [], set()
    for original in queue_originals(queue):
        ident = mod_identity(original)
        found = by_id.get(ident[0]) if ident else None
        if ident and found and found[1] != ident[1] and (ident[0], ident[1]) not in seen:
            seen.add((ident[0], ident[1]))
            label = f"{ident[0]} {ident[1]} -> installed {found[1]}"
            if _older(found[1], ident[1]):
                skipped.append(f"{label}: the installed copy is older, no upgrade")
                continue
            pairs.append(Pair(label, original, found[0], ident[1], found[1]))
    return pairs


# ---------------------------------------------------------------- output

def migrations_text(data: dict, top: int = 25) -> str:
    lines = [f"atlas migrations (STATIC, {data['status']}): {len(data['pairs'])} pair(s), {len(data['rules'])} candidate rule(s), "
             f"{data['r4_eligible']} R4-eligible (>= {data['r4_min_mods']} independent mods)"]
    if not data["api_diff"]:
        lines.append("  no --old-api/--new-api given: every differing symbol is a candidate and pure-rename cannot be judged")
    unread = [f"{pair['pair']}: {'; '.join(pair['unread'][:EXAMPLES])}" + (f"; and {len(pair['unread']) - EXAMPLES} more" if len(pair["unread"]) > EXAMPLES else "")
              for pair in data["pairs"] if pair["unread"]]
    if unread:
        lines += [f"  NOT READ WHOLE, so a rule from it may be missing: {len(unread)} pair(s)", *(f"      {item}" for item in unread)]
    if data.get("skipped"):
        lines += [f"  not compared: {len(data['skipped'])}", *(f"      {item}" for item in data["skipped"])]
    for rule in data["rules"][:top]:
        flag = " [R4-eligible]" if rule["r4_eligible"] else ""
        lines.append(f"  {rule['old']} -> {rule['new']} [{rule['kind']}, {rule['reason']}]: {rule['independent_mods']} independent mod(s){flag}")
        lines.append(f"      old: {'; '.join(rule['old_examples'])}")
        lines.append(f"      new: {'; '.join(rule['new_examples'])}")
    return "\n".join(lines)


def migrations_markdown(data: dict, top: int = 100) -> str:
    lines = ["# Migration candidates (STATIC, proposals only)", "",
             f"{len(data['pairs'])} pair(s); {len(data['rules'])} candidate rule(s); {data['r4_eligible']} R4-eligible "
             f"(>= {data['r4_min_mods']} independent mods). Nothing here is applied; R4 needs an owner ruling.", "",
             *([f"- not compared: {item}" for item in data.get("skipped", [])] + [""] if data.get("skipped") else []),
             "| old | new | kind | independent mods | R4 | example (old) | example (new) |", "|---|---|---|---|---|---|---|"]
    for rule in data["rules"][:top]:
        old_cell = "<br>".join(e.replace("|", "\\|") for e in rule["old_examples"])
        new_cell = "<br>".join(e.replace("|", "\\|") for e in rule["new_examples"])
        lines.append(f"| `{rule['old']}` | `{rule['new']}` | {rule['kind']} ({rule['reason']}) | {rule['independent_mods']} "
                     f"({', '.join(rule['mods'][:6])}) | {'yes' if rule['r4_eligible'] else 'no'} | {old_cell} | {new_cell} |")
    return "\n".join(lines) + "\n"


NL = chr(10)


def write_outputs(data: dict, folder: Path, stem: str = "MIGRATIONS") -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    md, js = folder / f"{stem}.md", folder / f"{stem}.json"
    atomic_write_text(md, migrations_markdown(data))
    atomic_write_text(js, json.dumps(data, indent=2, ensure_ascii=False) + NL)
    return [md, js]


def run_migrations(args, emit, say) -> int:
    from ..api_diff import diff_api_jars

    if bool(args.old_api) != bool(args.new_api):
        raise ValueError("give both --old-api and --new-api, or neither")
    catalogue = diff_api_jars(args.old_api, args.new_api) if args.old_api else None
    skipped: list[str] = []
    with tempfile.TemporaryDirectory(prefix="bf-migrations-") as scratch:
        pairs = [Pair(f"{args.old.name} -> {args.new.name}", args.old, args.new)] if args.old and args.new else []
        if args.pairs_from:
            pairs += queue_pairs(args.pairs_from, Path(scratch), skipped)
        if args.pairs_json:
            pairs += json_pairs(args.pairs_json)
        if args.pairs_installed:
            if not args.installed:
                raise ValueError("--pairs-installed needs --installed MODS_DIR")
            pairs += installed_pairs(args.pairs_installed, args.installed, skipped)
        for item in skipped if not args.quiet else []:
            say(f"not compared: {item}")
        if not pairs:
            raise ValueError("give OLD_DIR NEW_DIR, --pairs-from QUEUE, --pairs-json FILE or --pairs-installed QUEUE (no pairs found)")
        checkpoint = Path(args.write) / f"{args.stem}.partial.jsonl" if args.write else None  # 96.5 A3: resume with --write
        data = mine(pairs, catalogue, None if args.quiet else say, checkpoint=checkpoint)
    data["skipped"] = skipped
    if args.write:
        for path in write_outputs(data, args.write, args.stem):
            say(f"wrote {path}")
    emit(args, data, migrations_text(data, args.top))
    return 0
