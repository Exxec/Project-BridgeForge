"""What a gene's evidence was made against: the game core, the libraries and the checks (ROADMAP-3 106.3, review area 5).

The evidence header's `build.game_version` is the mod's own `gameVersion`, as in gene.json: a donor made for 0.95a and proved against
RC10 gave evidence naming only 0.95a. So nothing told, after a target change or a library update, that a proof was about another game.
Every proof and boot record now carries `made_against`, beside the header (a producer may add fields):

    {"core_build": "0.98.5a-RC10", "core_sha256": <the core's jars and data/>, "checks": <the code and rules that judged>,
     "core_parts": {"core", "api sources"},
     "providers": [{"id", "version", "sha256"}], "providers_not_given": [ids of needed mods no folder was given for]}

`gene evidence check` compares it when it is given a core (`--vanilla-core`) or the mods folders (`--provider-root`). Evidence made
before 106.3 has no such field; it reads "not recorded" and does not pass that comparison.
"""
from __future__ import annotations

from pathlib import Path

FIELD = "made_against"
ONLY_SOURCES = "only the API source zip beside it differs"


def _providers(folders: list[Path], wanted: list[str]) -> list[dict]:
    from bridgeforge.genome.carrier_load import dependency_folders
    from bridgeforge.genome.gene import _version_text
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.run_manifest import ManifestError, _tree_hash

    rows = []
    for folder in dependency_folders(folders, wanted):
        info = read_mod_info(folder) or {}
        try:
            digest = _tree_hash(folder)  # the hash a run manifest gives a staged mod, so the two can be compared
        except ManifestError as exc:
            raise OSError(str(exc)) from exc
        rows.append({"id": info.get("id"), "version": _version_text(info.get("version")), "sha256": digest})
    return sorted(rows, key=lambda row: (row["id"], row["sha256"]))


def core_record(core: Path) -> dict:
    """{"core_build", "core_sha256", "core_parts"} of a starsector-core. An unreadable core file raises OSError."""
    from bridgeforge.game_version import core_game_version
    from bridgeforge.scan.scan_registry import _tree_digest
    from bridgeforge.target_impact_inputs import core_input_parts

    parts = core_input_parts(core)  # one walk; `core_sha256` is `target_impact_inputs.core_inputs`
    return {"core_build": core_game_version(core), "core_sha256": _tree_digest(list(parts.items())), "core_parts": parts}


def core_difference(one: dict, two: dict) -> str | None:
    """In words, how two cores of one build differ; None when they do not. The hash covers the API source zip beside the core too, which
    is no part of the game: two machines with the same game may differ in it."""
    if one.get("core_sha256") == two.get("core_sha256"):
        return None
    ours, theirs = one.get("core_parts"), two.get("core_parts")
    if not isinstance(ours, dict) or not isinstance(theirs, dict):
        return "its jars, its data or the API source zip beside it differ"
    return "its jars or data differ" if ours.get("core") != theirs.get("core") else ONLY_SOURCES


def record(core: Path, provider_roots: list[Path], mods: list[str]) -> dict:
    """What a proof is made against: `mods` are the ids the carrier declares, looked for in `provider_roots`."""
    from bridgeforge.scan.scan_registry import scanner_identity

    providers = _providers(provider_roots, mods)
    held = {row["id"] for row in providers}
    return {**core_record(core), "checks": scanner_identity(), "providers": providers,
            "providers_not_given": sorted(set(mods) - held)}


def problems(made: object, core: Path | None, provider_roots: list[Path] | None) -> list[str]:
    """What differs between a `made_against` field and the core and mods folders given; nothing when neither is given."""
    if core is None and not provider_roots:
        return []
    if not isinstance(made, dict):
        return ["the evidence does not record which game core or libraries it was made against (made before 106.3): prove it again"]
    found = []
    if core is not None:
        now = core_record(Path(core))
        if made.get("core_build") != now["core_build"]:
            found.append(f"made against core {made.get('core_build')}; the core given is {now['core_build']}")
        elif (differs := core_difference(made, now)) not in (None, ONLY_SOURCES):  # the source zip beside a core is no part of the game
            found.append(f"made against another {made.get('core_build')} core than the one given: {differs}")
    if provider_roots:
        rows = [row for row in made.get("providers") or [] if isinstance(row, dict)]
        ids = [str(row.get("id")) for row in rows]
        today = _providers([Path(p) for p in provider_roots], [*ids, *(made.get("providers_not_given") or [])])
        for row in rows:
            same = [other for other in today if other["id"] == row.get("id")]
            if not same:
                found.append(f"library {row.get('id')} {row.get('version')} is not in the mods folders given")
            elif all(other["sha256"] != row.get("sha256") for other in same):
                found.append(f"library {row.get('id')} changed: made against {row.get('version')}, now {same[0]['version']}")
        found += [f"library {row['id']} was not given when the evidence was made" for row in today if row["id"] not in ids]
    return found


def checks_words(made: object) -> str:
    """Said beside the verdict, not a problem: most changes to the checks leave a proof as it was, and only proving again tells."""
    from bridgeforge.scan.scan_registry import scanner_identity

    return "; BridgeForge's checks changed since" if isinstance(made, dict) and made.get("checks") != scanner_identity() else ""


def in_words(made: object) -> str:
    """One line for a person: which core the evidence names."""
    if not isinstance(made, dict):
        return "core not recorded (made before 106.3)"
    missing = made.get("providers_not_given") or []
    return f"made against core {made.get('core_build') or 'of unknown build'}" + (f"; libraries not given: {', '.join(missing)}" if missing else "")


__all__ = ["FIELD", "ONLY_SOURCES", "checks_words", "core_difference", "core_record", "in_words", "problems", "record"]
