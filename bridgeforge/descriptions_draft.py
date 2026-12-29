"""`bridgeforge descriptions draft WORKSPACE|QUEUE` (ROADMAP item 73 D1; owner decision 2026-10-14: crafted drafts allowed).

Fills `reports/description-drafts.md` for every hull, weapon and ship system the mod still has no codex description
for, in the table `descriptions.parse_draft` reads, from the first source that has the id:

1. another version of the same mod (a mod root with the same `mod_info.json` id: a sibling workspace's `working/` or
   `original/`, or any folder named with `--version-source`, e.g. `Done/`),
2. a sibling mod of the same queue (`sibling_assets.sibling_roots`; a row only when every sibling row for that id and
   type has the same texts),
3. a crafted draft written by an agent from the mod's own data (skipped with `--no-crafted`).

Every row names its source in a fourth column (`version: <Mod>`, `sibling: <Mod>`, `crafted`), a copied one also its file, from
which `descriptions apply` takes the whole row. Only `crafted` rows are
listed as crafted in BRIDGEFORGE_CREDITS.txt by `descriptions apply` (text taken from another copy of the mod is the
author's own). Nothing here edits the mod: the owner reviews the sheet, then runs `descriptions apply`.

The agent is a callable `crafter(chunk_file: Path) -> str` that edits the JSON chunk file in place (the same contract as
`translate_batch.agent_translator`); tests inject a stub. Every returned text is checked (filled, one line, two to
four sentences, no CJK, no table pipe) and a rejected one stays listed as unresolved.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Callable, NamedTuple

from .agent_command import AgentTimeout
from .progress import Checkpoint, report
from .safeio import atomic_write_text

DRAFT_RELATIVE = Path("reports") / "description-drafts.md"
DEFAULT_CHUNK = 25
MIN_SENTENCES, MAX_SENTENCES = 2, 4
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")
_SENTENCE_END = re.compile(r"[.!?](?:[\"')\]]*)(?:\s|$)")
PROMPT = """You are writing Starsector codex descriptions. Edit ONLY the file {file} in the current folder.
It is JSON with "entries": fill every entries[].text. Each entry has "facts" taken from the mod's own data (kind, name, size,
role, manufacturer, damage, range, hints, the system's spec type). Write two to four sentences of plain English in the tone of
the mod's other text, using only those facts and general ship, weapon or system function. Invent no lore names, factions,
people, places or events, and claim no mechanic the facts do not show (no costs, side effects or numbers of your own).
Read the facts literally: hints STRIKE means a heavy blow against single targets, not general use; PD means point defense;
a system's spec_type says what it does (TELEPORTER moves the ship instantly, PHASE_CLOAK phases it, BURN_DRIVE or
ENGINE_MOD is a burst of speed, STAT_MOD changes the ship's stats, WEAPON fires something); hull_size is the ship's class
(FRIGATE, DESTROYER, CRUISER, CAPITAL_SHIP), so do not call a frigate a destroyer. One line per text, no vertical bars,
no markdown. Do not add, remove or reorder entries or change any other field."""

TYPE_FOR_KIND = {"hull": "SHIP", "weapon": "WEAPON", "ship-system": "SHIP_SYSTEM"}
_FACT_COLUMNS = ("name", "designation", "tech/manufacturer", "size", "type", "system id", "primaryRoleStr", "role",
                 "damage/shot", "damage/second", "range", "hints", "fighter bays", "max speed", "defense id", "active", "cooldown")
# Spec-file fields that decide what a thing is (ROADMAP-3 items 92.15/92.30, 2026-11-16): 13 of 23 crafted rows in the six-mod
# batch contradicted them (a TELEPORTER system as a weapons overdrive, a 2800-damage STRIKE gun as general purpose, a FRIGATE
# hull as a destroyer), because the agent saw only names and roles.
_SPEC_FIELDS = {"hull": ("hullSize",), "weapon": ("type", "size", "specClass"), "ship-system": ("type", "aiType")}

Crafter = Callable[[Path], str]


def agent_crafter(agent: str, timeout: int = 1500) -> Crafter:
    """A crafter that runs `agent` (agent_command.TEXT_AGENT by default) in the chunk's folder with PROMPT on stdin."""
    from bridgeforge.agent_command import run_text_agent
    from bridgeforge.escalation.escalation import resolve_agent_command

    command = resolve_agent_command(agent)

    def run(chunk_file: Path) -> str:
        return run_text_agent(command, PROMPT.format(file=chunk_file.name), chunk_file.parent, timeout)
    return run


