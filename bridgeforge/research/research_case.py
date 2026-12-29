"""Case workspace inputs of `research report` (82.1): trees, REMOVALS.json, dropped features and content parity. Reads only.
Live records and gates are `research_runs`'s."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..dropped_sweep import check_workspace, mod_id, mod_roots, select_old_tree
from ..content_parity import RESULT_JSON, pick_zip
from bridgeforge.live.live_trust import comparison_root
from ..removals import REMOVALS_FILE, RemovalsError, load_removals
from .research_terms import STATIC, Matcher

_ARTIFACT = re.compile(r"[\w./-]+\.(?:jar|csv|json|java|ini)\b")


def _baseline(workspace: Path) -> tuple[Path | None, str, str]:
    """(old version of this mod, its label, why there is none). In a pack that is the folder with the working copy's id, never the first one
    (106.3 B3): `dropped-features` picks it, and `comparison_root` finds one it does not look for (deeper, or extracted to scratch/)."""
    choice = select_old_tree(workspace)
    if choice["tree"] is not None:
        return choice["tree"], "old-tree" if choice["origin"] == "PORT_SOURCE.json" else "original", ""
    root = comparison_root(workspace)
    return root, "original", "" if root is not None else choice["reason"]


def locate_trees(workspace: Path) -> tuple[list[dict], dict | None]:
    """(`[{"label", "path", "rel"}]`, an input record when original/ holds mods that are left out): the working copy, the old version its changes
    are judged from, and every other original mod root with the same id. Another mod of the pack is not this mod's past."""
    working, original = workspace / "working", workspace / "original"
    roots = mod_roots(original) if original.is_dir() else []
    left_out: list[Path] = []
    found: list[tuple[str, Path]] = []
    why = ""
    if working.is_dir():
        found.append(("working", working))
        base, label, why = _baseline(workspace)
        if base is not None:
            found.append((label, base))
        wanted = mod_id(working / "mod_info.json")
        same = [root for root in roots if wanted and mod_id(root / "mod_info.json") == wanted]
        left_out = [root for root in roots if root not in same and (base is None or root.resolve() != base.resolve())]
        roots = same
    found += [("original", root) for root in roots]
    out: dict[Path, dict] = {}
    for label, path in found:
        resolved = path.resolve()
        inside = workspace.resolve() in resolved.parents
        out.setdefault(resolved, {"label": label, "path": path, "rel": resolved.relative_to(workspace.resolve()).as_posix() if inside else str(resolved)})
    return list(out.values()), _left_out_input(original, left_out, why)


def _content_folders(root: Path) -> set[str]:
    """The folders of a mod that hold files, two deep below `data/`: `jars`, `data/hulls`. Lower case."""
    tops = [p for p in sorted(root.iterdir()) if p.is_dir() and p.name.lower() not in ("data", "reports", ".git")]
    data = root / "data"
    folders = tops + ([p for p in sorted(data.iterdir()) if p.is_dir()] if data.is_dir() else [])
    return {p.relative_to(root).as_posix().lower() for p in folders if any(f.is_file() for f in p.rglob("*"))}


def baseline_gaps(trees: dict[str, dict], base_id: str | None) -> dict[str, frozenset[str]]:
    """{another original of this mod: the content folders it has and the baseline lacks}. A port's old tree may hold its code only: a ship is not "added"
    because that tree has no `data/hulls` (106.3)."""
    if base_id is None:
        return {}
    lacking = {tree_id: _content_folders(tree["path"]) for tree_id, tree in trees.items() if tree["label"] == "original" and tree_id != base_id}
    if not lacking:
        return {}
    held = _content_folders(trees[base_id]["path"])
    return {tree_id: frozenset(folders - held) for tree_id, folders in lacking.items() if folders - held}


def _left_out_input(original: Path, left_out: list[Path], why: str) -> dict | None:
    if not left_out:
        return None
    names = ", ".join(root.relative_to(original).as_posix() for root in left_out[:8]) + (" ..." if len(left_out) > 8 else "")
    return {"name": "original-mods", "path": str(original), "command": "python -m bridgeforge research report <feature> --case <workspace> --question <text> --peer <mod folder>",
            "status": "MISSING" if why else "SKIPPED", "note": f"original/ holds {len(left_out)} other mod(s) that were not searched: {names}" + (f"; no baseline: {why}" if why else "")}


def locate_peer(peer: Path) -> dict | None:
    """One sibling case workspace (its working copy, else its one original mod) or a bare mod folder, as a `peer` tree; None when it holds none,
    or several mods and nothing that tells which."""
    peer = Path(peer).expanduser().resolve()
    path = None
    if (peer / "working").is_dir():
        path = peer / "working"
    elif (peer / "original").is_dir():
        roots = mod_roots(peer / "original")
        path = roots[0] if len(roots) == 1 else None
    elif (peer / "mod_info.json").is_file():
        path = peer
    if path is None:
        return None
    return {"label": "peer", "id": f"peer:{peer.name}", "path": path, "rel": peer.name}


