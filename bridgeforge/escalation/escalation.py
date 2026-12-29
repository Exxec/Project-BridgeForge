"""`bridgeforge escalation`: hand a packet to an AI agent in a throwaway copy, and trust only BridgeForge's verdict.

ROADMAP P15 item 3 (2026-09-26). `revive` writes the packets; this runs one:

1. Copy `<ws>/working` to `<ws>/scratch/escalations/<packet>/attempt-N/working` (the real copy is never
   touched while the agent works).
2. Run the agent command there with the packet as its prompt on stdin, and `BF_PACKET`, `BF_PROMPT`,
   `BF_NOTE` and `BF_WORKING` in its environment. Any agent works; the default is
   Claude Code held to file tools inside the copy, ignoring any settings the mod ships (`agent_command.py`, 105.3).
3. Judge the result without asking the agent:
   - every changed, added or deleted file must be in the packet's `allowed_files` (else REJECTED);
   - the agent must have written its note (what, why, evidence, behaviour change);
   - a fresh scan of the copy (with the compile check when the packet has a vanilla core) must show
     the packet's finding gone and no new finding of an actionable tier that wasn't there before.
4. Only a verified result is copied back, and only with `--apply` (backups kept as
   `.pre-bf-escalation-<packet>.bak`). A failure is retried with the failure text appended, up to
   `--retries` times. Every attempt goes into `reports/escalations/ledger.jsonl`, which
   `finding-stats` reads to find the fixes worth turning into deterministic fixers.

An agent-made change is REVIEW, never SAFE: it compiled and cleared the check, which is not proof of
behaviour. The live test stays the final gate.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bridgeforge.agent_command import agent_environment, find_program, kill_tree, starts
from bridgeforge.revive import _now, _scan, append_ledger, finding_key, packet_provider_roots, render_packet
from bridgeforge.standing_acceptance import blocks_when_new

SCHEMA_VERSION = 1


class EscalationError(ValueError):
    """Raised for a missing workspace or packet, or a packet that cannot be run by an agent."""


def packets_dir(workspace: Path) -> Path:
    return Path(workspace).expanduser().resolve() / "reports" / "escalations"


def list_packets(workspace: Path) -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(packets_dir(workspace).glob("*.json"))]


def jar_only(packet: dict) -> bool:
    """True when every file a packet may change is a jar entry ("x.jar!path/Cls.class"). An agent sandbox has no jar,
    javap or python, so such a packet cannot be fixed there (Fast Engine Rendering, Magellan Protectorate,
    2026-09-30); it is fixed in the main session by recompiling one class against RC8 and swapping it in."""
    files = packet.get("allowed_files") or []
    return bool(files) and all("!" in name for name in files)


def load_packet(workspace: Path, packet: str) -> dict:
    path = packets_dir(workspace) / f"{packet}.json"
    if not path.is_file():
        raise EscalationError(f"No packet {packet} under {packets_dir(workspace)} (run `bridgeforge revive` first).")
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and ".pre-bf-" not in p.name}


START_TREE_FILE = "START_TREE.json"


def changed_files(before: Path, after: Path) -> list[str]:
    old, new = _tree(before), _tree(after)
    return sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))


def verify(packet: dict, working: Path, scanned: list[dict] | None = None) -> dict:
    """Did the packet's finding go away, without new actionable findings? Scans `working` afresh, or uses `scanned`
    (a `revive._scan` result for the same tree, so a caller that needs the findings too scans once)."""
    vanilla = Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None
    from bridgeforge.revive import _informational

    # A SAFE finding no fixer handles is a note, not work: a correct fix (a null guard) turns a REVIEW finding
    # SAFE, and it must count as fixed (Vayra's Sector, 2026-09-30: guarded getEntityById lookups "remained").
    findings = [f for f in (scanned if scanned is not None else _scan(working, vanilla, provider_roots=packet_provider_roots(packet))) if not _informational(f)]
    target_file = packet.get("file") or ""
    targets = set(packet.get("merged") or [packet["finding"]])
    remaining = [f for f in findings if f["id"] in targets and (not target_file or (f.get("file") or "") == target_file)]
    baseline = set(packet.get("baseline_keys") or [])
    new = sorted({"|".join(finding_key(f)) for f in findings if blocks_when_new(f["id"])} - baseline)
    stale = sorted(name for name, digest in (packet.get("file_sha256") or {}).items()
                   if working.joinpath(name).is_file() and digest and hashlib.sha256(working.joinpath(name).read_bytes()).hexdigest() != digest)
    reasons = []
    if remaining:
        reasons.append(f"{len(remaining)} " + ", ".join(f"`{i}`" for i in sorted({f['id'] for f in remaining})) + " finding(s) remain: " + "; ".join((f.get("evidence") or [f["explanation"]])[0] for f in remaining[:3]))
    if new:
        reasons.append("new findings appeared: " + ", ".join(new[:10]))
    return {"status": "PASS" if not reasons else "FAIL", "reasons": reasons, "remaining": len(remaining), "new_findings": new,
            "compile_checked": vanilla is not None, "changed_since_packet": stale}


# Where an agent writes its note: inside the sandbox (an agent may be confined to it), moved out before the diff.
SANDBOX_NOTE = "BF_NOTE.md"
# The prompt, also written inside the sandbox for an agent that reads a file rather than stdin.
SANDBOX_PROMPT = "BF_PROMPT.md"


def resolve_agent_command(agent: str, home: Path | None = None) -> str:
    """`claude ...` with the program's full path: the one on PATH, else the VS Code extension's bundled binary (ROADMAP P15 item
    20.13). A full path, because a bare name is looked up in the agent's own folder first on Windows (105.3), and because
    a program started without a shell finds only `.exe` by name, not npm's `claude.cmd`.

    The first escalation run (2026-09-27) found `claude` missing from PATH on a machine where the extension
    ships `~/.vscode/extensions/anthropic.claude-code-<version>/resources/native-binary/claude(.exe)`. The newest
    extension folder wins. Any other command is returned unchanged.

    A `claude` on PATH that does not start is passed over for the extension's, with a note (105.6: Test1's PATH held an npm
    `claude.CMD` whose program was gone). With no extension binary it is still returned, so its own error is what shows.
    """
    parts = agent.strip().split(None, 1)
    if not parts or parts[0].lower() not in ("claude", "claude.exe"):
        return agent
    rest = f" {parts[1]}" if len(parts) > 1 else ""
    on_path = find_program(parts[0])
    on_path_command = f'"{Path(on_path).absolute()}"{rest}' if on_path else None
    if on_path and on_path_command and starts(str(Path(on_path).absolute())):
        return on_path_command
    extensions = (home or Path.home()) / ".vscode" / "extensions"
    binary = "claude.exe" if os.name == "nt" else "claude"
    def version(path: Path) -> tuple[int, ...]:
        match = re.match(r"anthropic\.claude-code-([\d.]+)", path.parents[2].name)
        return tuple(int(n) for n in match.group(1).split(".") if n) if match else ()

    found = sorted(extensions.glob(f"anthropic.claude-code-*/resources/native-binary/{binary}"), key=version) if extensions.is_dir() else []
    if not found:
        return on_path_command or agent
    if on_path:
        print(f"note: {on_path} does not start; trying {found[-1]}", file=sys.stderr)
    return f'"{found[-1]}"{rest}'


def _keep_line_endings(before: bytes, after: bytes) -> bytes:
    """The original's CRLF endings back on an agent's LF-only text edit (ROADMAP P15 item 20.14: the agent turned
    CRLF into LF, so every line showed as changed). Binary or undecodable content is returned unchanged."""
    if b"\r\n" not in before or b"\r\n" in after or b"\x00" in after[:8192]:
        return after
    try:
        text = after.decode("utf-8")
    except UnicodeDecodeError:
        return after
    return text.replace("\n", "\r\n").encode("utf-8")


def _copy_back(packet: dict, sandbox: Path, working: Path, changed: list[str]) -> list[dict]:
    written = []
    for name in changed:
        source, target = sandbox / name, working / name
        backup = None
        before = target.read_bytes() if target.is_file() else b""
        if target.is_file():
            backup = target.with_name(f"{target.name}.pre-bf-escalation-{packet['id']}.bak")
            shutil.copyfile(target, backup)
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_keep_line_endings(before, source.read_bytes()))
        elif target.is_file():
            target.unlink()
        written.append({"path": name, "backup": str(backup) if backup else None})
    return written


def _remove_tree(path: Path) -> None:
    """rmtree that clears the read-only flag first: a mod shipping its .git folder has read-only object files, and
    plain rmtree failed with WinError 5 on Hiigaran Descendants and The Nomads (2026-10-02)."""
    import stat

    def clear_and_retry(function, target, _info):
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=clear_and_retry)
    else:
        shutil.rmtree(path, onerror=clear_and_retry)


RUN_LOCK = "RUN.lock"


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        # Not os.kill(pid, 0): on Windows that calls TerminateProcess.
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class run_lock:
    """One escalation run per workspace. Pilots on 2026-09-29 collided: a stopped task left its agent children
    running, a second run started on the same workspace, and Git Bash could not see the Windows processes. A run
    records its PID in scratch/escalations/RUN.lock and a second run refuses while that process is alive."""

    def __init__(self, workspace: Path):
        self.path = Path(workspace).expanduser().resolve() / "scratch" / "escalations" / RUN_LOCK

    def __enter__(self):
        if self.path.is_file():
            try:
                pid = int(self.path.read_text(encoding="utf-8").split()[0])
            except (ValueError, IndexError, OSError):
                pid = 0
            if pid and pid != os.getpid() and _pid_alive(pid):
                raise EscalationError(f"another escalation run (PID {pid}) is using this workspace; wait for it or stop it "
                                      f"(PowerShell: Stop-Process -Id {pid}, and its agent children), then remove {self.path} if it stays.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(f"{os.getpid()}\n", encoding="utf-8")
        return self

    def __exit__(self, *exc):
        try:
            if self.path.read_text(encoding="utf-8").split()[0] == str(os.getpid()):
                self.path.unlink()
        except (OSError, IndexError):
            pass
        return False


def run_packet(workspace: Path, packet_name: str, agent: str | list[str], *, apply: bool = False, retries: int = 1,
               timeout: int = 1800, auto_accept: bool = False, now=None, reference_core: Path | None = None,
               libs: list[Path] | None = None, ledger: bool = True) -> dict:
    """Run the agent on one packet, up to 1 + `retries` times. `ledger=False` leaves reports/escalations/ledger.jsonl to the caller
    (`ledger_entries`): packets run side by side are other processes, and two of them appending to one file can lose a line."""
    workspace = Path(workspace).expanduser().resolve()
    if auto_accept:
        from bridgeforge.escalation.escalation_policy import AutoAcceptError, require_enabled

        try:
            require_enabled()
        except AutoAcceptError as exc:
            raise EscalationError(str(exc)) from exc
    packet = load_packet(workspace, packet_name)
    if packet["kind"] != "agent":
        raise EscalationError(f"{packet_name} is an owner packet ({packet['tier']}): it needs a decision, not an agent.")
    working = workspace / "working"
    if isinstance(agent, str):
        agent = resolve_agent_command(agent)
        # Windows parses its own command lines (backslashed paths); POSIX needs the split.
        command = [agent] if os.name == "nt" and agent.strip() else shlex.split(agent)
    else:
        command = list(agent)
    if not command:
        raise EscalationError("No agent command given.")
    attempts, feedback = [], ""
    # A new run starts clean: attempts left by an earlier run (a stopped batch's attempt-2 beside this run's attempt-1)
    # made the review sheet show the stale one, while apply took this run's (Hegemony Expeditionary, 2026-10-02).
    previous = workspace / "scratch" / "escalations" / packet["id"]
    if previous.is_dir():
        for stale in previous.glob("attempt-*"):
            _remove_tree(stale)
    for number in range(1, retries + 2):
        attempt_dir = workspace / "scratch" / "escalations" / packet["id"] / f"attempt-{number}"
        if attempt_dir.exists():
            _remove_tree(attempt_dir)
        sandbox = attempt_dir / "working"
        shutil.copytree(working, sandbox, ignore=shutil.ignore_patterns("*.pre-bf-*"))
        # The sandbox's starting state, so a later apply compares the attempt with its own start, not with a
        # working/ that other packets have changed since (ROADMAP P15 31.8, Angry Periphery 2026-09-28).
        (attempt_dir / START_TREE_FILE).write_text(json.dumps(_tree(sandbox)), encoding="utf-8")
        shown = {**packet, "verify": f'{packet["verify"]} --working "{sandbox}"'}
        note = attempt_dir / "NOTE.md"
        # The agent writes its note INSIDE the sandbox, under a reserved name that is moved out before the diff.
        # Pilot 2026-09-29: an agent is confined to its working directory, so a note path one level up was refused
        # and it wrote NOTE.md in the sandbox (Arthr's Faction Blender); and an agent using file tools never
        # expands "$BF_NOTE", so it created a file of that name (Fantastic Furniture, Vesperon Combine). Every such
        # attempt was REJECTED as a change outside the packet. So the prompt names the real in-sandbox path.
        sandbox_note = sandbox / SANDBOX_NOTE
        prompt = render_packet(shown).replace(str(workspace / "working"), str(sandbox)).replace("$BF_NOTE", str(sandbox_note)) + feedback
        (attempt_dir / "PROMPT.md").write_text(prompt, encoding="utf-8")
        # Also inside the sandbox, removed before the diff: stdin alone raced. Fast Engine Rendering's agents
        # (2026-09-29) got "no stdin data received in 3s" and exited, so a Claude CLI is also told to read this file.
        (sandbox / SANDBOX_PROMPT).write_text(prompt, encoding="utf-8")
        env = agent_environment({"BF_PACKET": str(packets_dir(workspace) / f"{packet['id']}.json"), "BF_PROMPT": str(sandbox / SANDBOX_PROMPT),
               "BF_NOTE": str(sandbox_note), "BF_WORKING": str(sandbox)})
        run_command = command[0] if os.name == "nt" and isinstance(agent, str) else command
        if isinstance(agent, str) and re.search(r"\bclaude(\.exe)?\b", agent, re.I) and re.search(r"(^|\s)(-p|--print)(\s|$)", agent):
            pointer = f"Your whole task is in {SANDBOX_PROMPT} in the current directory. Read it and follow it exactly."
            run_command = f'{run_command} "{pointer}"' if isinstance(run_command, str) else [*run_command, pointer]
        # Output goes to a file, not a pipe, and a timeout kills the whole process tree: with capture_output, a helper
        # process the agent started kept the pipe open after the agent was killed, and run() waited 13 hours on a
        # Hegemony Expeditionary packet (2026-10-02).
        output_path = attempt_dir / "AGENT_OUTPUT.full.txt"
        try:
            with output_path.open("w", encoding="utf-8", errors="replace") as output, tempfile.TemporaryFile("w+", encoding="utf-8") as stdin:
                stdin.write(prompt)
                stdin.seek(0)
                process = subprocess.Popen(run_command, cwd=sandbox, stdin=stdin, stdout=output, stderr=subprocess.STDOUT, env=env, text=True,
                                           start_new_session=os.name != "nt")
                try:
                    agent_rc = process.wait(timeout=timeout)
                    timed_out = False
                except subprocess.TimeoutExpired:
                    kill_tree(process)
                    agent_rc, timed_out = None, True
        except OSError as exc:
            raise EscalationError(f"Could not start the agent command {command[0]!r}: {exc}") from exc
        agent_tail = output_path.read_text(encoding="utf-8", errors="replace")[-4000:]
        if timed_out:
            agent_tail += f"\nagent timed out after {timeout}s (process tree killed)"
        (attempt_dir / "AGENT_OUTPUT.txt").write_text(agent_tail, encoding="utf-8")
        # The note, wherever the agent put it inside the sandbox: the reserved name, an unexpanded variable name,
        # or a NOTE.md the mod itself does not ship. The first found becomes the attempt's note; the rest go.
        for name in (SANDBOX_NOTE, "$BF_NOTE", "%BF_NOTE%", "NOTE.md"):
            stray = sandbox / name
            if not stray.is_file() or (name == "NOTE.md" and (working / name).exists()):
                continue
            if not note.is_file():
                shutil.move(str(stray), str(note))
            else:
                stray.unlink()
        (sandbox / SANDBOX_PROMPT).unlink(missing_ok=True)
        changed = changed_files(working, sandbox)
        outside = [name for name in changed if name not in packet["allowed_files"]]
        reasons: list[str] = []
        check: dict = {}
        if outside:
            outcome = "REJECTED"
            reasons.append("changed files outside the packet: " + ", ".join(outside))
        elif not changed:
            outcome = "FAILED"
            reasons.append("the agent changed nothing" + (f" (exit {agent_rc})" if agent_rc else ""))
        else:
            check = verify(packet, sandbox)
            reasons += check["reasons"]
            if not note.is_file() or not note.read_text(encoding="utf-8", errors="replace").strip():
                reasons.append("no note written to $BF_NOTE (what changed, why, evidence, behaviour change)")
            outcome = "VERIFIED" if not reasons else "FAILED"
        jar_rebuild = None
        written = _copy_back(packet, sandbox, working, changed) if outcome == "VERIFIED" and apply else []
        if written:
            outcome = "APPLIED"
            shutil.copyfile(note, packets_dir(workspace) / f"{packet['id']}.NOTE.txt")
            from bridgeforge.revive_jars import rebuild_after_fix

            jar_rebuild = rebuild_after_fix(workspace, packet, changed, reference_core=reference_core, libs=libs)
        entry = {"packet": packet["id"], "finding": packet["finding"], "file": packet.get("file"), "tier": packet["tier"], "runner": "agent",
                 "attempt": number, "outcome": outcome, "reasons": reasons, "changed": changed, "agent_exit": agent_rc,
                 "classification": "REVIEW" if outcome in ("VERIFIED", "APPLIED") else None,
                 **({"jar_rebuild": jar_rebuild} if jar_rebuild else {}), **({} if ledger else {"at": _now(now)})}
        if ledger:
            append_ledger(workspace, entry, now)
        if outcome == "VERIFIED" and auto_accept and not apply:
            # ROADMAP 73 E2 / item 75 R3: reachable only once escalation_policy.ENABLED is on (it is refused above until then).
            from bridgeforge.escalation.escalation_policy import apply_attempt
            from bridgeforge.escalation.escalation_review import review_attempt

            assessment = review_attempt(workspace, packet["id"], gate=True, packet=packet)["gate"]
            if assessment["eligible"]:
                apply_attempt(workspace, packet, number, assessment, now=now)
                entry = {**entry, "outcome": "APPLIED", "auto_accepted": True}
                shutil.copyfile(note, packets_dir(workspace) / f"{packet['id']}.NOTE.txt")
                outcome = "APPLIED"
            else:
                entry = {**entry, "auto_accept_blocked": assessment["failed"]}
        attempts.append({**entry, "attempt_dir": str(attempt_dir), "verify": check})
        if outcome in ("VERIFIED", "APPLIED", "REJECTED"):
            break
        feedback = "\n## Previous attempt failed\n\nBridgeForge rejected the last attempt:\n" + "".join(f"- {r}\n" for r in reasons) + "\nStart again from the unchanged files.\n"
    final = attempts[-1]
    return {"schema_version": SCHEMA_VERSION, "mode": "ESCALATION_RUN", "packet": packet["id"], "outcome": final["outcome"],
            "applied": final["outcome"] == "APPLIED", "auto_accepted": bool(final.get("auto_accepted")),
            "auto_accept_blocked": final.get("auto_accept_blocked"), "jar_rebuild": final.get("jar_rebuild"), "attempts": attempts,
            "note": "Verified agent changes are REVIEW: they cleared the finding and the scan (and compile check, if any), not a live test."}


def ledger_entries(result: dict) -> list[dict]:
    """The ledger lines of a `run_packet(..., ledger=False)` result, one per attempt, each with the time its attempt ended."""
    return [{key: value for key, value in attempt.items() if key not in ("attempt_dir", "verify")} for attempt in result["attempts"]]


JAR_SOURCE_ROOTS = ("jars/src/", "jar/src/", "src/")


def _lost_with_their_source(without_source: list[str], before: Path, after: Path) -> list[str]:
    """The classes without source that `before` (the mod's source tree) still declared in a file the attempt (`after`) changed or removed.
    The rebuilt jar keeps their old bytes, so nothing else shows that the attempt dropped them. An anonymous or local class (`A$1`) is not
    counted (its number is in no source): nothing outside its own file can name it, and an edit of that file may well end one."""
    from bridgeforge.bytecode.jar_patch import _package_path

    declared: set[tuple[str, str]] = set()
    for source in before.rglob("*.java"):
        now = after / source.relative_to(before)
        if now.is_file() and now.read_bytes() == source.read_bytes():
            continue
        names = re.findall(r"\b(?:class|interface|enum|record)\s+([\w$]+)", source.read_text(encoding="utf-8", errors="replace"))
        declared |= {(_package_path(source), name) for name in names}
    lost = []
    for entry in without_source:
        package, _, name = entry.removesuffix(".class").rpartition("/")
        parts = name.split("$")
        if (package, name) in declared or ((package, parts[0]) in declared and (package, parts[-1]) in declared):
            lost.append(entry)
    return lost


def _rebuild_attempt_jar(workspace: Path, packet: dict, attempt_dir: Path, source_root: str) -> dict:
    """Rebuild the mod's jar from the attempt's own sources, in the attempt folder (ROADMAP P15 31.7). A source edit in a
    compiled mod changes nothing until the jar is rebuilt; refuse unless the build passes and loses no class or member."""
    from bridgeforge.rebuild_jar import rebuild_jar
    from bridgeforge.scan.scanner import _load_lenient_json_file

    jars = (_load_lenient_json_file(workspace / "working" / "mod_info.json") or {}).get("jars") or []
    if len(jars) != 1:
        raise EscalationError(f"--rebuild-jar needs exactly one jar in mod_info.json (found {len(jars)}); rebuild by hand.")
    result = rebuild_jar(attempt_dir, sources=f"working/{source_root.rstrip('/')}", jar=f"working/{jars[0]}",
                         vanilla_core=Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None,
                         output=attempt_dir / "rebuild")
    comparison = result.get("comparison") or {}
    if result.get("status") not in ("PASS", "REVIEW") or comparison.get("unexpected_member_or_class_loss"):
        raise EscalationError(f"the attempt's jar rebuild is {result.get('status')}: " + str(result.get("reason") or comparison.get("removed_classes") or "a class or member was lost"))
    without_source = comparison.get("classes_without_source") or []
    lost = _lost_with_their_source(without_source, workspace / "working" / source_root, attempt_dir / "working" / source_root)
    if lost:
        raise EscalationError(f"the attempt removed the source of {len(lost)} class(es) the jar still holds: {', '.join(lost[:10])}. Other code may use them; "
                              "put the source back, or remove the class by hand.")
    return {"jar": jars[0], "new_jar": result["new_jar"], "status": result["status"],
            "changed_classes": [c["class"] for c in comparison.get("class_changes") or []], "added_classes": comparison.get("added_classes") or [],
            "classes_without_source": without_source}


def apply_verified(workspace: Path, packet_name: str, *, attempt: int | None = None, now=None, rebuild_jar: bool = False,
                   patch_classes: bool = False, allow_removed: list[str] | None = None) -> dict:
    """Copy an attempt already VERIFIED into `working/` without re-running the agent (P15 item 20.12).

    `run --apply` re-runs the agent and applies whatever the new attempt produces, which nobody has
    reviewed (item 21: Yunru's reviewed attempt had to be copied by hand). This takes the newest attempt the
    ledger records as VERIFIED (or `attempt`), refuses when the packet's files changed since the packet or
    the attempt touched files outside it, re-verifies the attempt's copy, and copies back with backups.
    """
    import json

    workspace = Path(workspace).expanduser().resolve()
    packet = load_packet(workspace, packet_name)
    ledger = workspace / "reports" / "escalations" / "ledger.jsonl"
    verified = []
    if ledger.is_file():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("packet") == packet["id"] and entry.get("outcome") == "VERIFIED":
                verified.append(int(entry.get("attempt") or 0))
    if attempt is None:
        if not verified:
            raise EscalationError(f"{packet['id']} has no VERIFIED attempt in the ledger; run it first.")
        attempt = max(verified)
    elif attempt not in verified:
        raise EscalationError(f"attempt {attempt} of {packet['id']} is not recorded as VERIFIED.")
    sandbox = workspace / "scratch" / "escalations" / packet["id"] / f"attempt-{attempt}" / "working"
    if not sandbox.is_dir():
        raise EscalationError(f"{sandbox} is gone; run the packet again.")
    working = workspace / "working"
    stale = sorted(name for name, digest in (packet.get("file_sha256") or {}).items()
                   if working.joinpath(name).is_file() and digest and hashlib.sha256(working.joinpath(name).read_bytes()).hexdigest() != digest)
    if stale:
        raise EscalationError("working/ changed since the packet was made (" + ", ".join(stale) + "); run the packet again.")
    start_file = sandbox.parent / START_TREE_FILE
    if start_file.is_file():
        start, now_tree, current = json.loads(start_file.read_text(encoding="utf-8")), _tree(sandbox), _tree(working)
        changed = sorted(name for name in set(start) | set(now_tree) if start.get(name) != now_tree.get(name))
        moved_on = [name for name in changed if current.get(name) != start.get(name)]
        if moved_on:
            raise EscalationError("working/ changed these files since the attempt started (" + ", ".join(moved_on) + "); run the packet again.")
    else:
        changed = changed_files(working, sandbox)  # attempts made before START_TREE.json existed
    outside = [name for name in changed if name not in packet["allowed_files"]]
    if outside:
        raise EscalationError("the attempt changed files outside the packet: " + ", ".join(outside))
    if not changed:
        raise EscalationError("the attempt matches working/ already; nothing to apply.")
    check = verify(packet, sandbox)
    if check["status"] != "PASS":
        raise EscalationError("the attempt no longer verifies: " + "; ".join(check["reasons"]))
    source_root = next((root for root in JAR_SOURCE_ROOTS if any(name.startswith(root) for name in changed)), None)
    rebuilt = None
    patched = []
    if source_root and patch_classes:
        # Patch only the edited classes into their jar (patch-jar-class: refuses a removed member unless named, a new
        # top-level class, or a sandbox-forbidden reference), instead of rebuilding the whole jar. Done by hand for
        # Neutrino (tomatopaste) and The Mayorate, 2026-10-02.
        import zipfile

        from bridgeforge.bytecode.jar_patch import patch_jar_classes
        from bridgeforge.scan.scanner import _load_lenient_json_file

        info = _load_lenient_json_file(working / "mod_info.json") or {}
        jars = [j for j in info.get("jars") or [] if isinstance(j, str) and (working / j).is_file()]
        by_jar: dict[str, list[Path]] = {}
        for name in changed:
            if not name.endswith(".java"):
                continue
            text = (sandbox / name).read_text(encoding="utf-8", errors="replace")
            package = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.M)
            entry = (package.group(1).replace(".", "/") + "/" if package else "") + Path(name).stem + ".class"
            jar = next((j for j in jars if entry in zipfile.ZipFile(working / j).namelist()), None)
            if jar is None:
                raise EscalationError(f"{name}: class {entry} is in no declared jar; nothing to patch.")
            by_jar.setdefault(jar, []).append(sandbox / name)
        vanilla = Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None
        for jar, sources in by_jar.items():
            check = patch_jar_classes(workspace, jar, sources, vanilla_core=vanilla, allow_removed=allow_removed)
            if check["status"] != "PASS":
                raise EscalationError(f"patching {jar} refused: {check.get('refusals') or check['compile']['errors'][:2]}")
            done = patch_jar_classes(workspace, jar, sources, vanilla_core=vanilla, allow_removed=allow_removed, install=True)
            patched.append({"jar": jar, "classes": [c["class"] for c in check["classes"]], "backup": done.get("backup_jar")})
        source_root = None  # the jar is patched; the sources are copied back below
    if source_root and not rebuild_jar:
        raise EscalationError(f"the attempt edits jar sources ({source_root}); the shipped jar keeps the old code until rebuilt. "
                              "Re-run with --rebuild-jar to rebuild it from the attempt and install it.")
    if source_root:
        rebuilt = _rebuild_attempt_jar(workspace, packet, sandbox.parent, source_root)
    written = _copy_back(packet, sandbox, working, changed)
    if rebuilt:
        from datetime import date

        target = working / rebuilt["jar"]
        moved = workspace / "scratch" / f"moved-{date.today().isoformat()}" / f"{packet['id']}-{target.name}"
        moved.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), str(moved))
        shutil.copy2(rebuilt["new_jar"], target)
        with (workspace / "scratch" / "MOVES.log").open("a", encoding="utf-8") as handle:
            handle.write(f"{date.today().isoformat()} moved working/{rebuilt['jar']} -> {moved.relative_to(workspace / 'scratch').as_posix()} "
                         f"(escalation {packet['id']}: jar rebuilt from the verified attempt, {rebuilt['status']})\n")
        rebuilt["previous_jar"] = str(moved)
    note = sandbox.parent / "NOTE.md"
    if note.is_file():
        shutil.copyfile(note, packets_dir(workspace) / f"{packet['id']}.NOTE.txt")
    append_ledger(workspace, {"packet": packet["id"], "finding": packet["finding"], "file": packet.get("file"), "tier": packet["tier"],
                              "runner": "agent", "attempt": attempt, "outcome": "APPLIED", "reasons": [], "changed": changed,
                              "classification": "REVIEW", "applied_without_rerun": True}, now)
    return {"schema_version": SCHEMA_VERSION, "mode": "ESCALATION_APPLY", "packet": packet["id"], "attempt": attempt,
            "written": written, "verify": check, "rebuilt_jar": rebuilt, "patched_classes": patched}
