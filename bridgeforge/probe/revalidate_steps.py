"""The steps `revalidate-plan` puts before a group's smoke run (ROADMAP-3 item 95.11 follow-ups, owner 2026-12-19: "Yes").

- **The queue's copy against its archive.** A member is restored with `restore-from-done --for-retarget` only when its queue
  copy differs from the archive by evidence, so a run tests the archived version:
  - no queue copy: restore;
  - another `mod_info` version than the archive: `retargeted` when the copy's revival report records `retarget --apply` from
    exactly this archive's version to the copy's (`Retargeted to Starsector <B>` and `Version <archive> -> <copy>.`, with the
    copy's gameVersion `<B>`), so a plan made again after a retarget restores nothing. Otherwise, owner 2026-12-19 ("Yes"): a
    later version (a later base, or the same base with a higher `+bf.N`) is `newer`, an unarchived candidate smoked as it is
    and archived after it passes, never restored over (restore-from-done would move it to `_stale-`); an earlier one is
    behind and differs; one that cannot be ordered is a `check`. Each copy of these is the one the run tests;
  - the same version: `done-audit`'s record for that archive decides (STALE differs, otherwise the same), from an audit of this
    Done/ and this queue;
  - anything else is listed as `check`, never guessed. Hashing the shipped files here instead would cost minutes (one
    archive took 11.8 s on 2026-12-19); done-audit already does it, with progress and a checkpoint.
- **Exempt groups:** the build the core of an archive's last recorded live run reported (`rig_label`'s "<build> rig" in the
  revival report's heading). A run named only by the archive note records no build and exempts nothing.
- **Providers:** `probe-group plan`'s own `dependency_closure` and `_providers_for`, not a copy of them. Done/'s archives are a
  source after the queue and before the outside sources (owner 2026-12-19, "Yes"): only nested archives (`archive`'s layout)
  whose revival report ends LIVE_VALIDATED, never a flat folder (parked, 100.20) or a closed archive, and only one built for
  0.98, as for the other sources. Each staged provider says where it came from (`provided_by`: queue, Done, provider source).
  One the rig already holds is listed, never staged (`rig_providers`: folder and version from the rig's own mod_info.json).
- **Retarget:** `target-impact` over the CLEAN members' queue copies, then `retarget --build <the plan's target build> --apply`
  on that report, before the smoke. With no target build read from the new core there is no retarget step: target.json may
  name another build.
"""
from __future__ import annotations

import re
from pathlib import Path

RESTORE = "bridgeforge restore-from-done"
CHECK = "check:"
NEWER = "newer than archive: archive after it passes"
_BF_BUILD = re.compile(r"^(.*?)\+bf\.(\d+)$")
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
    if audit is None or not _audit_matches(audit, done, queue):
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
    """The build a recorded `retarget --apply` moved this archive's version to, when the copy is that retarget's result. The
    record may sit in a kept report (`REVIVAL_REPORT.<version>.md`): a later `revive --draft-report` keeps the report it
    replaces under that name (43 queue copies on 2026-12-19, 16:18)."""
    reports = working / "reports"
    try:
        kept = sorted(reports.glob("REVIVAL_REPORT.*.md")) if reports.is_dir() else []
        text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in [reports / "REVIVAL_REPORT.md", *kept]
                         if path.is_file())
    except OSError:
        return None
    for build, old, new in _RETARGETED.findall(text):
        if (old, new) == (archive_version, copy_version) and build == game_version:
            return build
    return None


def later_version(copy: str, archive: str) -> bool | None:
    """True when `copy` is a later version than `archive`, False when it is earlier, None when they cannot be ordered (the same
    numbers in other text: "1.0a" and "1.0"; or one's numbers a prefix of the other's: "1.4.11-rc2" is a pre-release of
    "1.4.11", "1.2.0" the same as "1.2"; review 2026-12-19). `+bf.N` orders copies of one base; `supersession.version_key`
    the bases."""
    from bridgeforge.supersession import version_key

    def split(version: str) -> tuple[str, int]:
        found = _BF_BUILD.match(version.strip())
        return (found.group(1), int(found.group(2))) if found else (version.strip(), 0)

    (copy_base, copy_bf), (archive_base, archive_bf) = split(copy), split(archive)
    if copy_base == archive_base:
        return None if copy_bf == archive_bf else copy_bf > archive_bf
    copy_key, archive_key = version_key(copy_base), version_key(archive_base)
    shared = min(len(copy_key), len(archive_key))
    return None if copy_key[:shared] == archive_key[:shared] else copy_key > archive_key


