"""`bridgeforge escalation`: hand a packet to an AI agent in a throwaway copy, and trust only BridgeForge's verdict.

ROADMAP P15 item 3 (2026-09-26). `revive` writes the packets; this runs one:

1. Copy `<ws>/working` to `<ws>/scratch/escalations/<packet>/attempt-N/working` (the real copy is never
   touched while the agent works).
2. Run the agent command there with the packet as its prompt on stdin, and `BF_PACKET`, `BF_PROMPT`,
   `BF_NOTE` and `BF_WORKING` in its environment. Any agent works; the default is
   Claude Code held to file tools inside the copy, ignoring any settings the mod ships (`agent_command.py`, 105.3).
3. Judge the result without asking the agent:
   - every changed, added or deleted file must be in the packet's `allowed_files` (else REJECTED);
   - the agent must have ended by itself with exit code 0, and have written its note (what, why, evidence, behaviour change);
   - a fresh scan of the copy (with the compile check when the packet has a vanilla core) must show
     the packet's finding gone and nothing of an actionable tier worse than in the scan taken before the agent
     started: no new finding, and nothing more inside one that was there (`new_damage.py`, 106.3 C3).
4. Only a verified result is copied back, and only with `--apply` (backups kept as
   `.pre-bf-escalation-<packet>.bak`), and never over a file somebody edited in `working/` meanwhile. A failure is retried with the failure text appended, up to
   `--retries` times. Every attempt goes into `reports/escalations/ledger.jsonl`, which
   `finding-stats` reads to find the fixes worth turning into deterministic fixers. An agent stopped by its usage limit
   ends the run and leaves no line: it says nothing about the packet.

An agent-made change is REVIEW, never SAFE: it compiled and cleared the check, which is not proof of
behaviour. The live test stays the final gate.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from bridgeforge.agent_command import agent_environment, find_program, kill_tree, starts
from bridgeforge.escalation import attempt_state
from bridgeforge.escalation.attempt_state import read_json
from bridgeforge.escalation.new_damage import added_damage, in_words
from bridgeforge.explain_proofs import record_install
from bridgeforge.file_hash import sha256_file_or_none
from bridgeforge.revive import _now, append_ledger, render_packet
from bridgeforge.safeio import atomic_write_text
from bridgeforge.standing_acceptance import blocks_when_new

SCHEMA_VERSION = 1


class EscalationError(ValueError):
    """Raised for a missing workspace or packet, or a packet that cannot be run by an agent."""


class UsageLimitReached(EscalationError):
    """The agent's own usage limit stopped it. Every further packet would end the same, so the run ends (106.3 C12)."""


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


def _stale_files(packet: dict, working: Path) -> list[str]:
    """The packet's files that `working` holds with other content than when the packet was made."""
    return sorted(name for name, digest in (packet.get("file_sha256") or {}).items()
                  if digest and (now := sha256_file_or_none(working / name)) is not None and now != digest)


ONLY_KEYS_NOTE = ("this packet was made before 2026-12-28 and does not say what each finding listed: something new inside a finding that was "
                  "there already (another missing id, say) cannot be seen. Run `bridgeforge revive` for a new packet to check that too")