def _mod_id(root: Path) -> str | None:
    from bridgeforge.scan.scanner import _load_lenient_json_file

    info = _load_lenient_json_file(root / "mod_info.json") if (root / "mod_info.json").is_file() else None
    return str(info.get("id")) if isinstance(info, dict) and info.get("id") else None


def version_roots(workspace: Path, extra: list[Path] | None = None) -> list[Path]:
    """Other mod roots that carry the same mod id as this workspace: sibling workspaces and the `extra` folders (looked
    through two levels, so `Done/` and a reference rig's `mods/` work)."""
    from .sibling_assets import sibling_roots

    mod_id = _mod_id(Path(workspace) / "working")
    if not mod_id:
        return []
    candidates = list(sibling_roots(workspace))
    for base in extra or []:
        base = Path(base).expanduser()
        if not base.is_dir():
            continue
        candidates += [base] if (base / "mod_info.json").is_file() else []
        for child in sorted(p for p in base.iterdir() if p.is_dir()):
            candidates += [child] if (child / "mod_info.json").is_file() else sorted(p for p in child.iterdir() if (p / "mod_info.json").is_file())
    return [root for root in dict.fromkeys(candidates) if _mod_id(root) == mod_id]


def _owner(root: Path) -> str:
    """The workspace folder name a root belongs to (working/, original/<Mod>/ or a folder named directly)."""
    parts = root.parts
    for marker in ("working", "original", "extracted"):
        if marker in parts:
            index = len(parts) - 1 - parts[::-1].index(marker)
            return parts[index - 1] if index else root.name
    return root.name


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("|", "/")).strip()


def _row_text(row: dict[str, str]) -> str:
    return _clean_text(row.get("text1", ""))


class _Copy(NamedTuple):
    text: str  # the first text on one line, for the sheet; `descriptions apply` takes the whole row from `file`
    owner: str
    file: Path


def _from_roots(cid: str, kind: str, roots: list[Path]) -> _Copy | str | None:
    """The copy to take when every root that has this id/type agrees on its texts; None when none has it or the first texts differ;
    or why the copies there are cannot be used, which is for a person: a crafted text would stand in for the author's."""
    from .sibling_assets import DESCRIPTIONS_RELATIVE, _read_rows, lost_character

    found: dict[tuple[str, ...], _Copy] = {}
    damaged = None
    for root in roots:
        file = root / DESCRIPTIONS_RELATIVE
        for row in _read_rows(file):
            if row.get("id") != cid or row.get("type", "").upper() != kind or not _row_text(row):
                continue
            if lost_character(row):
                damaged = file
                continue
            texts = tuple(f"{column} {_clean_text(value)}" for column, value in sorted(row.items()) if column.startswith("text") and value)
            found.setdefault(texts, _Copy(_row_text(row), _owner(root), file))
    if len(found) == 1:
        return next(iter(found.values()))
    if len({copy.text for copy in found.values()}) == 1:
        return "copies agree on the first text and differ in the others: " + ", ".join(sorted(str(copy.file) for copy in found.values()))
    return f"the row in {damaged} holds a lost character (U+FFFD); convert that file first" if damaged is not None and not found else None