def removals(workspace: Path, matcher: Matcher) -> dict:
    """REMOVALS.json entries mentioning a term, each with the artifacts its reason names checked for existence in working/."""
    path = workspace / "working" / REMOVALS_FILE
    record = {"name": "removals", "path": str(path), "command": "python -m bridgeforge remove --help   (REMOVALS.json is written by `remove` and by hand)"}
    if not path.is_file():
        return {"input": {**record, "status": "MISSING", "note": "no REMOVALS.json: no removal is recorded as decided"}, "entries": [], "all": [], "total": 0}
    try:
        entries = load_removals(workspace / "working")
    except RemovalsError as exc:
        return {"input": {**record, "status": "MISSING", "note": f"unreadable: {exc}"}, "entries": [], "all": [], "total": 0}
    picked = []
    for entry in entries:
        target = entry.get("item") or entry.get("pattern", "")
        terms = matcher.any_name(target, entry["reason"])
        if not terms:
            continue
        named = sorted({m for m in _ARTIFACT.findall(entry["reason"])})
        checks = [{"artifact": a, "exists_in_working": (workspace / "working" / a).exists()} for a in named if "/" in a or a.endswith(".jar")]
        picked.append({**entry, "terms": terms, "target": target, "artifact_checks": checks, "label": STATIC,
                       "evidence": f"{REMOVALS_FILE} ({entry['category']} {target})"})
    return {"input": {**record, "status": "PRESENT", "note": f"{len(entries)} entries, {len(picked)} mention the feature"}, "entries": picked,
            "all": [{**entry, "target": entry.get("item") or entry.get("pattern", "")} for entry in entries], "total": len(entries)}


def dropped(workspace: Path, matcher: Matcher) -> dict:
    """dropped-features (`dropped_sweep.check_workspace`) restricted to items that mention a term."""
    record = {"name": "dropped-features", "command": f'python -m bridgeforge dropped-features "{workspace}"', "path": ""}
    try:
        row = check_workspace(workspace)
    except (OSError, ValueError) as exc:
        return {"input": {**record, "status": "MISSING", "note": f"failed: {exc}"}, "verdict": "UNDETERMINED", "items": []}
    if row["old_tree"] is None:
        return {"input": {**record, "status": "MISSING", "note": row["reason"]}, "verdict": row["verdict"], "items": []}
    items = [{"category": cat, "item": item, "explained": state == "explained", "label": STATIC}
             for cat, split in sorted(row["dropped"].items()) for state in ("unexplained", "explained") for item in split[state] if matcher.any_name(item)]
    note = f"old tree {row['old_tree']} ({row['origin']}); {row['total']} dropped item(s), {row['unexplained']} unexplained; {len(items)} mention the feature"
    return {"input": {**record, "status": "PRESENT", "note": note}, "verdict": row["verdict"], "items": items,
            "old_tree": row["old_tree"], "totals": {"total": row["total"], "explained": row["explained"], "unexplained": row["unexplained"]}}


def content_parity_for(workspace: Path, matcher: Matcher) -> dict:
    """The shipped-vs-original verdict of `Done/CONTENT_PARITY.json` (done-audit --content-parity) for this workspace, items kept to the feature."""
    path = workspace.parent.parent / "Done" / RESULT_JSON
    record = {"name": "content-parity", "path": str(path), "command": "python -m bridgeforge done-audit --content-parity --write <DIR>"}
    if not path.is_file():
        return {"input": {**record, "status": "MISSING", "note": "no CONTENT_PARITY.json: shipped zips were not compared with their originals"}, "row": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"input": {**record, "status": "MISSING", "note": f"unreadable: {exc}"}, "row": None}
    row = next((m for m in data.get("mods", []) if str(m.get("mod", "")).lower() == workspace.name.lower()), None)
    if row is None:
        return {"input": {**record, "status": "MISSING", "note": f"no row for {workspace.name} (not archived to Done/, or the audit predates it)"}, "row": None}
    items = [{"class": key, "item": item} for key in ("missing", "shadow", "renamed", "junk", "src") for item in row.get(key, []) if matcher.any_name(str(item))]
    items += [{"class": f"unexplained {cat}", "item": item} for cat, values in sorted((row.get("unexplained") or {}).items()) for item in values if matcher.any_name(str(item))]
    stale = _parity_stale(path, workspace.name, str(row.get("shipped") or ""))
    return {"input": {**record, "status": "PRESENT", "note": f"verdict {row.get('verdict')}; {len(items)} item(s) mention the feature" + (f"; {stale}" if stale else "")},
            "row": {"stale": stale, "verdict": row.get("verdict"), "shipped": row.get("shipped"), "items": items, "label": STATIC}}


def _parity_stale(audit: Path, name: str, shipped: str) -> str:
    """Why the verdict is not about the archive that lies in Done/ now; "" when it is."""
    now = pick_zip(audit.parent / name)[0]
    if now is None:
        return "Done/ holds no zip of this mod now, so the verdict is about an earlier archive"
    if now.name != shipped:
        return f"the archive is {now.name} now, so the verdict is about an earlier one"
    return "the archive was written after this audit, so the verdict is about an earlier one" if now.stat().st_mtime > audit.stat().st_mtime else ""
