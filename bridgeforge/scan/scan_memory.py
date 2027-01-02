"""Does a script put a live object of its own into campaign memory? (`campaign-memory-live-object`; split out with ROADMAP-3 104.74)"""
from __future__ import annotations

import re

from .scan_common import MEMORY_SELF_STORE_PATTERN
from .scan_javatext import _blank_java_comments, _brace_body

# A class that may put itself there. A Random holds primitive state only (KIND-STRANGER Vesperon). An intel, event or fleet group is in the save
# already, in the intel manager or the sector's scripts, and the game stores its own the same way: `set(KEY, this)` or `set("$.._eventRef", this)`
# in classes of each of these bases (RC10's starfarer.api.zip, 2027-01-02; the Knights Templar's TemCrusadeFGI).
_SAVED_BASES = frozenset({
    "Random", "BaseIntelPlugin", "BaseMissionIntel", "BaseEventIntel", "BaseEventManager", "BaseEventPlugin", "FleetGroupIntel", "BlockadeFGI",
    "GenericRaidFGI", "BaseHubMission", "HubMissionWithSearch", "HubMissionWithTriggers", "HubMissionWithBarEvent"})
_CLASS = re.compile(r"\bclass\s+\w+(?:\s*<[^{]*?>)?(?:\s+extends\s+(?:\w+\.)*(\w+))?[^{;]*\{")
# A field of the screen: the save would drag the whole interface in, whatever the class is.
_SCREEN_FIELD = re.compile(r"(?:^|[;{}])\s*((?:@\w+\s+|private\s+|protected\s+|public\s+|final\s+|static\s+|transient\s+)*)"
                           r"(?:\w+\.)*(?:\w*PanelAPI|TooltipMakerAPI|UIComponentAPI|InteractionDialogAPI|ButtonAPI|SpriteAPI|TextFieldAPI)\s+\w+\s*[=;,]")


def _own_fields(body: str) -> str:
    """A class body without what its methods and inner classes hold."""
    depth, out = 0, []
    for char in body:
        depth -= char == "}"
        out.append(char if depth <= 1 or char in "{}\n" else " ")
        depth += char == "{"
    return "".join(out)


def stores_live_self(text: str) -> bool:
    """Whether a class that the save does not hold anyway, or one that holds parts of the screen, stores `this` in campaign memory. Judged for
    the innermost named class around the call: an intel's file often holds panels too (review of PR 496)."""
    code = _blank_java_comments(text, strings=True)
    classes = [(found.start(), found.end() - 1 + len(_brace_body(code, found.end() - 1)), found) for found in _CLASS.finditer(code)]
    for call in MEMORY_SELF_STORE_PATTERN.finditer(code):
        around = [found for start, end, found in classes if start < call.start() < end]
        if not around or around[-1].group(1) not in _SAVED_BASES:
            return True
        fields = _own_fields(_brace_body(code, around[-1].end() - 1))
        if any("static" not in field.group(1) and "transient" not in field.group(1) for field in _SCREEN_FIELD.finditer(fields)):
            return True
    return False