def _facts(working: Path, mod_info: dict) -> Callable[[str, str], dict]:
    from .descriptions import _index

    sources = {"hull": _index(working / "data" / "hulls" / "ship_data.csv"), "weapon": _index(working / "data" / "weapons" / "weapon_data.csv"),
               "ship-system": _index(working / "data" / "shipsystems" / "ship_systems.csv")}

    def spec(cid: str, kind: str) -> dict:
        from bridgeforge.scan.scanner import _load_lenient_json_file

        folder, suffix = {"hull": ("hulls", ".ship"), "weapon": ("weapons", ".wpn"), "ship-system": ("shipsystems", ".system")}[kind]
        path = next(iter(sorted((working / "data" / folder).rglob(f"{cid}{suffix}"))), None) if (working / "data" / folder).is_dir() else None
        data = _load_lenient_json_file(path) if path is not None else None
        if not isinstance(data, dict):
            return {}
        names = {"hullSize": "hull_size", "type": "spec_type", "size": "mount_size", "specClass": "spec_class", "aiType": "ai_type"}
        return {names[field]: str(data[field]) for field in _SPEC_FIELDS[kind] if isinstance(data.get(field), (str, int, float))}

    def facts(cid: str, kind: str) -> dict:
        row = sources.get(kind, {}).get(cid) or {}
        found = {column: row[column].strip() for column in _FACT_COLUMNS if row.get(column, "").strip()}
        if kind in _SPEC_FIELDS:
            found.update(spec(cid, kind))
        if kind == "weapon" and "type" in found:
            found["damage_type"] = found.pop("type")  # weapon_data's `type` is the damage type, the .wpn's is the mount
        return {"kind": kind, "mod": mod_info.get("name") or "", **found}
    return facts


_CLASS_WORDS = {"FRIGATE": "frigate", "DESTROYER": "destroyer", "CRUISER": "cruiser", "CAPITAL_SHIP": "capital"}
_SYSTEM_WORDS = {"TELEPORTER": ("teleport", "jump", "displac", "blink", "instant", "new position", "out of normal space"),
                 "PHASE_CLOAK": ("phase", "p-space", "normal space"), "BURN_DRIVE": ("speed", "forward", "burn", "dash", "surge", "hurl"),
                 "ENGINE_MOD": ("engine", "speed", "drive", "thrust", "surge")}


def check_against_facts(text: str, facts: dict) -> str | None:
    """Why a crafted text contradicts its facts (None when it does not). The checks are the contradictions found by hand in the
    2026-11-16 batch (ROADMAP-3 item 92.30); a draft rejected here is listed as unresolved, never applied."""
    lowered = text.lower()
    hints = str(facts.get("hints") or "").upper()
    if "STRIKE" in hints and re.search(r"\b(general[- ]purpose|general combat|all-purpose|versatile|any role)\b", lowered):
        return "hints STRIKE, but the text calls it a general-purpose weapon"
    if re.search(r"\bPD\b", hints) and "defen" not in lowered and "missile" not in lowered and "fighter" not in lowered:
        return "hints PD, but the text does not describe point defense"
    size = str(facts.get("hull_size") or "").upper()
    if size in _CLASS_WORDS:
        wrong = [word for key, word in _CLASS_WORDS.items() if key != size and re.search(rf"\b{word}\b", lowered)]
        if wrong:
            return f"hull_size {size}, but the text calls it a {wrong[0]}"
    words = _SYSTEM_WORDS.get(str(facts.get("spec_type") or "").upper())
    if facts.get("kind") == "ship-system" and words and not any(word in lowered for word in words):
        return f"system type {facts['spec_type']}, but the text does not describe that effect"
    return None


def check_crafted(text: str) -> str | None:
    """Why a crafted text cannot go in the draft (None when it can)."""
    if not text or not text.strip():
        return "blank"
    if "\n" in text or "|" in text:
        return "not a single line without vertical bars"
    if _CJK.search(text):
        return "CJK left"
    sentences = len(_SENTENCE_END.findall(text.strip() + " "))
    if not MIN_SENTENCES <= sentences <= MAX_SENTENCES:
        return f"{sentences} sentence(s), want {MIN_SENTENCES} to {MAX_SENTENCES}"
    return None


