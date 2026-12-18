"""A person at the test machine during a live run: input the harness did not send (ROADMAP-3 100.10, owner-approved 2026-12-18).

The idle gate checks Test1 only before the launch. RC10-CTB2-0985a-20261218 was ended by a person: its input recorder
(`<log>.input.csv`, 98.13) shows the system's last-input tick moving every second from the first sample on, with the cursor
at the screen's top-right corner (1919,0; 1816,3) and another window in front, while the harness had sent nothing
(`<log>.actions.json` was `[]`); then the game exited. The run needed triage by hand.

The harness's own input, read from three passing runs with nobody there (RC10-WH1-0985a-20261217, RC10-WH2-0985a-20261218,
RC10-SA1-0985a-20261217), is:
- each logged click, key and scroll (`live_run.recording`): an input tick about 0.5 s after the note (click_fraction's 0.4 s
  settle), and for a scroll of 40 notches one tick a second for about 5 s (0.3 s + 0.12 s a notch);
- the Alt tap of `game_click.bring_to_front`, sent by every `hands.front()` and not logged as an action until 100.10: an input
  tick with the cursor still, 0.5 s before most actions and 1.6 to 3.9 s before the ones that first read the screen
  (`click_menu`'s menu reads, Nexerelin's page reads);
- nothing else: the launcher click is a posted window message (launcher_click.click_window), which moves no last-input tick,
  and holding the display on (93.58) is not input (CTB3's idle climbed to 958 s under it).

Since 100.10, `live_run.recording` stamps each action with the input recorder's tick (`tick`) and the ticks of the front()
calls before it (`fronts`), so a new run is judged against exactly what it sent. An older actions file has neither: its
actions are placed by their seconds from the first sample, with a wider margin, and a cursor-still input may precede an action
by up to FRONT_LEAD_SECONDS (the Alt tap before the screen reads), so key-only input in those spans is not seen there.

An input tick no window explains is foreign. MIN_FOREIGN_EVENTS of them make the run LIVE_INTERRUPTED: inconclusive, to be run
again, never LIVE_STUCK or a mod failure. Results on the five runs of 2026-12-17/18: CTB2 18 foreign, WH1, WH2, SA1 none,
CTB3 (no input at all, a native crash) none.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .input_recorder import TICK_WRAP
from .main_menu import STEADY_READS

VERDICT = "LIVE_INTERRUPTED"
MIN_FOREIGN_EVENTS = 2  # one stray tick is tolerated; CTB2 had 18
CLICK_SECONDS = 0.46  # click_fraction: 0.4 s settle, 0.06 s down
KEY_SECONDS = 0.06  # press_key's hold
SCROLL_SETUP, SCROLL_NOTCH = 0.3, 0.12  # game_click.scroll
FRONT_SECONDS = 0.5  # bring_to_front sleeps 0.5 s after its Alt tap
AFTER_MARGIN = 1.0  # the system can stamp the input up to a sample later (WH1: 0.6 s after a front)
STAMPED_MARGIN = 0.25  # before a stamped tick: the stamp is taken just before the input is sent
ANCHORED_MARGIN = 1.5  # an older file: actions placed by seconds from the first sample, which comes after a process lookup
# An older file's Alt tap before the screen reads: menu_point reads up to STEADY_READS times, each a capture and a 1 s sleep.
FRONT_LEAD_SECONDS = STEADY_READS * 2.0 + 5.0


@dataclass(frozen=True)
class InputEvent:
    """One new last-input tick seen by the recorder: when (the row's clock and the tick), where the cursor was, what was in front."""

    time: str
    tick: int
    sampled: int  # the row's own tick: when the recorder saw this input and the cursor
    cursor: tuple[int | None, int | None]
    foreground: str
    cursor_moved: bool


def _int(cell: str) -> int | None:
    try:
        return int(cell)
    except ValueError:
        return None


def input_events(text: str) -> tuple[int | None, list[InputEvent]]:
    """(the first sample's tick, every change of the last-input tick after the first sample). The first sample's last input
    came before the run and is not an event."""
    rows = [line.split(",") for line in text.splitlines()[1:] if line.count(",") >= 6]
    rows = [r for r in rows if _int(r[1]) is not None]
    if not rows:
        return None, []
    first_tick = _int(rows[0][1])
    events: list[InputEvent] = []
    previous_input, previous_cursor = _int(rows[0][2]), (_int(rows[0][4]), _int(rows[0][5]))
    for cells in rows[1:]:
        last_input, cursor = _int(cells[2]), (_int(cells[4]), _int(cells[5]))
        if last_input is not None and last_input != previous_input:
            events.append(InputEvent(cells[0], last_input, int(cells[1]), cursor, cells[6].strip(), cursor != previous_cursor))
        if last_input is not None:
            previous_input = last_input
        previous_cursor = cursor
    return first_tick, events


def _duration(action: str) -> float | None:
    """How long the harness's input for a logged action lasts; None for a note that sent nothing (a failed front)."""
    kind, _, args = action.partition(" ")
    if kind == "click":
        return CLICK_SECONDS
    if kind == "key":
        return KEY_SECONDS
    if kind == "scroll":
        try:
            notches = abs(int(args.split(",")[-1]))
        except ValueError:
            notches = 40
        return SCROLL_SETUP + SCROLL_NOTCH * notches
    return None


def _relative(tick: int, origin: int) -> float:
    """Seconds from `origin` to `tick` across the 49.7-day wrap, negative when before it."""
    return (((tick - origin + TICK_WRAP // 2) % TICK_WRAP) - TICK_WRAP // 2) / 1000.0


Windows = tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float, float]]]


def harness_windows(actions: list[dict], origin: int) -> Windows:
    """(spans any input may fall in, spans only a cursor-still input may fall in, front spans a moved cursor may fall in when the
    row was sampled after the click or scroll that followed), in seconds from `origin` (the first sample's tick). An action
    stamped with `tick` is placed by it; an older one by its `t` with a wider margin.

    The third kind: a click or scroll moves the cursor (SetCursorPos) right after its stamp and clicks 0.4 s later, so a row
    sampled in between shows the moved cursor with the last input still the front's Alt tap (review of 100.10: SA1 and WH2
    replayed as stamped runs). A person's cursor moved during the screen reads is sampled before the action, and stays foreign."""
    moving: list[tuple[float, float]] = []
    still: list[tuple[float, float]] = []
    moved_by_action: list[tuple[float, float, float]] = []
    for action in actions:
        stamped = isinstance(action.get("tick"), int)
        start = _relative(action["tick"], origin) if stamped else float(action.get("t") or 0.0)
        before = STAMPED_MARGIN if stamped else ANCHORED_MARGIN
        span = _duration(str(action.get("action", "")))
        if span is not None:
            moving.append((start - before, start + span + AFTER_MARGIN + (0 if stamped else ANCHORED_MARGIN)))
        fronts = action.get("fronts")
        if isinstance(fronts, list):
            for front in fronts:
                if isinstance(front, int):
                    at = _relative(front, origin)
                    still.append((at - STAMPED_MARGIN, at + FRONT_SECONDS + AFTER_MARGIN))
                    if span is not None and str(action.get("action", "")).startswith(("click", "scroll")):
                        moved_by_action.append((at - STAMPED_MARGIN, at + FRONT_SECONDS + AFTER_MARGIN, start - STAMPED_MARGIN))
        elif not stamped and span is not None:
            still.append((start - FRONT_LEAD_SECONDS, start))
    return moving, still, moved_by_action


def foreign_events(csv_text: str, actions: list[dict]) -> list[InputEvent]:
    """The recorder's input events no harness action explains (see the module docstring)."""
    origin, events = input_events(csv_text)
    if origin is None:
        return []
    moving, still, moved_by_action = harness_windows(actions, origin)
    foreign = []
    for event in events:
        at = _relative(event.tick, origin)
        if any(low <= at <= high for low, high in moving):
            continue
        if not event.cursor_moved and any(low <= at <= high for low, high in still):
            continue
        sampled = _relative(event.sampled, origin)
        if event.cursor_moved and any(low <= at <= high and sampled >= after for low, high, after in moved_by_action):
            continue
        foreign.append(event)
    return foreign


def _where(event: InputEvent) -> str:
    x, y = event.cursor
    cursor = f"{x},{y}" if x is not None and y is not None else "unknown"
    return f"{event.time} (cursor {cursor}, {event.foreground} in front)"


def judge(csv_path: Path, actions: list[dict]) -> dict | None:
    """{"foreign", "first", "last", "file"} when the run met at least MIN_FOREIGN_EVENTS inputs the harness did not send;
    None otherwise, and when there is no record (outside Windows, the recorder off)."""
    try:
        text = Path(csv_path).read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    found = foreign_events(text, actions)
    if len(found) < MIN_FOREIGN_EVENTS:
        return None
    return {"file": str(csv_path), "foreign": len(found), "first": _where(found[0]), "last": _where(found[-1])}


def judge_run(log: Path) -> dict | None:
    """`judge` for a run's log from the files beside it (`<log>.input.csv`, `<log>.actions.json`), for the steps that read a log
    and not a LiveResult: `probe-group report` and `record` (a LIVE_DONE turned LIVE_INTERRUPTED keeps a complete log). None
    without an actions file: the harness did not drive the run (`--interactive`, where the operator's input is the run)."""
    import json

    try:
        actions = json.loads(Path(f"{log}.actions.json").read_text(encoding="utf-8"))
    except OSError:
        return None
    except ValueError:
        actions = []
    return judge(Path(f"{log}.input.csv"), actions if isinstance(actions, list) else [])


def detail(found: dict, verdict: str, stage: str | None, before: str | None) -> str:
    """The LIVE_INTERRUPTED detail: when and where the foreign input was, and what the run had said before."""
    said = f"{verdict}" + (f" at {stage}" if stage else "") + (f": {before}" if before else "")
    return (f"a person used the test machine during the run: {found['foreign']} inputs the harness did not send, the first at "
            f"{found['first']}, the last at {found['last']} ({found['file']}). Inconclusive, not a mod failure: run it again "
            f"with nobody at the machine. Before this the run read {said}")
