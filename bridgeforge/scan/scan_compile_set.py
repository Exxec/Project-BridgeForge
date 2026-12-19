"""Which loose scripts the game compiles (RC8-67; ROADMAP-3 item 99.3, owner ruling 2026-12-08).

At start-up RC9's `ScriptStore` compiles only the scripts under `data/scripts/plugins` and `data/scripts/world`, each mod's
`modPlugin` and the scripts the spec loaders register (weapon, hull mod, system and mission scripts). Any other loose file is
compiled only when something names it, and a loose script shadowed by a jar class of the same name is never compiled (live,
BF993-0985a-20261208; javap of `ScriptStore`, 2026-12-08). A check whose harm is "Janino refuses this file" therefore applies
only to a script the game compiles.

The answer errs toward "compiled": a script any other file of the mod names (by its simple name in a Java source, by its
qualified name in a data file or `mod_info.json`, or by its name in a jar class) counts as referenced, even when the naming
file is itself never compiled. Only a script nothing names is `unreferenced`.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from .scan_classfile import _iter_jar_class_files, mod_jar_class_names

JAR_SHADOWED = "jar-shadowed"
STARTUP = "startup"
REFERENCED = "referenced"
UNREFERENCED = "unreferenced"

_STARTUP_FOLDERS = (("data", "scripts", "plugins"), ("data", "scripts", "world"))
# Text files a spec loader or the mod's own settings can name a script in. Binary art and sound are skipped.
_DATA_TEXT_SUFFIXES = {".csv", ".json", ".wpn", ".proj", ".system", ".ship", ".skin", ".variant", ".skill", ".faction", ".txt", ".ini"}
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)


class LooseScriptCompileSet:
    """Answers `state(source, text)` for one mod; reads the mod's other files once, and its jars only when needed."""

    def __init__(self, root: Path, jar_classes: set[str] | None = None,
                 dependency_classes: Callable[[], Iterable[str]] | None = None) -> None:
        """`jar_classes`: the qualified names the scan already read from the mod's own jars (None reads them here).
        `dependency_classes`: called once, on the first question, for the declared dependencies' jar classes; every
        enabled mod's jars share one class loader (RC8-68), so those shadow a loose script too."""
        self._root = root
        self._own_classes = set(jar_classes) if jar_classes is not None else None
        self._dependency_classes = dependency_classes
        self._jar_classes: set[str] | None = None
        self._data_text: str | None = None
        self._java_texts: dict[Path, str] | None = None
        self._jar_bytes: list[bytes] | None = None

    def state(self, source: Path, text: str) -> str:
        """JAR_SHADOWED, STARTUP, REFERENCED or UNREFERENCED for a loose script under data/ (`text` is its source)."""
        relative = source.relative_to(self._root)
        package = _PACKAGE.search(text)
        qualified = f"{package.group(1)}.{source.stem}" if package else ".".join(relative.with_suffix("").parts)
        if qualified in self._jar_class_names():
            return JAR_SHADOWED
        if any(relative.parts[:len(folder)] == folder for folder in _STARTUP_FOLDERS):
            return STARTUP
        # mission_list.csv names the folder, not the class, and the mission loader compiles its MissionDefinition.
        if relative.parts[:2] == ("data", "missions") and source.name == "MissionDefinition.java":
            return STARTUP
        if self._named_elsewhere(source, qualified):
            return REFERENCED
        return UNREFERENCED

    def _jar_class_names(self) -> set[str]:
        if self._jar_classes is None:
            own = self._own_classes if self._own_classes is not None else mod_jar_class_names(self._root)
            extra = set(self._dependency_classes()) if self._dependency_classes is not None else set()
            self._jar_classes = own | extra
        return self._jar_classes

    def _named_elsewhere(self, source: Path, qualified: str) -> bool:
        # The simple name counts in data files too: rules.csv names a rule command by it and the game finds the class through
        # ruleCommandPackages (review 2026-12-08). Matching it anywhere errs toward "compiled", as intended.
        simple = re.compile(r"\b" + re.escape(source.stem) + r"\b")
        if simple.search(self._all_data_text()):
            return True
        if any(simple.search(other) for path, other in self._all_java_texts().items() if path != source):
            return True
        needles = (qualified.encode("utf-8"), qualified.replace(".", "/").encode("utf-8"))
        return any(needle in data for data in self._all_jar_class_bytes() for needle in needles)

    def _all_jar_class_bytes(self) -> list[bytes]:
        if self._jar_bytes is None:
            self._jar_bytes = [data for _jar, _member, data in _iter_jar_class_files(self._root)]
        return self._jar_bytes

    def _all_data_text(self) -> str:
        if self._data_text is None:
            parts: list[str] = []
            candidates = [self._root / "mod_info.json"]
            data = self._root / "data"
            if data.is_dir():
                candidates += [path for path in data.rglob("*") if path.suffix.lower() in _DATA_TEXT_SUFFIXES]
            for path in candidates:
                try:
                    parts.append(path.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    continue
            self._data_text = "\n".join(parts)
        return self._data_text

    def _all_java_texts(self) -> dict[Path, str]:
        if self._java_texts is None:
            texts: dict[Path, str] = {}
            for path in self._root.rglob("*.java"):
                if "disabled_files" in path.relative_to(self._root).parts:
                    continue
                try:
                    texts[path] = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
            self._java_texts = texts
        return self._java_texts