def craft(entries: list[dict], crafter: Crafter, work_dir: Path, *, chunk: int = DEFAULT_CHUNK) -> tuple[dict[str, str], dict[str, str]]:
    """Run `crafter` over `entries` ({"id", "type", "facts"}); returns (texts by "id|TYPE", rejected reason by "id|TYPE")."""
    work_dir.mkdir(parents=True, exist_ok=True)
    texts: dict[str, str] = {}
    rejected: dict[str, str] = {}
    for number, start in enumerate(range(0, len(entries), chunk), 1):
        part = entries[start:start + chunk]
        chunk_file = work_dir / f"craft{number:03d}.json"
        payload = {"instructions": PROMPT.format(file=chunk_file.name),
                   "entries": [{"id": e["id"], "type": e["type"], "facts": e["facts"], "text": ""} for e in part]}
        atomic_write_text(chunk_file, json.dumps(payload, ensure_ascii=False, indent=2))
        try:
            output = crafter(chunk_file)
        except AgentTimeout as exc:
            atomic_write_text(work_dir / f"craft{number:03d}.agent.txt", exc.output)
            rejected.update({f"{e['id']}|{e['type']}": str(exc) for e in part})
            continue
        atomic_write_text(work_dir / f"craft{number:03d}.agent.txt", output or "")
        try:
            returned = json.loads(chunk_file.read_text(encoding="utf-8")).get("entries") or []
        except (OSError, ValueError) as exc:
            rejected.update({f"{e['id']}|{e['type']}": f"unreadable chunk file: {exc}" for e in part})
            continue
        by_key = {f"{r.get('id')}|{r.get('type')}": r for r in returned if isinstance(r, dict)}
        for entry in part:
            key = f"{entry['id']}|{entry['type']}"
            text = _clean_text(str((by_key.get(key) or {}).get("text") or ""))
            problem = (check_crafted(text) or check_against_facts(text, entry["facts"])) if key in by_key else "entry missing from the returned chunk"
            if problem:
                rejected[key] = problem
            else:
                texts[key] = text
    return texts, rejected


def _render(workspace: Path, rows: list[dict], unresolved: list[dict]) -> str:
    lines = [f"# Description drafts: {workspace.name}", "",
             "Review each row, edit the text, delete rows you do not want, then run `bridgeforge descriptions apply`.",
             "A `version` or `sibling` row is copied whole, all texts and paragraphs, from the file it names; the text here only shows",
             "how it starts. To use your own wording instead, change its source to `crafted`; the file name may stay.",
             "Source: `version` = copied from another version of this mod, `sibling` = copied from a sibling mod,",
             "`crafted` = written by an agent from this mod's data (credited as crafted, never the author's text).", "",
             "| ID | Type | Text | Source |", "| --- | --- | --- | --- |"]
    lines += [f"| `{r['id']}` | {r['type']} | {r['text']} | {r['source']}{' `' + str(r['file']) + '`' if 'file' in r else ''} |" for r in rows]
    if unresolved:
        lines += ["", "## Unresolved", ""] + [f"- `{u['id']}` {u['type']}: {u['reason']}" for u in unresolved]
    return "\n".join(lines) + "\n"


