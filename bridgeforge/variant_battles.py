"""`battle-scenario from-variants`: generated ship variants as a battle scenario against a fixed benchmark (ROADMAP-3 110.1).

VoidSmith's `gene-variants` writes legal fits with a predicted score. Whether a better score wins more is for battles to say. This turns
its `legal-variants.json`, or several of them (say the fits before and after refining), into one scenario: the fleets of a versioned
benchmark (`probe-mod/battle-mod/benchmarks/`), whose first ship the fit replaces on one side while the other side stays as it is. The
first setting is the benchmark's own ship, so every fit is measured against the same thing. The game's AI has no seed: what is matched is
the round, which decides the side and the order.
A variant is taken only when its file is the one the report names, by hash, the report calls it LEGAL, and the rig's mod is the one it was
made for, also by hash. The predicted score goes along as the setting's note. Nothing is played here.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .battle_variants import Hulls, shape_problems
from .battle_scenario import MAX_BATTLES, SCHEMA_VERSION, SOURCE, ScenarioError, mod_folders
from .safeio import atomic_write_json

BENCHMARKS = SOURCE.parent / "benchmarks"
DEFAULT_BENCHMARK = "vanilla-1"
MINUTES_PER_BATTLE = 2.5  # 128.2's fleets took about one and a half at double speed; small fleets end sooner
MOST_MINUTES = 600


def read_benchmark(name: str) -> dict:
    path = BENCHMARKS / f"{name}.json"
    if not re.fullmatch(r"[\w-]+", name) or not path.is_file():
        raise ScenarioError(f"no benchmark {name}; there are: {', '.join(sorted(file.stem for file in BENCHMARKS.glob('*.json')))}")
    benchmark: dict = json.loads(path.read_text(encoding="utf-8"))
    return benchmark


def _read_fit(report: Path, row: dict) -> dict:
    path = (report.parent / row["file"]).resolve()
    if not path.is_relative_to(report.parent.resolve()):
        raise ScenarioError(f"{report}: {row['file']} leads out of its folder")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ScenarioError(f"{path} is not the file the report names: it was changed since")
    variant = json.loads(raw.decode("utf-8"))
    problems = shape_problems([variant])
    if problems:
        raise ScenarioError(f"{path}: the game could not read it: " + "; ".join(problems))
    if (variant["variantId"], variant["hullId"]) != (row["variant"], row["hull"]):
        raise ScenarioError(f"{path} is variant {variant['variantId']} of {variant['hullId']}, the report says {row['variant']} of {row['hull']}")
    before = (row.get("refined") or {}).get("score_before")
    note = f"predicted {row['predicted_score']}" + (f" (before refining {before})" if before is not None else "") + f", {row.get('profile', 'no profile')}"
    return {"score": float(row["predicted_score"] or 0.0), "variant": variant, "note": note}


def read_fits(report: Path, hull: str | None) -> tuple[dict, list[dict]]:
    """The host mod with the files the fits were made from, and the report's legal variants, best predicted score first."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
        host = {"mod_id": str(data["host"]["mod_id"]), "files": {str(row["path"]): str(row["sha256"]) for row in data["inputs"] if row["role"] == "host"}}
        fits = [{**_read_fit(report, row), "faction": part.get("faction", "")} for part in data["rows"] for row in part["variants"]
                if row["legality"] == "LEGAL" and hull in (None, row["hull"])]
    except ScenarioError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ScenarioError(f"{report} is not a readable legal-variants.json: {error!r}") from error
    return host, sorted(fits, key=lambda fit: (-fit["score"], fit["variant"]["variantId"]))


def _same_host(host: dict, folder: Path) -> None:
    """The fits are legal, and their scores worth something, only for the hulls and weapons they were made from."""
    if not host["files"]:
        raise ScenarioError(f"the report names no file of {host['mod_id']}, so whether the rig holds the mod the fits were made for cannot be told")
    other = sorted(path for path, digest in host["files"].items() if not (folder / path).is_file() or hashlib.sha256((folder / path).read_bytes()).hexdigest() != digest)
    if other:
        raise ScenarioError(f"the rig's {host['mod_id']} is not the one the fits were made for: {', '.join(other[:5])}{' ...' if len(other) > 5 else ''} differ; make them again from {folder}")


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


def _sizes(names: set[str], roots: list[Path]) -> dict[str, str]:
    hulls = Hulls(roots)
    found = {name: hulls.of(name) for name in sorted(names)}
    unknown = [name for name, hull in found.items() if hull is None]
    if unknown:
        raise ScenarioError(f"no file describes hull {', '.join(unknown)} in the mod or what it needs")
    return {name: hull[0] for name, hull in found.items() if hull}