def _damage(packet: dict, working: Path, findings: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """(`id|file` of each new finding, what is worse inside the others, notes on what could not be compared) in `findings`, the open ones of
    `working`, against the scan the attempt around `working` started from, else against what the packet recorded."""
    findings = [f for f in findings if blocks_when_new(f["id"])]  # accepted ones too: nobody accepted what the change adds to them
    before = attempt_state.start_findings(working)
    before = before if before is not None else packet.get("baseline_findings")
    if before is None:
        keys = {f"{f['id']}|{f.get('file') or ''}" for f in findings if not f.get("accepted")}
        return sorted(keys - set(packet.get("baseline_keys") or [])), [], [ONLY_KEYS_NOTE]
    damage = added_damage(before, findings)
    return [f"{d['id']}|{d['file']}" for d in damage if d["new"]], [in_words(d) for d in damage if not d["new"]], []


def verify(packet: dict, working: Path, scanned: list[dict] | None = None) -> dict:
    """Did the packet's finding go away, with nothing actionable worse than before? Scans `working` afresh, or uses `scanned`
    (a `revive._scan` result for the same tree, so a caller that needs the findings too scans once)."""
    from bridgeforge.revive import _informational

    # A SAFE finding no fixer handles is a note, not work: a correct fix (a null guard) turns a REVIEW finding
    # SAFE, and it must count as fixed (Vayra's Sector, 2026-09-30: guarded getEntityById lookups "remained").
    findings = [f for f in (scanned if scanned is not None else attempt_state.scan_packet_tree(packet, working)) if not _informational(f)]
    target_file = packet.get("file") or ""
    targets = set(packet.get("merged") or [packet["finding"]])
    remaining = [f for f in findings if f["id"] in targets and not f.get("accepted") and (not target_file or (f.get("file") or "") == target_file)]
    new, worse, notes = _damage(packet, Path(working), findings)
    reasons = []
    if remaining:
        reasons.append(f"{len(remaining)} " + ", ".join(f"`{i}`" for i in sorted({f['id'] for f in remaining})) + " finding(s) remain: " + "; ".join((f.get("evidence") or [f["explanation"]])[0] for f in remaining[:3]))
    if new:
        reasons.append("new findings appeared: " + ", ".join(new[:10]))
    if worse:
        reasons.append("findings that were there before got worse: " + "; ".join(worse[:10]))
    return {"status": "PASS" if not reasons else "FAIL", "reasons": reasons, "remaining": len(remaining), "new_findings": new, "worse_findings": worse,
            "notes": notes, "compile_checked": bool(packet.get("vanilla_core")), "changed_since_packet": _stale_files(packet, Path(working))}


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


LOCK_READS, LOCK_READ_PAUSE = 10, 0.1


@contextmanager
def _one_at_a_time(path: Path) -> Iterator[None]:
    """Hold an operating system lock on `path` for a moment; it ends with the process, however that ends."""
    with path.open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)  # waits up to 10 s, then OSError
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


class run_lock:
    """One escalation run per workspace. Pilots on 2026-09-29 collided: a stopped task left its agent children
    running, a second run started on the same workspace, and Git Bash could not see the Windows processes. A run
    records its PID in scratch/escalations/RUN.lock and a second run refuses while that process is alive."""

    def __init__(self, workspace: Path):
        self.path = Path(workspace).expanduser().resolve() / "scratch" / "escalations" / RUN_LOCK

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _one_at_a_time(self.path.with_name(self.path.name + ".guard")):  # so that two commands do not both find it free
            if self.path.exists():
                pid = self._holder()
                if pid != os.getpid() and _pid_alive(pid):
                    raise EscalationError(f"another escalation run (PID {pid}) is using this workspace; wait for it or stop it "
                                          f"(PowerShell: Stop-Process -Id {pid}, and its agent children), then remove {self.path} if it stays.")
            atomic_write_text(self.path, f"{os.getpid()}\n")
        return self

    def _holder(self) -> int:
        """The PID in the lock. One that cannot be read is not free: a BridgeForge from before 2026-12-28 may be writing it."""
        for _ in range(LOCK_READS):
            try:
                text = self.path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""
            if text.endswith("\n") and text.strip().isdecimal():
                return int(text)
            time.sleep(LOCK_READ_PAUSE)
        raise EscalationError(f"{self.path} does not say which process holds it, so another run may be starting. If no escalation run is going on, delete it.")

    def __exit__(self, *exc):
        try:
            if self.path.read_text(encoding="utf-8").split()[0] == str(os.getpid()):
                self.path.unlink()
        except (OSError, IndexError):
            pass
        return False


def _agent_command(agent: str | list[str]) -> tuple[str | list[str], str | list[str]]:
    """(the agent as resolved, what Popen gets)."""
    if isinstance(agent, str):
        agent = resolve_agent_command(agent)
        # Windows parses its own command lines (backslashed paths); POSIX needs the split.
        command: str | list[str] = agent if os.name == "nt" else shlex.split(agent)
    else:
        command = list(agent)
    if not command or (isinstance(command, str) and not command.strip()):
        raise EscalationError("No agent command given.")
    if isinstance(agent, str) and re.search(r"\bclaude(\.exe)?\b", agent, re.I) and re.search(r"(^|\s)(-p|--print)(\s|$)", agent):
        pointer = f"Your whole task is in {SANDBOX_PROMPT} in the current directory. Read it and follow it exactly."
        command = f'{command} "{pointer}"' if isinstance(command, str) else [*command, pointer]
    return agent, command


class AgentRun(NamedTuple):
    exit_code: int | None  # None: stopped at the timeout
    output: str  # the end of what it printed
    timeout: int

    def fault(self) -> str | None:
        """Why the agent did not end properly. What it left may be half an edit, even one that clears the finding (106.3 C2)."""
        if self.exit_code == 0:
            return None
        ended = f"was stopped at its timeout of {self.timeout}s" if self.exit_code is None else f"ended with exit code {self.exit_code}"
        return f"the agent {ended}, so its work may be unfinished; what it changed is kept in the attempt's folder for a person to look at"

    def hit_usage_limit(self, changed: list[str]) -> bool:
        """The agent's own message, which is all such an agent prints, from one that failed or changed nothing. An agent that worked may
        quote a mod's text about some usage limit."""
        return (self.exit_code != 0 or not changed) and len(self.output.strip()) < LIMIT_MESSAGE_LENGTH and bool(LIMIT_MESSAGE.search(self.output))


