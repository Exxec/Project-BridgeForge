"""`battle-scenario from-variants`: generated ship variants as a battle scenario against a fixed benchmark (ROADMAP-3 110.1).

VoidSmith's `gene-variants` writes legal fits with a predicted score. Whether a better score wins more is for battles to say. This turns
its `legal-variants.json`, or several of them (say the fits before and after refining), into one scenario: the fleets of a versioned
benchmark (`probe-mod/battle-mod/benchmarks/`), whose first ship the fit replaces on one side while the other side stays as it is. The
first setting is the benchmark's own ship, so every fit is measured against the same thing. The game's AI has no seed: what is matched is
the round, which decides the side and the order.
A variant is taken only when its file is the one the report names, by hash, and the report calls it LEGAL. Nothing is played here.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .battle_scenario import MAX_BATTLES, SCHEMA_VERSION, SOURCE, ScenarioError, mod_folders
from .safeio import atomic_write_json

BENCHMARKS = SOURCE.parent / "benchmarks"
DEFAULT_BENCHMARK = "vanilla-1"
MINUTES_PER_BATTLE = 2.5  # 128.2's fleets took about one and a half at double speed; small fleets end sooner
_TEXT = {key: re.compile(rf'"{key}"\s*:\s*"([^"]+)"') for key in ("hullId", "skinHullId", "baseHullId", "hullSize")}


def read_benchmark(name: str) -> dict:
    path = BENCHMARKS / f"{name}.json"
    if not re.fullmatch(r"[\w-]+", name) or not path.is_file():
        raise ScenarioError(f"no benchmark {name}; there are: {', '.join(sorted(file.stem for file in BENCHMARKS.glob('*.json')))}")
    benchmark: dict = json.loads(path.read_text(encoding="utf-8"))
    return benchmark


def read_fits(report: Path, hull: str | None) -> tuple[str, list[dict]]:
    """The host mod's id and the report's legal variants, best predicted score first, each with its file's content."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
        host, rows = str(data["host"]["mod_id"]), [row for part in data["rows"] for row in part["variants"]]
        fits = []
        for row in rows:
            if row["legality"] != "LEGAL" or hull not in (None, row["hull"]):
                continue
            path = (report.parent / row["file"]).resolve()
            if not path.is_relative_to(report.parent.resolve()):
                raise ScenarioError(f"{report}: {row['file']} leads out of its folder")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                raise ScenarioError(f"{path} is not the file the report names: it was changed since")
            fits.append({"score": float(row["predicted_score"] or 0.0), "variant": json.loads(raw.decode("utf-8"))})
    except (OSError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, ScenarioError):
            raise
        raise ScenarioError(f"{report} is not a readable legal-variants.json: {error!r}") from error
    return host, sorted(fits, key=lambda fit: (-fit["score"], fit["variant"]["variantId"]))


def hull_size(hull: str, roots: list[Path]) -> str:
    """The size a .ship file states; a skin has its base hull's."""
    def find(suffix: str, key: str, wanted: str) -> str:
        for root in roots:
            for path in sorted((root / "data" / "hulls").rglob(f"*{suffix}")):
                text = path.read_text(encoding="utf-8", errors="replace")
                found = _TEXT[key].search(text)
                if found and found[1] == wanted:
                    return text
        return ""

    text = find(".ship", "hullId", hull)
    if not text:
        base = _TEXT["baseHullId"].search(find(".skin", "skinHullId", hull))
        text = find(".ship", "hullId", base[1]) if base else ""
    size = _TEXT["hullSize"].search(text)
    if not size:
        raise ScenarioError(f"hull {hull}: no size found in the listed mods")
    return size[1]


def with_dependencies(mod: str, folders: dict[str, tuple[Path, dict]]) -> list[str]:
    """The mod after everything it needs, and what those need."""
    order: list[str] = []

    def visit(name: str, asked: tuple[str, ...]) -> None:
        if name in order or name in asked:
            return
        if name not in folders:
            raise ScenarioError(f"mod {name} is not in the rig" + (f"; {asked[-1]} needs it" if asked else ""))
        for needed in folders[name][1].get("dependencies") or []:
            if isinstance(needed, dict) and needed.get("id"):
                visit(str(needed["id"]), (*asked, name))
        order.append(name)

    visit(mod, ())
    return order


def _chosen(found: list[tuple[str, list[dict]]], top: int) -> list[dict]:
    """The best `top` of each report. The same fit made for two factions, or in two reports, is played once."""
    chosen: dict[str, dict] = {}
    for _host, fits in found:
        own: set[str] = set()
        for fit in fits:
            same = json.dumps({key: value for key, value in fit["variant"].items() if key not in ("variantId", "displayName")}, sort_keys=True)
            if same not in own and len(own) == top:
                break
            own.add(same)
            chosen.setdefault(same, fit)
    return list(chosen.values())


def build(reports: list[Path], rig: Path, *, benchmark: str = DEFAULT_BENCHMARK, top: int = 3, rounds: int = 6, hull: str | None = None) -> dict:
    if top < 1:
        raise ScenarioError("--top must be at least 1")
    fleets = read_benchmark(benchmark)["sizes"]
    found = [read_fits(report, hull) for report in reports]
    hosts = {host for host, _fits in found}
    if len(hosts) != 1:
        raise ScenarioError(f"these reports are about different mods: {', '.join(sorted(hosts))}")
    variants = [fit["variant"] for fit in _chosen(found, top)]
    if not variants:
        raise ScenarioError("the reports hold no legal variant" + (f" of {hull}" if hull else ""))
    folders = mod_folders(rig / "mods")
    mods = with_dependencies(hosts.pop(), folders)
    roots = [*(folders[mod][0] for mod in mods), rig / "starsector-core"]
    sizes = {name: hull_size(name, roots) for name in sorted({variant["hullId"] for variant in variants})}
    if len(set(sizes.values())) != 1:
        raise ScenarioError("one scenario is for ships of one size; name one with --hull: " + ", ".join(f"{name} {size}" for name, size in sizes.items()))
    size = next(iter(sizes.values()))
    if size not in fleets:
        raise ScenarioError(f"benchmark {benchmark} has no fleets for a {size}")
    battles = len(fleets[size]) * (len(variants) + 1) * rounds
    if battles > MAX_BATTLES:
        raise ScenarioError(f"{battles} battles; at most {MAX_BATTLES} in one run: lower --top or --rounds")
    return {"schema_version": SCHEMA_VERSION, "kind": "battle-scenario", "subject": f"Fits of {', '.join(sizes)}",
            "why": f"does a fit with a better predicted score win more? A {size.lower()} against benchmark {benchmark}", "benchmark": benchmark,
            "mods": mods, "fleets": fleets[size],
            "settings": [{"values": {"fit": "BENCHMARK"}}, *({"values": {"fit": variant["variantId"]}, "ship": variant["variantId"]} for variant in variants)],
            "variants": variants, "rounds": rounds, "real_minutes": min(600, max(10, round(battles * MINUTES_PER_BATTLE)))}


def write(scenario: dict, path: Path) -> Path:
    if path.exists():
        raise ScenarioError(f"{path} is there already; it is not replaced")
    return atomic_write_json(path, scenario, indent=1)