def _chosen(found: list[list[dict]], top: int) -> list[dict]:
    """The best `top` of each report. The same fit made for two factions, or in two reports, is played once and says where it is from."""
    chosen: dict[str, dict] = {}
    for number, fits in enumerate(found, 1):
        own: set[str] = set()
        for fit in fits:
            same = json.dumps({key: value for key, value in fit["variant"].items() if key not in ("variantId", "displayName")}, sort_keys=True)
            if same not in own and len(own) == top:
                break
            if same not in own:
                note = f"report {number}, place {len(own) + 1}: {fit['note']}" + (f", for {fit['faction']}" if fit["faction"] else "")
                if same in chosen:
                    chosen[same] = {**chosen[same], "note": f"{chosen[same]['note']}; also {note}"}
                else:
                    chosen[same] = {**fit, "note": note}
            own.add(same)
    return list(chosen.values())


def _named_apart(fits: list[dict]) -> list[dict]:
    """Two different fits under one variantId, as before and after refining: the later one is played as <id>_2."""
    taken: set[str] = set()
    named = []
    for fit in fits:
        name = own = fit["variant"]["variantId"]
        number = 1
        while name.casefold() in taken or (number > 1 and any(name.casefold() == other["variant"]["variantId"].casefold() for other in fits)):
            number += 1
            name = f"{own}_{number}"
        taken.add(name.casefold())
        named.append(fit if name == own else {**fit, "variant": {**fit["variant"], "variantId": name}, "note": f"{fit['note']} (its own id is {own})"})
    return named


def build(reports: list[Path], rig: Path, *, benchmark: str = DEFAULT_BENCHMARK, top: int = 3, rounds: int = 6, hull: str | None = None) -> dict:
    if top < 1 or rounds < 1:
        raise ScenarioError("--top and --rounds must be at least 1")
    fleets = read_benchmark(benchmark)["sizes"]
    found = [read_fits(report, hull) for report in reports]
    hosts = {host["mod_id"] for host, _fits in found}
    if len(hosts) != 1:
        raise ScenarioError(f"these reports are about different mods: {', '.join(sorted(hosts))}")
    fits = _chosen([one for _host, one in found], top)
    fits = _named_apart(fits)
    variants = [fit["variant"] for fit in fits]
    if not variants:
        raise ScenarioError("the reports hold no legal variant" + (f" of {hull}" if hull else ""))
    folders = mod_folders(rig / "mods")
    mods = with_dependencies(hosts.pop(), folders)
    for host, _fits in found:
        _same_host(host, folders[host["mod_id"]][0])
    sizes = _sizes({variant["hullId"] for variant in variants}, [rig / "starsector-core", *(folders[mod][0] for mod in mods)])
    if len(set(sizes.values())) != 1:
        raise ScenarioError("one scenario is for ships of one size; name one with --hull: " + ", ".join(f"{name} {size}" for name, size in sizes.items()))
    size = next(iter(sizes.values()))
    if size not in fleets:
        raise ScenarioError(f"benchmark {benchmark} has no fleets for a {size}")
    battles = len(fleets[size]) * (len(variants) + 1) * rounds
    if battles > MAX_BATTLES:
        raise ScenarioError(f"{battles} battles; at most {MAX_BATTLES} in one run: lower --top or --rounds")
    if battles * MINUTES_PER_BATTLE > MOST_MINUTES:
        raise ScenarioError(f"{battles} battles need about {battles * MINUTES_PER_BATTLE / 60:.0f} hours, more than one run may take: lower --top or --rounds")
    return {"schema_version": SCHEMA_VERSION, "kind": "battle-scenario", "subject": f"Fits of {', '.join(sizes)}",
            "why": f"does a fit with a better predicted score win more? A {size.lower()} against benchmark {benchmark}", "benchmark": benchmark,
            "mods": mods, "fleets": fleets[size],
            "settings": [{"values": {"fit": "BENCHMARK"}}, *({"values": {"fit": fit["variant"]["variantId"]}, "ship": fit["variant"]["variantId"], "note": fit["note"]} for fit in fits)],
            "variants": variants, "rounds": rounds, "real_minutes": max(10, round(battles * MINUTES_PER_BATTLE))}


def write(scenario: dict, path: Path) -> Path:
    if path.exists():
        raise ScenarioError(f"{path} is there already; it is not replaced")
    return atomic_write_json(path, scenario, indent=1)