LIMIT_MESSAGE_LENGTH = 400
# A line that is the message itself ("You've hit your session limit, resets 3pm", "Claude usage limit reached"), not a sentence about a limit.
LIMIT_MESSAGE = re.compile(r"(?im)^\W*(?:error:\s*)?(?:you(?:'|\u2019| ha)ve (?:hit|reached) your (?:[\w-]+ ){0,2}limit|(?:claude (?:ai )?)?(?:usage|session|weekly|5-hour) limit (?:has been )?(?:reached|exceeded))")


def _start_agent(command: str | list[str], sandbox: Path, prompt: str, env: dict[str, str], timeout: int) -> AgentRun:
    """Output goes to a file, not a pipe, and a timeout kills the whole process tree: with capture_output, a helper process the agent
    started kept the pipe open after the agent was killed, and run() waited 13 hours on a Hegemony Expeditionary packet (2026-10-02)."""
    output_path = sandbox.parent / "AGENT_OUTPUT.full.txt"
    try:
        with output_path.open("w", encoding="utf-8", errors="replace") as output, tempfile.TemporaryFile("w+", encoding="utf-8") as stdin:
            stdin.write(prompt)
            stdin.seek(0)
            process = subprocess.Popen(command, cwd=sandbox, stdin=stdin, stdout=output, stderr=subprocess.STDOUT, env=env, text=True,
                                       start_new_session=os.name != "nt")
            try:
                exit_code: int | None = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                exit_code = None
    except OSError as exc:
        raise EscalationError(f"Could not start the agent command {(command if isinstance(command, str) else command[0])!r}: {exc}") from exc
    tail = output_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    if exit_code is None:
        tail += f"\nagent timed out after {timeout}s (process tree killed)"
    atomic_write_text(sandbox.parent / "AGENT_OUTPUT.txt", tail)
    return AgentRun(exit_code, tail, timeout)


def _prepare_attempt(workspace: Path, packet: dict, number: int, feedback: str,
                     earlier: tuple[dict, list[dict]] | None) -> tuple[Path, str, tuple[dict, list[dict]]]:
    """(the attempt's folder with a fresh copy of working/, the agent's prompt, the state the copy starts from)."""
    attempt_dir = workspace / "scratch" / "escalations" / packet["id"] / f"attempt-{number}"
    if attempt_dir.exists():
        _remove_tree(attempt_dir)
    sandbox = attempt_dir / "working"
    shutil.copytree(workspace / "working", sandbox, ignore=shutil.ignore_patterns("*.pre-bf-*"))
    # The sandbox's starting state, so a later apply compares the attempt with its own start, not with a
    # working/ that other packets have changed since (ROADMAP P15 31.8, Angry Periphery 2026-09-28).
    start = attempt_state.record_start(packet, attempt_dir, earlier)
    shown = {**packet, "verify": f'{packet["verify"]} --working "{sandbox}"'}
    # The agent writes its note INSIDE the sandbox, under a reserved name that is moved out before the diff.
    # Pilot 2026-09-29: an agent is confined to its working directory, so a note path one level up was refused
    # and it wrote NOTE.md in the sandbox (Arthr's Faction Blender); and an agent using file tools never
    # expands "$BF_NOTE", so it created a file of that name (Fantastic Furniture, Vesperon Combine). Every such
    # attempt was REJECTED as a change outside the packet. So the prompt names the real in-sandbox path.
    prompt = render_packet(shown).replace(str(workspace / "working"), str(sandbox)).replace("$BF_NOTE", str(sandbox / SANDBOX_NOTE)) + feedback
    atomic_write_text(attempt_dir / "PROMPT.md", prompt)
    # Also inside the sandbox, removed before the diff: stdin alone raced. Fast Engine Rendering's agents
    # (2026-09-29) got "no stdin data received in 3s" and exited, so a Claude CLI is also told to read this file.
    atomic_write_text(sandbox / SANDBOX_PROMPT, prompt)
    return attempt_dir, prompt, start


