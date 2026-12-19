"""The steps `revalidate-plan` puts before a group's smoke run (ROADMAP-3 item 95.11 follow-ups, owner 2026-12-19: "Yes").

- **The queue's copy against its archive.** A member is restored with `restore-from-done --for-retarget` only when its queue
  copy differs from the archive by evidence, so a run tests the archived version:
  - no queue copy: restore;
  - another `mod_info` version than the archive: differs, unless the copy's revival report records `retarget --apply` from
    exactly this archive's version to the copy's (`Retargeted to Starsector <B>` and `Version <archive> -> <copy>.`, with the
    copy's gameVersion `<B>`). That copy is the candidate to archive and is tested as it is, so a plan made again after a
    retarget restores nothing;
  - the same version: `done-audit`'s record for that archive decides (STALE differs, otherwise the same), from an audit of this
    Done/ and this queue;
  - anything else is listed as `check`, never guessed. Hashing the shipped files here instead would cost minutes (one
    archive took 11.8 s on 2026-12-19); done-audit already does it, with progress and a checkpoint.
- **Exempt groups:** the build the core of an archive's last recorded live run reported (`rig_label`'s "<build> rig" in the
  revival report's heading). A run named only by the archive note records no build and exempts nothing.
- **Providers:** `probe-group plan`'s own `dependency_closure` and `_providers_for`, not a copy of them.
- **Retarget:** `target-impact` over the CLEAN members' queue copies, then `retarget --apply` on that report, before the smoke.
"""
from __future__ import annotations

import re
from pathlib import Path

RESTORE = "bridgeforge restore-from-done"
CHECK = "check:"
# A version may hold spaces ("0.4.5 Alpha"); the last " -> " on the line splits old from new (bump_version's own line).
_RETARGETED = re.compile(r"^Retargeted to Starsector (\S+) \(gameVersion [^\n]*\n\nVersion ([^\n]+) -> ([^\n]+?)\.$", re.M)
AUDIT_TIME = "file_mtime"  # set by the caller from the DONE_AUDIT.json it read: what the audit saw is no newer than this
_RIG_BUILD = re.compile(r"(?:^|,\s*)(\S+) rig$")


def run_build(heading_detail: str) -> str | None:
    """The build in a live-run heading's parenthesis (`2026-12-18, 0.98.5a-RC10 rig`), or None ("rig (build not read)")."""
    found = _RIG_BUILD.search(heading_detail.strip())
    return found.group(1) if found else None


def _audit_matches(audit: dict | None, done: Path, queue: Path) -> bool:
    def same(value: object, path: Path) -> bool:
        return isinstance(value, str) and Path(value).expanduser().resolve() == path

    return isinstance(audit, dict) and same(audit.get("done"), done) and same(audit.get("queue"), queue)


def audit_by_archive(audit: dict | None, done: Path, queue: Path) -> dict[str, dict] | None:
    """done-audit's records by archive name, each with the audit file's time, or None when the audit is of another Done/ or
    queue (or none was given)."""
    if not _audit_matches(audit, done, queue):
        return None
    when = audit.get(AUDIT_TIME)
    return {r["mod"]: {**r, AUDIT_TIME: when} for r in audit.get("mods") or [] if isinstance(r, dict) and isinstance(r.get("mod"), str)}


def _changed_since(working: Path, when: object) -> bool | None:
    """Whether a shipped file of the copy is newer than the audit (None when that cannot be read): a copy edited after a
    done-audit that found it equal is no longer known to be equal (review 2026-12-19)."""
    from bridgeforge.live.live_trust import shipped_files

    if not isinstance(when, (int, float)):
        return None
    try:
        return any(path.stat().st_mtime > when for path in shipped_files(working).values())
    except OSError:
        return None


def _retargeted_from(working: Path, archive_version: str, copy_version: str, game_version: object) -> str | None:
    """The build a recorded `retarget --apply` moved this archive's version to, when the copy is that retarget's result."""
    report = working / "reports" / "REVIVAL_REPORT.md"
    try:
        text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
    except OSError:
        return None
    for build, old, new in _RETARGETED.findall(text):
        if (old, new) == (archive_version, copy_version) and build == game_version:
            return build
    return None