def draft_workspace(workspace: Path, *, vanilla_core: Path | None = None, crafter: Crafter | None = None,
                    version_sources: list[Path] | None = None, work_dir: Path | None = None, chunk: int = DEFAULT_CHUNK) -> dict:
    """Write the workspace's draft sheet; `crafter=None` is `--no-crafted`. Returns counts per source and the unresolved list."""
    from bridgeforge.scan.scanner import _load_lenient_json_file
    from .sibling_assets import _plan_findings, sibling_roots

    workspace = Path(workspace).expanduser().resolve()
    working = workspace / "working"
    mod_info = _load_lenient_json_file(working / "mod_info.json") if (working / "mod_info.json").is_file() else None
    if not isinstance(mod_info, dict):
        raise ValueError(f"{workspace} has no readable working/mod_info.json.")
    _, missing = _plan_findings(working, vanilla_core)
    same_mod = version_roots(workspace, version_sources)
    same_mod_set = set(same_mod)
    siblings = [r for r in sibling_roots(workspace) if r not in same_mod_set]
    kinds = {v: k for k, v in TYPE_FOR_KIND.items()}
    rows: list[dict] = []
    todo: list[dict] = []
    unusable: list[dict] = []
    facts = _facts(working, mod_info)
    for cid, kind in missing:
        label = kinds.get(kind, kind.lower())
        source, hit = "version", _from_roots(cid, kind, same_mod)
        if hit is None:
            source, hit = "sibling", _from_roots(cid, kind, siblings)
        if isinstance(hit, str):
            unusable.append({"id": cid, "type": kind, "reason": f"{source}: {hit}"})
            continue
        if hit is not None:
            rows.append({"id": cid, "type": kind, "text": hit.text, "source": f"{source}: {hit.owner}", "file": hit.file})
            continue
        todo.append({"id": cid, "type": kind, "facts": facts(cid, label)})
    unresolved: list[dict] = []
    if todo and crafter is not None:
        texts, rejected = craft(todo, crafter, work_dir or workspace / "scratch" / "description-craft", chunk=chunk)
        for entry in todo:
            key = f"{entry['id']}|{entry['type']}"
            if key in texts:
                rows.append({"id": entry["id"], "type": entry["type"], "text": texts[key], "source": "crafted"})
            else:
                unresolved.append({"id": entry["id"], "type": entry["type"], "reason": f"crafted text rejected: {rejected.get(key, 'none returned')}"})
    else:
        unresolved = [{"id": e["id"], "type": e["type"], "reason": "no other version or sibling has it; crafting skipped" if crafter is None
                       else "no source"} for e in todo]
    unresolved = [*unusable, *unresolved]
    path = workspace / DRAFT_RELATIVE
    if rows or unresolved:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, _render(workspace, rows, unresolved))
    counts = {"version": 0, "sibling": 0, "crafted": 0}
    for row in rows:
        counts[row["source"].split(":")[0]] += 1
    return {"workspace": workspace.name, "missing": len(missing), "rows": len(rows), "by_source": counts, "unresolved": unresolved,
            "path": str(path) if rows or unresolved else None}


def _workspaces(target: Path) -> list[Path]:
    target = Path(target).expanduser().resolve()
    if (target / "working" / "mod_info.json").is_file():
        return [target]
    return sorted(p for p in target.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "working" / "mod_info.json").is_file())


def draft_descriptions(target: Path, *, vanilla_core: Path | None = None, crafter: Crafter | None = None,
                       version_sources: list[Path] | None = None, checkpoint_path: Path | None = None, quiet: bool = False) -> dict:
    """`descriptions draft` over one workspace or a whole queue; a queue run resumes from `checkpoint_path`."""
    from .report_status import report_status

    workspaces = _workspaces(target)
    header = {"target": str(Path(target).expanduser().resolve()), "crafted": crafter is not None, "workspaces": [w.name for w in workspaces],
              "sources": hashlib.sha256(json.dumps([str(p) for p in version_sources or []]).encode("utf-8")).hexdigest()}
    results = []
    with Checkpoint(checkpoint_path, header) as checkpoint:
        for number, workspace in enumerate(workspaces, 1):
            cached = checkpoint.get(workspace.name)
            started = time.perf_counter()
            if cached is not None:
                results.append(cached)
                if not quiet:
                    report(number, len(workspaces), workspace.name, f"{cached['rows']} row(s)", None)
                continue
            if report_status(workspace / "working" / "reports" / "REVIVAL_REPORT.md") == "SUPERSEDED":
                continue
            result = draft_workspace(workspace, vanilla_core=vanilla_core, crafter=crafter, version_sources=version_sources)
            checkpoint.add(workspace.name, result)
            results.append(result)
            if not quiet:
                report(number, len(workspaces), workspace.name,
                       f"{result['rows']} row(s) of {result['missing']} ({result['by_source']}), {len(result['unresolved'])} unresolved",
                       time.perf_counter() - started)
        checkpoint.finish()
    totals = {k: sum(r["by_source"][k] for r in results) for k in ("version", "sibling", "crafted")}
    return {"mods": len(results), "missing": sum(r["missing"] for r in results), "rows": sum(r["rows"] for r in results),
            "by_source": totals, "unresolved": sum(len(r["unresolved"]) for r in results), "results": results}