def queue_copy(archive: dict, queue: Path, audit: dict[str, dict] | None) -> dict:
    """`{"state": absent|differs|retargeted|newer|same|check, "evidence": ...}` for the queue's copy of one archive."""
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
        versions = f"version {version} in the queue, {archive['version']} in the archive"
        later = later_version(version, archive["version"])
        if later is None:
            return {"state": "check", "evidence": f"{versions}: which is later cannot be read from the versions", "versions": True}
        return {"state": "newer", "evidence": versions} if later else {"state": "differs", "evidence": f"{versions} (behind)"}
    record = (audit or {}).get(name)
    stale = record.get("stale") if record else None
    if stale is True:
        return {"state": "differs", "evidence": "done-audit: STALE (shipped files differ from the archive)"}
    if record and stale is False:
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
    if state["state"] == "newer":
        return [f"{NEWER} ({state['evidence']}); the smoke tests this queue copy, which is never restored over"]
    if state["state"] == "check":
        restore = f"`{RESTORE} \"{folder}\" --queue \"{queue}\" --for-retarget`"
        if state.get("versions"):  # two versions that cannot be ordered: done-audit does not decide that
            return [f"{CHECK} which of {queue / folder.name} and the archive is later is not established ({state['evidence']}): "
                    f"decide by hand; a copy behind the archive is restored with {restore}"]
        return [f"{CHECK} whether {queue / folder.name} differs from the archive is not established ({state['evidence']}): run the "
                f"plan's done-audit step, then plan again; a STALE copy is restored with {restore}"]
    return []


def archive_providers(archives: list[dict]) -> dict[str, list[Path]]:
    """{mod id: shipped folders} of the live-validated archives among `revalidate_plan._discover`'s (nested, not closed)."""
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.report_status import archive_report, report_status

    found: dict[str, list[Path]] = {}
    for archive in archives:
        if report_status(archive_report(archive["folder"])) != "LIVE_VALIDATED":
            continue
        if str((read_mod_info(archive["shipped"]) or {}).get("gameVersion") or "").startswith("0.98"):  # as for the other sources
            found.setdefault(archive["id"], []).append(archive["shipped"])
    return found


def provider_label(provider: dict) -> str:
    where = {"Done": f"Done ({provider.get('source')})", "queue": f"the queue ({provider['workspace']})"}.get(provider["provided_by"])
    return f"{provider['mod_id']} {provider['version']} from {where or provider.get('source')}"