def _take_note(sandbox: Path, note: Path, start: dict[str, str]) -> None:
    """The note, wherever the agent put it inside the sandbox: the reserved name, an unexpanded variable name, or a NOTE.md the
    mod itself does not ship. The first found becomes the attempt's note; the rest go, and the prompt too."""
    for name in (SANDBOX_NOTE, "$BF_NOTE", "%BF_NOTE%", "NOTE.md"):
        stray = sandbox / name
        if not stray.is_file() or (name == "NOTE.md" and name in start):
            continue
        if not note.is_file():
            shutil.move(str(stray), str(note))
        else:
            stray.unlink()
    (sandbox / SANDBOX_PROMPT).unlink(missing_ok=True)


def _judge(packet: dict, sandbox: Path, changed: list[str], note: Path, ran: AgentRun) -> tuple[str, list[str], dict]:
    """(REJECTED, FAILED or VERIFIED, the reasons, `verify`'s result when it ran) for what the agent left."""
    fault = ran.fault()
    reasons = [fault] if fault else []
    outside = [name for name in changed if name not in packet["allowed_files"]]
    if outside:
        return "REJECTED", ["changed files outside the packet: " + ", ".join(outside), *reasons], {}
    if not changed:
        return "FAILED", ["the agent changed nothing", *reasons], {}
    check = verify(packet, sandbox)
    reasons += check["reasons"]
    if not note.is_file() or not note.read_text(encoding="utf-8", errors="replace").strip():
        reasons.append("no note written to $BF_NOTE (what changed, why, evidence, behaviour change)")
    return "FAILED" if reasons else "VERIFIED", reasons, check


def _apply_new(workspace: Path, packet: dict, attempt_dir: Path, start: dict[str, str], changed: list[str], reference_core: Path | None,
               libs: list[Path] | None) -> tuple[dict | None, str | None]:
    """Copy a just verified attempt into working/: (the jar rebuild, None), or (None, why it was left) when somebody edited one of its
    files while the agent worked: the copy would overwrite that edit (106.3 C6)."""
    working = workspace / "working"
    edited = attempt_state.moved_on(start, working, changed)
    if edited:
        return None, (f"NOT APPLIED: {', '.join(edited)} changed in {working} while the agent worked. The verified copy is in "
                      f"{attempt_dir / 'working'}; merge it by hand, or run the packet again")
    _copy_back(packet, attempt_dir / "working", working, changed)
    shutil.copyfile(attempt_dir / "NOTE.md", packets_dir(workspace) / f"{packet['id']}.NOTE.txt")
    from bridgeforge.revive_jars import rebuild_after_fix

    return rebuild_after_fix(workspace, packet, changed, reference_core=reference_core, libs=libs), None


def _auto_accept(workspace: Path, packet: dict, number: int, attempt_dir: Path, now) -> dict:
    """ROADMAP 73 E2 / item 75 R3: reachable only once escalation_policy.ENABLED is on (`run_packet` refuses until then)."""
    from bridgeforge.escalation.escalation_policy import apply_attempt
    from bridgeforge.escalation.escalation_review import review_attempt

    review = review_attempt(workspace, packet["id"], gate=True, packet=packet)
    assessment = review["gate"] if review else {"eligible": False, "failed": "the attempt folder is gone"}
    if not assessment["eligible"]:
        return {"auto_accept_blocked": assessment["failed"]}
    apply_attempt(workspace, packet, number, assessment, now=now)
    shutil.copyfile(attempt_dir / "NOTE.md", packets_dir(workspace) / f"{packet['id']}.NOTE.txt")
    return {"outcome": "APPLIED", "auto_accepted": True}


def _packet_to_run(workspace: Path, packet_name: str, auto_accept: bool) -> dict:
    if auto_accept:
        from bridgeforge.escalation.escalation_policy import AutoAcceptError, require_enabled

        try:
            require_enabled()
        except AutoAcceptError as exc:
            raise EscalationError(str(exc)) from exc
    packet = load_packet(workspace, packet_name)
    if packet["kind"] != "agent":
        raise EscalationError(f"{packet_name} is an owner packet ({packet['tier']}): it needs a decision, not an agent.")
    return packet


def _remove_attempts(workspace: Path, packet_id: str, *, keep: int | None) -> None:
    """A new run starts clean: attempts left by an earlier run (a stopped batch's attempt-2 beside this run's attempt-1) made the review
    sheet show the stale one, while apply took this run's (Hegemony Expeditionary, 2026-10-02). Only the verified attempt still waiting to be
    applied stays, until a new one is VERIFIED: a run that fails or meets a usage limit used to cost it."""
    for folder in sorted((workspace / "scratch" / "escalations" / packet_id).glob("attempt-*")):
        if folder.name != f"attempt-{keep}":
            _remove_tree(folder)


