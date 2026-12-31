"""The one place the rig game is started, watched and stopped (ROADMAP-3 item 79.7).

`probe-group live` (live_run.running_game) and `boot-test` (boot_test.run_boot_test) both go through here: the launch from the
rig's bat with stdout/stderr in `<rig>/logs/<TESTID>.{stdout,stderr}.log`, the run manifest prepare/release, the launch watchdog,
the launcher Play click, the exit observation (NATURAL / KILLED), the graceful close on the probe's done marker, and the stop of
the rig's java and the launcher's whole tree. `tools/bf-test.ps1 launch` calls those two commands instead of launching itself.

The process helpers (`_running_java_under`, `_terminate_tree`, `java_started`) and the watchdog bound are looked up in `boot_test`
when used, so a test that replaces them there replaces them for every caller.
"""
from __future__ import annotations

import contextlib
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable


class GameRefused(RuntimeError):
    """The rig is not safe or ready to run a game (shared install, a game already running, no launcher)."""


class LaunchNoProcess(GameRefused):
    """The launch watchdog fired: no java process appeared (ROADMAP item 73 G4). The live result stage is LAUNCH_NO_PROCESS."""


EXIT_POLL_SECONDS = 2.0


def settle_exit(process, wait: float, *, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                java_left: Callable[[], bool] = lambda: False) -> tuple[str, int | None]:
    """Wait up to `wait` seconds for the launched process to exit by itself: (NATURAL, its integer return code), or (KILLED, None)
    when it is still running at the bound or left a java process behind. Never returns a code for a process that was not seen to exit."""
    from .exit_observation import KILLED, observed_exit

    deadline = clock() + wait
    while process.poll() is None:
        if clock() >= deadline:
            return KILLED, None
        sleep(EXIT_POLL_SECONDS)
    return observed_exit(process.poll(), java_left())


_CMD_UNSAFE = re.compile(r'["%!\x00-\x1f\x7f]')


def command_line(bat: Path, log: Path, err: Path) -> str:
    # A raw command-line string, not a list: the leading-quote + redirection form only works verbatim (list2cmdline would corrupt it).
    # So no path may hold what cmd.exe would act on inside it: `"` ends the quoting, `%` and `!` expand variables. The mass test
    # named its log after the mod's id, and an id such as `x" & <command> & rem ` ran the command (ROADMAP-3 93.47).
    for path in (bat, log, err):
        if _CMD_UNSAFE.search(str(path)):
            raise ValueError(f"refusing to launch: a path holds a character cmd.exe would act on: {str(path)!r}")
    return f'cmd.exe /c ""{bat}" > "{log}" 2> "{err}""'


def start_game(rig: Path, bat: Path, log: Path, err: Path, env: dict[str, str] | None = None):
    """Start the rig's launcher bat with its output in `log` / `err`. The only place the game process is created. `env`, when
    given, is the game process's whole environment (a direct start adds its JAVA_TOOL_OPTIONS there, 95.4).

    An earlier run's logs of the same name go first: until cmd.exe has opened the file anew, its main-menu line read as this
    run's, and a game that never started passed (106.3). Raises GameRefused when they cannot be deleted."""
    line = command_line(bat, log, err)
    for old in (log, err):
        try:
            old.unlink(missing_ok=True)
        except OSError as exc:
            raise GameRefused(f"{old} is an earlier run's log and could not be deleted ({exc}); its lines would be read as this run's") from exc
    return subprocess.Popen(line, cwd=str(rig), env=env)


def prepare_manifest(rig: Path, test_id: str, kind: str, *, targets: list[str], expected: list[str], scenario: str, bat: Path) -> dict:
    """R1: record what is staged before anything starts. Raises run_manifest.ManifestError."""
    from .run_manifest import prepare_run

    return prepare_run(rig, test_id, kind, targets=targets, expected=expected, scenario=scenario, launcher=bat)


@contextlib.contextmanager
def released_on_error(rig: Path, test_id: str, bat: Path):
    """Give the rig back when a step before the game's start raises: it must not stay owned by a run that never began."""
    try:
        yield
    except BaseException:
        release_manifest(rig, test_id, bat)
        raise


def release_manifest(rig: Path, test_id: str, bat: Path) -> None:
    """The run ended: re-hash the staged files and give the rig back. A failure here is left visible (no completion record means the
    evaluator refuses the run), never swallowed into a pass."""
    from .run_manifest import ManifestError, release_run

    try:
        release_run(rig, test_id, bat)
    except (ManifestError, OSError):
        pass


def watch_windows(rig: Path, test_id: str, process):
    """Start the window watcher for this launch (window_watch): dialog text, window and no-main-menu screenshots. Pass the result to
    stop_game, which stops it after the game is stopped."""
    from . import boot_test
    from .launcher_click import descendant_pids
    from .window_watch import WindowWatcher

    def pids() -> set[int]:
        found = {item["pid"] for item in boot_test._running_java_under(rig) if isinstance(item.get("pid"), int)}
        return found | descendant_pids(process.pid) | {process.pid}

    return WindowWatcher(rig, test_id, pids).start()


