"""Generic New Game fallback for `live_run` (ROADMAP item 73 G1): page by page, read the screen, click, check the page changed.

The default, Ironclads and Nexerelin flows are fixed click lists measured on one layout each. A total conversion with a New Game screen
of its own stops the default flow on that page (the intended LIVE_STUCK). This loop continues from whatever page is up: it looks for a
teal confirm button in the lower right (`screen_read.confirm_button`), clicks it, and otherwise clicks the first selectable option row
(the measured positions of the first row of RC8's dialog, wide text first). A click that leaves the page unchanged moves on to the next
option row; a page that stays unchanged through every row (a loading screen, or a page this loop cannot read) ends the loop. Every page's
screenshot is kept so a stuck run can be read afterwards. An option that leads back to a page answered before gets the next option of that
page (104.36: Unofficial New Game Plus's first option opens a dialog that returns to its menu, so 12 pages went round it).

A text dialog's options are found by their colour and clicked where they stand (104.43). Tore Up Plenty's "Frigates (A-R)" is shorter than
the measured position, so every click missed it, and a planet drifting behind the dialog made each miss look like a new page.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .safeio import atomic_write_bytes
from .screen_read import Bitmap, Fills, confirm_button, option_texts, page_fingerprint, pages_differ

# First option row of RC8's New Game dialog: wide text (x 0.40), short text (0.30), the middle (0.50). live_run's FIRST_CHOICE,
# DIFFICULTY_NORMAL and IRONCLADS_SKILLS_AUTOMATIC, measured 2026-10-11 at y 0.618.
OPTION_ROWS: tuple[tuple[float, float], ...] = ((0.40, 0.618), (0.30, 0.618), (0.50, 0.618))
# The options of a text dialog are listed one under the other: UNGP's three stand at y 0.618, 0.638 and 0.658 (RC10UNB-20261226-G2).
OPTION_SPACING = 0.0201
MAX_OPTIONS = 5
DEFAULT_MAX_PAGES = 20
PAGE_PAUSE_SECONDS = 4.0


@dataclass(frozen=True)
class PageStep:
    page: int
    action: str  # confirm | option | row | unreadable | stuck | done
    point: tuple[float, float] | None = None
    changed: bool | None = None  # did the previous click change the page (None on the first page)
    shot: str | None = None


def _times_answered(answered: list[tuple], fingerprint: tuple) -> int:
    return sum(1 for seen in answered if not pages_differ(seen, fingerprint))


def run_pages(click: Callable[[float, float], object], sleep: Callable[[float], None], capture: Callable[[], Bitmap | None],
              done: Callable[[], bool], max_pages: int = DEFAULT_MAX_PAGES, pause: float = PAGE_PAUSE_SECONDS,
              shots_dir: Path | None = None, fills: Fills = ()) -> list[PageStep]:
    """Click through New Game pages until `done()` (the campaign probe's log line), `max_pages`, or a page that will not change."""
    steps: list[PageStep] = []
    previous = None
    last_action = ""
    option = 0
    row = 0
    unchanged = 0
    answered: list[tuple] = []  # the option pages whose click led somewhere, once per visit
    listed: list[tuple] = []  # the text dialogs answered so far, by their options
    for page in range(1, max_pages + 1):
        if done():
            steps.append(PageStep(page, "done"))
            break
        bitmap = capture()
        if bitmap is None:
            steps.append(PageStep(page, "unreadable"))
            break
        shot = None
        if shots_dir is not None:
            target = Path(shots_dir) / f"page-{page:02d}.bmp"
            atomic_write_bytes(target, bitmap.data)
            shot = str(target)
        fingerprint = page_fingerprint(bitmap)
        changed = None if previous is None else pages_differ(previous, fingerprint)
        previous = fingerprint
        if changed is False:
            unchanged += 1
            row = row + 1 if last_action == "row" else row
        else:
            unchanged = 0
        if unchanged > len(OPTION_ROWS):
            steps.append(PageStep(page, "stuck", None, changed, shot))
            break
        button = confirm_button(bitmap, fills)
        options = option_texts(bitmap) if button is None else []
        if options:
            visits = listed.count(tuple(options))
            if visits >= 2 * len(options):
                steps.append(PageStep(page, "stuck", None, changed, shot))
                break
            listed.append(tuple(options))
            unchanged = 0  # a dialog is judged by its options, not by what moves behind it
            action, point = "option", options[visits % len(options)]
        elif button is not None and not (changed is False and last_action == "confirm"):
            action, point = "confirm", button
        else:
            if changed is not False:  # a new visit: after n answers that came back here, option n + 1
                option = min(_times_answered(answered, fingerprint), MAX_OPTIONS - 1)
                answered.append(fingerprint)
            x, y = OPTION_ROWS[row % len(OPTION_ROWS)]
            action, point = "row", (x, round(y + option * OPTION_SPACING, 4))
        steps.append(PageStep(page, action, point, changed, shot))
        click(*point)
        sleep(pause)
        last_action = action
    return steps