def run_packet(workspace: Path, packet_name: str, agent: str | list[str], *, apply: bool = False, retries: int = 1,
               timeout: int = 1800, auto_accept: bool = False, now=None, reference_core: Path | None = None,
               libs: list[Path] | None = None, ledger: bool = True) -> dict:
    """Run the agent on one packet, up to 1 + `retries` times. `ledger=False` leaves reports/escalations/ledger.jsonl to the caller
    (`ledger_entries`): packets run side by side are other processes, and two of them appending to one file can lose a line."""
    workspace = Path(workspace).expanduser().resolve()
    packet = _packet_to_run(workspace, packet_name, auto_accept)
    agent, command = _agent_command(agent)
    attempts: list[dict] = []
    feedback, start = "", None
    kept = attempt_state.waiting_attempt(workspace, packet["id"])
    _remove_attempts(workspace, packet["id"], keep=kept)
    for number in range((kept or 0) + 1, (kept or 0) + retries + 2):
        attempt_dir, prompt, start = _prepare_attempt(workspace, packet, number, feedback, start)
        sandbox, note = attempt_dir / "working", attempt_dir / "NOTE.md"
        env = agent_environment({"BF_PACKET": str(packets_dir(workspace) / f"{packet['id']}.json"), "BF_PROMPT": str(sandbox / SANDBOX_PROMPT),
                                 "BF_NOTE": str(sandbox / SANDBOX_NOTE), "BF_WORKING": str(sandbox)})
        ran = _start_agent(command, sandbox, prompt, env, timeout)
        _take_note(sandbox, note, start[0])
        changed = attempt_state.changed_since(start[0], attempt_state.tree(sandbox))
        if ran.hit_usage_limit(changed):
            attempt_state.record_outcome(attempt_dir, attempt_state.STOPPED, ["the agent's usage limit"])
            raise UsageLimitReached(f"the agent reached its usage limit at packet {packet['id']}, attempt {number}; that attempt is not counted "
                                    f"as a failure. Its output is in {attempt_dir}. Run the same command again once the limit has reset.")
        outcome, reasons, check = _judge(packet, sandbox, changed, note, ran)
        attempt_state.record_outcome(attempt_dir, outcome, reasons)
        jar_rebuild = not_applied = None
        if outcome == "VERIFIED" and apply:
            jar_rebuild, not_applied = _apply_new(workspace, packet, attempt_dir, start[0], changed, reference_core, libs)
            outcome, reasons = ("VERIFIED", [not_applied]) if not_applied else ("APPLIED", reasons)
        entry = {"packet": packet["id"], "finding": packet["finding"], "file": packet.get("file"), "tier": packet["tier"], "runner": "agent",
                 "attempt": number, "outcome": outcome, "reasons": reasons, "changed": changed, "agent_exit": ran.exit_code,
                 "classification": "REVIEW" if outcome in ("VERIFIED", "APPLIED") else None,
                 **({"jar_rebuild": jar_rebuild} if jar_rebuild else {}), **({} if ledger else {"at": _now(now)})}
        if ledger:
            append_ledger(workspace, entry, now)
        if outcome == "VERIFIED" and auto_accept and not apply:
            entry = {**entry, **_auto_accept(workspace, packet, number, attempt_dir, now)}
        attempts.append({**entry, "attempt_dir": str(attempt_dir), "verify": check, **({"not_applied": not_applied} if not_applied else {})})
        if outcome in ("VERIFIED", "APPLIED") and ledger:  # else the caller has yet to record it, and the next run removes the older one
            _remove_attempts(workspace, packet["id"], keep=number)
        if outcome in ("VERIFIED", "APPLIED", "REJECTED"):
            break
        feedback = "\n## Previous attempt failed\n\nBridgeForge rejected the last attempt:\n" + "".join(f"- {r}\n" for r in reasons) + "\nStart again from the unchanged files.\n"
    final = attempts[-1]
    return {"schema_version": SCHEMA_VERSION, "mode": "ESCALATION_RUN", "packet": packet["id"], "outcome": final["outcome"],
            "applied": final["outcome"] == "APPLIED", "not_applied": final.get("not_applied"), "auto_accepted": bool(final.get("auto_accepted")),
            "auto_accept_blocked": final.get("auto_accept_blocked"), "jar_rebuild": final.get("jar_rebuild"), "attempts": attempts,
            "note": "Verified agent changes are REVIEW: they cleared the finding and the scan (and compile check, if any), not a live test."}