def queue_copy(archive: dict, queue: Path, audit: dict[str, dict] | None) -> dict:
    """`{"state": absent|differs|retargeted|same|check, "evidence": ...}` for the queue's copy of one archive."""
    from bridgeforge.archive import _version_text
    from bridgeforge.mod_files import read_mod_info

    name = archive["folder"].name
    working = queue / name / "working"
    if not working.is_dir():
        return {"state": "absent", "evidence": f"the queue holds no {name}/working"}
    info = read_mod_info(working)
    if info is None:
        return {"state": "check", "evidence": f"{working / 'mod_info.json'} could not be read"}
    version = _version_text(info.get("version"))
    if version != archive["version"]:
        build = _retargeted_from(working, archive["version"], version, info.get("gameVersion"))
        if build:
            return {"state": "retargeted", "evidence": f"retargeted from {archive['version']} to {version} on {build} (its revival report)"}
        return {"state": "differs", "evidence": f"version {version} in the queue, {archive['version']} in the archive"}
    record = (audit or {}).get(name)
    stale = record.get("stale") if record else None
    if stale is True:
        return {"state": "differs", "evidence": "done-audit: STALE (shipped files differ from the archive)"}
    if stale is False:
        changed = _changed_since(working, record.get(AUDIT_TIME))
        if changed is False:
            return {"state": "same", "evidence": "done-audit: the shipped files equal the archive's"}
        return {"state": "check", "evidence": f"same version {version}; done-audit found it equal, but " + (
            "a shipped file changed after that audit" if changed else "the audit's time is not known")}
    why = "no done-audit of this Done/ and queue" if audit is None else (
        "done-audit has no record of it" if record is None else f"done-audit could not compare it ({record.get('status')})")
    return {"state": "check", "evidence": f"same version {version}; {why}"}


def queue_steps(archive: dict, state: dict, queue: Path, done: Path) -> list[str]:
    folder = archive["folder"]
    if state["state"] in ("absent", "differs"):
        return [f'{RESTORE} "{folder}" --queue "{queue}" --for-retarget']
    if state["state"] == "check":
        return [f"{CHECK} whether {queue / folder.name} differs from the archive is not established ({state['evidence']}): run the "
                f"plan's done-audit step, then plan again; a STALE copy is restored with `{RESTORE} \"{folder}\" --queue \"{queue}\" "
                "--for-retarget`"]
    return []


class ProviderResolver:
    """`probe-group plan`'s resolver over one rig, queue and set of sources, each read once for the whole plan."""

    def __init__(self, rig: Path | None, queue: Path, sources: list[Path]) -> None:
        from bridgeforge.probe.probe_group import provider_index, rig_mod_ids

        self.rig, self.queue, self.sources = rig, queue, list(sources)
        self.mods = Path(rig) / "mods" if rig else None
        if self.mods is not None and not self.mods.is_dir():
            self.mods = None
        self.installed = rig_mod_ids(self.mods) if self.mods is not None else {}
        self._index = provider_index(queue, self.sources) if self.mods is not None else None

    def resolve(self, members: list[dict]) -> None:
        """Stage what `probe-group plan` would (member["stage_providers"]); a dependency no provider covers is a blocking step.
        A provider the rig already holds is not staged again: the resolver follows a provider's own dependencies without
        looking in the rig, and `stage_providers` refuses a rig copy that differs (LazyLib from the real install, 2026-12-19)."""
        from bridgeforge.probe.probe_group import _providers_for, dependency_closure

        if self.mods is None:
            return
        in_group = {m["mod_id"] for m in members}
        for member in members:
            _, missing = dependency_closure(self.mods, [d for d in member["dependencies"] if d not in in_group], self.installed)
            missing = [d for d in missing if d not in in_group]
            if not missing:
                continue
            found, problems = _providers_for(self.queue, missing, self.sources, index=self._index)
            # Each entry as the resolver gives it: `stage_providers` checks the staged copy's version against it as written.
            member["stage_providers"] = [p for p in found if p["mod_id"] not in self.installed]
            # The resolver reports a provider's own dependency it cannot find, even one the rig or the group already has
            # (review 2026-12-19): only a dependency neither covers blocks. Each problem starts "<mod id>: ".
            uncovered = [p for p in problems if p.split(":", 1)[0] not in self.installed and p.split(":", 1)[0] not in in_group]
            member["steps"] += [f"dependency {problem}: neither the rig ({self.rig}) nor a provider source has it; install it there first"
                                for problem in uncovered]


def retarget_commands(members: list[dict], impact: dict, queue: Path, out_dir: str) -> list[str]:
    """`target-impact` over the CLEAN members' queue copies, then `retarget --apply` on that report."""
    clean = [m for m in members if m["verdict"] == "CLEAN"]
    if not clean:
        return []
    copies = " ".join(f'"{queue / m["workspace"] / "working"}"' for m in clean)
    impact_dir = Path(out_dir)
    return [f'bridgeforge target-impact "{impact.get("old_core")}" "{impact.get("new_core")}" {copies} --write "{impact_dir}"',
            f'bridgeforge retarget --impact "{impact_dir / "TARGET_IMPACT.json"}" --apply']
