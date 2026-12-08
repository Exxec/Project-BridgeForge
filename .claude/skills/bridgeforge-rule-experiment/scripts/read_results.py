"""Print a rule experiment's result lines from a smoke run's logs, and the run's Fatal dialog if there was one.

  python read_results.py RIG LOG_NAME PREFIX

Reads RIG/logs/LOG_NAME.stdout.log and .stderr.log (the game's log4j output) for lines containing PREFIX (for example
`BFDF2`), then LOG_NAME.windows.txt (the dialog text bf-test records; a Fatal never reaches the log). Also prints any
`Error`, `Exception` or `Fatal` lines near a PREFIX line, since a scratch plugin that throws shows there and not as a result.
Exit 0 when at least one PREFIX line and a DONE marker (`PREFIX DONE`) were found, 1 otherwise.
"""
from __future__ import annotations

import sys
from pathlib import Path

ALARM = ("Exception", "Error", "Fatal")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        raise SystemExit(__doc__)
    logs, name, prefix = Path(argv[0]) / "logs", argv[1], argv[2]
    found = done = False
    for suffix in ("stdout.log", "stderr.log"):
        path = logs / f"{name}.{suffix}"
        if not path.is_file():
            print(f"(missing {path})")
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for number, line in enumerate(lines, 1):
            if prefix in line:
                found = True
                done = done or f"{prefix} DONE" in line
                print(f"{suffix}:{number}: {line.strip()}")
            elif any(word in line for word in ALARM) and any(prefix in near for near in lines[max(0, number - 6):number + 5]):
                print(f"{suffix}:{number}: !! {line.strip()}")
    windows = logs / f"{name}.windows.txt"
    if windows.is_file() and windows.read_text(encoding="utf-8", errors="replace").strip():
        print(f"--- dialogs ({windows.name}) ---")
        print(windows.read_text(encoding="utf-8", errors="replace").strip())
    if not found:
        print(f"no {prefix} lines: the plugin did not run (check mod_info.json's modPlugin and the jar)")
    elif not done:
        print(f"no '{prefix} DONE' line: the plugin stopped part way (see the !! lines)")
    return 0 if found and done else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