def ledger_entries(result: dict) -> list[dict]:
    """The ledger lines of a `run_packet(..., ledger=False)` result, one per attempt, each with the time its attempt ended."""
    return [{key: value for key, value in attempt.items() if key not in ("attempt_dir", "verify", "not_applied")} for attempt in result["attempts"]]


JAR_SOURCE_ROOTS = ("jars/src/", "jar/src/", "src/")


def _jar_source_root(packet: dict, working: Path, changed: list[str]) -> tuple[str | None, str | None]:
    """(the folder of the changed sources that a jar is built from, None when no jar is; why it cannot be rebuilt, if so). A source outside the
    usual folders counts when its class is in a declared jar: the game runs that class, not the source (106.3 C12)."""
    from bridgeforge.jar_backed import jars_of_sources
    from bridgeforge.revive_jars import _Refused, _source_root

    usual = next((root for root in JAR_SOURCE_ROOTS if any(name.startswith(root) for name in changed)), None)
    if usual:
        return usual, None
    backed = sorted(set(changed) & {*(packet.get("jar_sources") or {}), *jars_of_sources(working, changed)})
    roots, why = set(), None
    for name in backed:
        try:
            roots.add(_source_root(working, name) + "/")
        except (_Refused, OSError) as exc:
            why = str(exc)
    if len(roots) > 1:
        why = f"the sources lie in {len(roots)} folders ({', '.join(sorted(roots))}); rebuild by hand"
    return (sorted(roots)[0] if roots else "." if backed else None), why


def _lost_with_their_source(without_source: list[str], before: Path, after: Path) -> list[str]:
    """The classes without source that `before` (the mod's source tree) still declared in a file the attempt (`after`) changed or removed.
    The rebuilt jar keeps their old bytes, so nothing else shows that the attempt dropped them. An anonymous or local class (`A$1`) is not
    counted (its number is in no source): nothing outside its own file can name it, and an edit of that file may well end one."""
    from bridgeforge.bytecode.jar_patch import _package_path

    declared: set[tuple[str, str]] = set()
    for source in sorted(before.rglob("*.java")):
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
    from bridgeforge.mod_files import jar_entries, read_mod_info
    from bridgeforge.rebuild_jar import rebuild_jar

    jars = jar_entries(read_mod_info(workspace / "working"))
    if len(jars) != 1:
        raise EscalationError(f"--rebuild-jar needs exactly one jar in mod_info.json (found {len(jars)}); rebuild by hand.")
    ours, theirs = (folder / "working" / jars[0] for folder in (workspace, attempt_dir))
    if sha256_file_or_none(ours) != sha256_file_or_none(theirs):  # built from the attempt's copy, put over ours
        raise EscalationError(f"working/{jars[0]} is not the jar the attempt started from (a patch or a translation since?), and a rebuild from the attempt "
                              "would undo that. Run the packet again, or put just the edited class in with --patch-class.")
    result = rebuild_jar(attempt_dir, sources=f"working/{source_root.rstrip('/')}", jar=f"working/{jars[0]}",
                         vanilla_core=Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None,
                         output=attempt_dir / "rebuild")
    comparison = result.get("comparison") or {}
    if result.get("status") not in ("PASS", "REVIEW") or comparison.get("unexpected_member_or_class_loss"):
        raise EscalationError(f"the attempt's jar rebuild is {result.get('status')}: " + str(result.get("reason") or comparison.get("removed_classes") or "a class or member was lost"))
    if comparison.get("translation_undone"):
        raise EscalationError(f"the attempt's jar rebuild is refused: {comparison['translation_undone'][0]}")
    without_source = comparison.get("classes_without_source") or []
    lost = _lost_with_their_source(without_source, workspace / "working" / source_root, attempt_dir / "working" / source_root)
    if lost:
        raise EscalationError(f"the attempt removed the source of {len(lost)} class(es) the jar still holds: {', '.join(lost[:10])}. Other code may use them; "
                              "put the source back, or remove the class by hand.")
    return {"jar": jars[0], "new_jar": result["new_jar"], "status": result["status"],
            "changed_classes": [c["class"] for c in comparison.get("class_changes") or []], "added_classes": comparison.get("added_classes") or [],
            "classes_without_source": without_source}