class ProviderResolver:
    """`probe-group plan`'s resolver over one rig, queue and set of sources, each read once for the whole plan."""

    def __init__(self, rig: Path | None, queue: Path, sources: list[Path], archives: dict[str, list[Path]] | None = None) -> None:
        from bridgeforge.probe.probe_group import rig_mod_ids

        self.rig, self.queue, self.sources, self.archives = rig, queue, list(sources), archives or {}
        self.mods = Path(rig) / "mods" if rig else None
        if self.mods is not None and not self.mods.is_dir():
            self.mods = None
        self.installed = rig_mod_ids(self.mods) if self.mods is not None else {}
        self._index_cache: tuple[dict[str, list[Path]], list[dict[str, list[Path]]]] | None = None

    @property
    def _index(self):
        """The queue and sources, read once and only when a lookup needs them. A queue not made yet holds nothing: the planner
        restores every member into it (review 2026-12-20: reading it unconditionally crashed a plan without --rig)."""
        from bridgeforge.probe.probe_group import _source_index, provider_index

        if self._index_cache is None:
            self._index_cache = provider_index(self.queue, self.sources) if Path(self.queue).is_dir() else ({}, _source_index(self.sources))
        return self._index_cache

    def _held(self, mod_id: str) -> dict:
        """A provider the rig's mods/ already holds, as the plan lists it: read from the rig's copy, never staged."""
        from bridgeforge.archive import _version_text
        from bridgeforge.probe.probe_group import _mod_info

        folder = self.installed[mod_id]
        # Text, as Done/ and the queue write it: MagicLib and LazyLib give {"major", "minor", "patch"} (RC10 rig, 2026-12-20).
        return {"mod_id": mod_id, "folder": folder, "version": _version_text(_mod_info(self.mods / folder).get("version")) if self.mods else ""}

    def resolve(self, members: list[dict]) -> None:
        """Stage what `probe-group plan` would (member["stage_providers"]); a dependency no provider covers is a blocking step.
        A provider the rig already holds is not staged again: the resolver follows a provider's own dependencies without
        looking in the rig, and `stage_providers` refuses a rig copy that differs (LazyLib from the real install, 2026-12-19).
        Those are listed in member["rig_providers"] instead (95.11 follow-up, 2026-12-20: the G30 rerun plan did not name the
        rig's RetroLib its group ran against). Without a rig (or a rig with no mods/) the sources' providers go in member["providers_no_rig"]:
        nothing is staged and nothing blocks, because what the rig holds is not known."""
        from bridgeforge.probe.probe_group import dependency_closure

        in_group = {m["mod_id"] for m in members}
        for member in members:
            wanted = [d for d in member["dependencies"] if d not in in_group]
            if self.mods is None:
                found, _ = self._lookup(wanted)
                member["providers_no_rig"] = [self._labelled(p) for p in found if p["mod_id"] not in in_group]
                continue
            held, missing = dependency_closure(self.mods, wanted, self.installed)
            missing = [d for d in missing if d not in in_group]
            found, problems = self._lookup(missing)
            # A staged provider's dependency the rig holds is found, or reported as a problem when no source has it. The
            # resolver does not follow the rig's copy, so its own dependencies the rig lacks are looked up too (review 2026-12-20).
            via_providers = [p["mod_id"] for p in found if p["mod_id"] in self.installed] + \
                [p.split(":", 1)[0] for p in problems if p.split(":", 1)[0] in self.installed]
            more, more_missing = dependency_closure(self.mods, via_providers, self.installed)
            extra_found, extra_problems = self._lookup([d for d in more_missing if d not in in_group and d not in {p["mod_id"] for p in found}])
            found, problems = found + extra_found, problems + extra_problems
            # Each entry as the resolver gives it: `stage_providers` checks the staged copy's version against it as written.
            member["stage_providers"] = [self._labelled(p) for p in found if p["mod_id"] not in self.installed]
            member["rig_providers"] = [self._held(d) for d in dict.fromkeys(held + more) if d not in in_group]
            # The resolver reports a provider's own dependency it cannot find, even one the rig or the group already has
            # (review 2026-12-19): only a dependency neither covers blocks. Each problem starts "<mod id>: ".
            uncovered = [p for p in problems if p.split(":", 1)[0] not in self.installed and p.split(":", 1)[0] not in in_group]
            member["steps"] += [f"dependency {problem}: neither the rig ({self.rig}) nor a provider source has it; install it there first"
                                for problem in uncovered]

    def _lookup(self, ids: list[str]) -> tuple[list[dict], list[str]]:
        from bridgeforge.probe.probe_group import _providers_for

        return _providers_for(self.queue, ids, self.sources, index=self._index, archives=self.archives) if ids else ([], [])

    @staticmethod
    def _labelled(provider: dict) -> dict:
        return {**provider, "provided_by": provider.get("provided_by") or ("provider source" if provider.get("source") else "queue")}


def held_label(provider: dict) -> str:
    return f"{provider['mod_id']} {provider['version']} (the rig's mods/{provider['folder']})"


def retarget_commands(members: list[dict], impact: dict, queue: Path, out_dir: str, build: str | None) -> list[str]:
    """`target-impact` over the CLEAN members' queue copies, then `retarget --build <build> --apply` on that report; nothing
    without a build (the caller notes why)."""
    clean = [m for m in members if m["verdict"] == "CLEAN"]
    if not clean or not build:
        return []
    copies = " ".join(f'"{queue / m["workspace"] / "working"}"' for m in clean)
    impact_dir = Path(out_dir)
    return [f'bridgeforge target-impact "{impact.get("old_core")}" "{impact.get("new_core")}" {copies} --write "{impact_dir}"',
            f'bridgeforge retarget --impact "{impact_dir / "TARGET_IMPACT.json"}" --build "{build}" --apply']