def watchdog_tripped(rig: Path, process, launched_at: float, state: dict, test_id: str | None = None) -> bool:
    """Launch watchdog (ROADMAP 60f): True when no java process has appeared LAUNCH_WATCHDOG_SECONDS after launch. `state` keeps
    whether java was ever seen."""
    from . import boot_test

    if not state.get("seen"):
        state["seen"] = boot_test.java_started(rig, process.pid)
        if not state["seen"] and time.monotonic() - launched_at >= boot_test.LAUNCH_WATCHDOG_SECONDS:
            if test_id:
                with (Path(rig) / "logs" / f"{test_id}.windows.txt").open("a", encoding="utf-8") as handle:
                    handle.write(f"{time.strftime('%H:%M:%S')} watchdog: LAUNCH_NO_PROCESS no java process for the rig {boot_test.LAUNCH_WATCHDOG_SECONDS:.0f} s after launch\n")
            return True
    return False


def click_launcher(rig: Path, process) -> str | None:
    """One attempt to press Play in the launcher window (it waits for a click before the game logs anything, owner 2026-10-11)."""
    from . import boot_test
    from .launcher_click import click_launcher_once, descendant_pids

    pids = {item["pid"] for item in boot_test._running_java_under(rig) if isinstance(item.get("pid"), int)} | descendant_pids(process.pid)
    return click_launcher_once(pids)


def stop_game(rig: Path, test_id: str, process, *, record_exit: bool = False, await_exit: bool = False, exit_wait: float = 0,
              graceful: bool = False, manifest_id: str | None = None, watcher=None) -> None:
    """Observe the exit before anything is killed, then stop the rig's java and the launcher's tree.

    `record_exit` (natural exit): when `await_exit`, wait up to `exit_wait` seconds for the game to quit by itself and write
    <rig>/logs/<TESTID>.exit.json (NATURAL with the code, else KILLED with the reason); a run that did not finish records KILLED.
    `graceful` (without `record_exit`): a finished run (`await_exit`) closes the game through the probe's done marker first.
    A stop that observes nothing drops the record an earlier run of the same id left: `record --observe-exit` read that run's
    NATURAL 0 for this one (106.3). Whatever the observing raises, Ctrl+C included, the game is stopped before it goes on up."""
    observed = False
    try:
        observed = _observe_exit(rig, test_id, process, record_exit=record_exit, await_exit=await_exit, exit_wait=exit_wait, graceful=graceful, manifest_id=manifest_id)
    finally:
        try:
            _kill_game(rig, process)
        finally:
            if watcher is not None:
                watcher.stop()
        if not observed:  # last: a file that cannot be deleted must not leave the game running
            _drop_exit_record(rig, test_id)


def _observe_exit(rig: Path, test_id: str, process, *, record_exit: bool, await_exit: bool, exit_wait: float, graceful: bool, manifest_id: str | None) -> bool:
    """Write down how the game ended, before anything is killed; False when this stop observes nothing."""
    from . import boot_test
    from .exit_observation import KILLED, NO_MARKER, NO_WINDOW, NOT_FINISHED, killed_after_wait, write_exit_observation

    def java_left() -> bool:
        return bool(boot_test._running_java_under(rig))

    why: str | None
    if record_exit:
        observed, code, why = KILLED, None, NOT_FINISHED
        if await_exit:
            observed, code = settle_exit(process, exit_wait, java_left=java_left)
            why = killed_after_wait(process) if observed == KILLED else None
        write_exit_observation(rig, test_id, observed, code, why)
        return True
    if graceful and await_exit and manifest_id:
        from .graceful_exit import close_message, graceful_close
        from .launcher_click import descendant_pids

        observed, code, why = graceful_close(rig, manifest_id, process, settle=settle_exit,
                                             pids=lambda: {j["pid"] for j in boot_test._running_java_under(rig) if isinstance(j.get("pid"), int)} | descendant_pids(process.pid),
                                             java_left=java_left)
        write_exit_observation(rig, test_id, observed, code, why, asked=None if why in (NO_MARKER, NO_WINDOW) else close_message()[0])
        return True
    return False


def _kill_game(rig: Path, process) -> None:
    """Stop the rig's java and the launcher's whole tree."""
    from . import boot_test

    for java in boot_test._running_java_under(rig):
        if isinstance(java.get("pid"), int):
            boot_test._terminate_tree(java["pid"])
    if process.poll() is None:
        boot_test._terminate_tree(process.pid)
    try:
        process.wait(timeout=10)
    except Exception:
        pass


def _drop_exit_record(rig: Path, test_id: str) -> None:
    from .exit_observation import observation_path
    from .safeio import safe_unlink

    try:
        safe_unlink(observation_path(rig, test_id), [Path(rig) / "logs"])
    except (OSError, ValueError) as exc:  # raising here would replace the run's own result
        print(f"bridgeforge: {observation_path(rig, test_id)} is an earlier run's exit record and could not be deleted ({exc}); "
              "do not record this run with --observe-exit", file=sys.stderr)