def _attempt_to_apply(workspace: Path, packet_id: str, attempt: int | None) -> tuple[int, Path]:
    """(number, folder) of the attempt to apply: the newest one whose own newest agent entry in the ledger is VERIFIED, or `attempt` when that
    is. Every run numbers from 1 again, so an older line of the same number may speak of work that is gone (106.3 C1)."""
    entries, unreadable = attempt_state.ledger_attempts(workspace, judged=True)
    root = workspace / "scratch" / "escalations" / packet_id
    mine = {number: entry for (packet, number), entry in entries.items() if packet == packet_id}
    why = {number: attempt_state.why_not_applicable(entry, root / f"attempt-{number}") for number, entry in mine.items()}
    if attempt is None:
        usable = [number for number, reason in why.items() if reason is None]
        if not usable:
            raise EscalationError(f"{packet_id} has no VERIFIED attempt in the ledger; run it first."
                                  + "".join(f" Attempt {number}: {reason}." for number, reason in why.items()))
        attempt = usable[-1]
    elif attempt not in mine:
        raise EscalationError(f"attempt {attempt} of {packet_id} is not recorded as VERIFIED.")
    elif why[attempt]:
        raise EscalationError(f"attempt {attempt} of {packet_id} is not recorded as VERIFIED: {why[attempt]}. Run the packet again, or look at "
                              f"{root / f'attempt-{attempt}'} and copy the change by hand.")
    folder = root / f"attempt-{attempt}"
    if not (folder / "working").is_dir():
        raise EscalationError(f"{folder / 'working'} is gone; run the packet again.")
    if unreadable and attempt_state.folder_outcome(folder) is None:
        raise EscalationError(f"{unreadable} line(s) of {packets_dir(workspace) / 'ledger.jsonl'} cannot be read, and this older attempt has no other record of "
                              "how it ended; run the packet again.")
    return attempt, folder


def _attempt_changes(packet: dict, sandbox: Path, working: Path) -> list[str]:
    """The files the attempt changed. Refuses when working/ moved on under them or one lies outside the packet."""
    stale = _stale_files(packet, working)
    if stale:
        raise EscalationError("working/ changed since the packet was made (" + ", ".join(stale) + "); run the packet again.")
    start = read_json(sandbox.parent / attempt_state.START_TREE_FILE)
    if isinstance(start, dict):
        changed = attempt_state.changed_since(start, attempt_state.tree(sandbox))
        edited = attempt_state.moved_on(start, working, changed)
        if edited:
            raise EscalationError("working/ changed these files since the attempt started (" + ", ".join(edited) + "); run the packet again.")
    else:  # attempts made before START_TREE.json existed
        changed = attempt_state.changed_since(attempt_state.tree(working), attempt_state.tree(sandbox))
    outside = [name for name in changed if name not in packet["allowed_files"]]
    if outside:
        raise EscalationError("the attempt changed files outside the packet: " + ", ".join(outside))
    if not changed:
        raise EscalationError("the attempt matches working/ already; nothing to apply.")
    return changed


def _patch_into_jars(workspace: Path, packet: dict, sandbox: Path, changed: list[str], allow_removed: list[str] | None) -> list[dict]:
    """Patch only the edited classes into their jar (patch-jar-class: refuses a removed member unless named, a new top-level class, or a
    sandbox-forbidden reference), instead of rebuilding the whole jar. Done by hand for Neutrino (tomatopaste) and The Mayorate, 2026-10-02."""
    import zipfile

    from bridgeforge.bytecode.jar_patch import patch_jar_classes
    from bridgeforge.jar_backed import class_entry
    from bridgeforge.mod_files import jar_entries, read_mod_info

    working = workspace / "working"
    jars = [j for j in jar_entries(read_mod_info(working)) if (working / j).is_file()]
    held = {}
    for jar in jars:
        with zipfile.ZipFile(working / jar) as archive:
            held[jar] = set(archive.namelist())
    by_jar: dict[str, list[Path]] = {}
    for name in [n for n in changed if n.endswith(".java")]:
        entry = class_entry(sandbox / name) + ".class"
        home = next((jar for jar in jars if entry in held[jar]), None)
        if home is None:
            raise EscalationError(f"{name}: class {entry} is in no declared jar; nothing to patch.")
        by_jar.setdefault(home, []).append(sandbox / name)
    vanilla = Path(packet["vanilla_core"]) if packet.get("vanilla_core") else None
    patched = []
    for jar, sources in by_jar.items():
        check = patch_jar_classes(workspace, jar, sources, vanilla_core=vanilla, allow_removed=allow_removed)
        if check["status"] != "PASS":
            command = ""
            if any("--allow-changed" in text for text in check.get("refusals") or []):  # `escalation apply` has no such option
                files = " ".join(f'"{source}"' for source in sources)
                core = f' --vanilla-core "{vanilla}"' if vanilla else ""
                command = f'. --allow-changed belongs to: bridgeforge patch-jar-class "{workspace}" --jar "{jar}" {files}{core} --install'
            raise EscalationError(f"patching {jar} refused: {check.get('refusals') or check['compile']['errors'][:2]}{command}")
        done = patch_jar_classes(workspace, jar, sources, vanilla_core=vanilla, allow_removed=allow_removed, install=True)
        patched.append({"jar": jar, "classes": [c["class"] for c in check["classes"]], "backup": done.get("backup_jar")})
    return patched


def _install_rebuilt(workspace: Path, packet: dict, rebuilt: dict) -> dict:
    """The rebuilt jar in working/, the old one moved to scratch/ and noted in MOVES.log."""
    from datetime import date

    target = workspace / "working" / rebuilt["jar"]
    moved = workspace / "scratch" / f"moved-{date.today().isoformat()}" / f"{packet['id']}-{target.name}"
    moved.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(target), str(moved))
    shutil.copy2(rebuilt["new_jar"], target)
    record_install(workspace, target, f"escalation {packet['id']}")
    with (workspace / "scratch" / "MOVES.log").open("a", encoding="utf-8") as handle:
        handle.write(f"{date.today().isoformat()} moved working/{rebuilt['jar']} -> {moved.relative_to(workspace / 'scratch').as_posix()} "
                     f"(escalation {packet['id']}: jar rebuilt from the verified attempt, {rebuilt['status']})\n")
    return {**rebuilt, "previous_jar": str(moved)}


def apply_verified(workspace: Path, packet_name: str, *, attempt: int | None = None, now=None, rebuild_jar: bool = False,
                   patch_classes: bool = False, allow_removed: list[str] | None = None) -> dict:
    """Copy an attempt already VERIFIED into `working/` without re-running the agent (P15 item 20.12).

    `run --apply` re-runs the agent and applies whatever the new attempt produces, which nobody has
    reviewed (item 21: Yunru's reviewed attempt had to be copied by hand). This takes the newest attempt the
    ledger records as VERIFIED (or `attempt`), refuses when the packet's files changed since the packet or
    the attempt touched files outside it, re-verifies the attempt's copy, and copies back with backups.
    It takes the run lock: a run in progress replaces the very folders this reads (106.3 C1).
    """
    workspace = Path(workspace).expanduser().resolve()
    load_packet(workspace, packet_name)  # a mistyped name is refused before a lock is made
    with run_lock(workspace):
        return _apply_locked(workspace, load_packet(workspace, packet_name), attempt, now, rebuild_jar, patch_classes, allow_removed)


def _apply_locked(workspace: Path, packet: dict, attempt: int | None, now, rebuild_jar: bool, patch_classes: bool, allow_removed: list[str] | None) -> dict:
    working = workspace / "working"
    attempt, folder = _attempt_to_apply(workspace, packet["id"], attempt)
    sandbox = folder / "working"
    changed = _attempt_changes(packet, sandbox, working)
    check = verify(packet, sandbox)
    if check["status"] != "PASS":
        raise EscalationError("the attempt no longer verifies: " + "; ".join(check["reasons"]))
    source_root, no_rebuild = _jar_source_root(packet, working, changed)
    rebuilt, patched = None, []
    if source_root and patch_classes:
        patched = _patch_into_jars(workspace, packet, sandbox, changed, allow_removed)
    elif source_root and no_rebuild:
        raise EscalationError(f"the attempt edits a source whose class a jar holds, and the game runs the jar's: {no_rebuild}. "
                              "Re-run with --patch-class to put just that class into its jar.")
    elif source_root and not rebuild_jar:
        raise EscalationError(f"the attempt edits jar sources ({source_root}); the shipped jar keeps the old code until rebuilt. "
                              "Re-run with --rebuild-jar to rebuild it from the attempt and install it, or --patch-class to put just that class into it.")
    elif source_root:
        rebuilt = _rebuild_attempt_jar(workspace, packet, folder, source_root)
    written = _copy_back(packet, sandbox, working, changed)
    if rebuilt:
        rebuilt = _install_rebuilt(workspace, packet, rebuilt)
    note = folder / "NOTE.md"
    if note.is_file():
        shutil.copyfile(note, packets_dir(workspace) / f"{packet['id']}.NOTE.txt")
    append_ledger(workspace, {"packet": packet["id"], "finding": packet["finding"], "file": packet.get("file"), "tier": packet["tier"],
                              "runner": "agent", "attempt": attempt, "outcome": "APPLIED", "reasons": [], "changed": changed,
                              "classification": "REVIEW", "applied_without_rerun": True}, now)
    return {"schema_version": SCHEMA_VERSION, "mode": "ESCALATION_APPLY", "packet": packet["id"], "attempt": attempt,
            "written": written, "verify": check, "rebuilt_jar": rebuilt, "patched_classes": patched}
