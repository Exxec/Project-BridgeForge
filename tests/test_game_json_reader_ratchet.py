"""A strict JSON read of a game file is named here or fails (ROADMAP-3 106.4, the JSON half of kind K7).

The game accepts `#` comments, trailing commas and single quotes, and many mods use them. Python's json module refuses such a file, and
the reader then says "unreadable" about a mod that runs. Mod files go through `mod_files.read_mod_info` or the scanner's
`_load_lenient_json_file`. The check is by function: one that calls json.load(s) and names a game file in its code. The functions below
do both for a reason, or read BridgeForge's own JSON beside a game file; the list may only shrink.
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import tests.support  # noqa: F401  the registry guard: this file names registry code
from bridgeforge.source_paths import python_sources

PACKAGE = Path(__file__).resolve().parent.parent / "bridgeforge"
GAME_FILE = re.compile(r"mod_info\.json|settings\.json|\.(ship|wpn|variant|skin|system|faction|proj|version)\b|_styles\.json|sounds\.json|planets\.json|data/(config|world|hulls|weapons|missions)")
# enabled_mods.json is not one: the launcher writes it, and always as strict JSON.
KNOWN = {
    "atlas/atlas_migrations.py:json_pairs": "a pairs file of ours, one of whose names is mod_info.json",
    "corpus/corpus.py:compare_corpus": "our baseline",
    "fixers/data.py:_approved_row": "our proposals",
    "fixtures.py:discover_compatibility_fixtures": "our expected results",
    "game_version.py:revival_build": "our revive report",
    "group_accept.py:_parity_entries": "our acceptances",
    "live/main_menu.py:_themed_button_fills": "enabled_mods.json, the launcher's own; settings.json is read as text",
    "probe/cmd_probe_group.py:_probe_install": "our plan",
    "recipe_trial.py:read_cohort": "our cohort file",
    "revenantlib_contract.py:_locate": "RevenantLib's own mod_info.json, which must be strict: other tools read it",
    "snapshot_restore.py:_status_check": "our state; mod copies in it are read leniently",
    "substitutes.py:_workspace_state": "our scan result",
    "substitution_proposals.py:run_cli": "our catalogue",
    "workspace_tools.py:declare_providers": "our packet",
}


def _code_strings(function: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    body = function.body[1:] if ast.get_docstring(function) else function.body
    return "\n".join(node.value for part in body for node in ast.walk(part) if isinstance(node, ast.Constant) and isinstance(node.value, str))


def strict_reads(source: str) -> list[str]:
    """The functions that call json.load(s), under whatever name, and name a game file."""
    tree = ast.parse(source)
    modules = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names if alias.name == "json"}
    names = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module == "json" for alias in node.names if alias.name in ("load", "loads")}

    def strict(call: ast.AST) -> bool:
        func = call.func if isinstance(call, ast.Call) else None
        return isinstance(func, ast.Name) and func.id in names or isinstance(func, ast.Attribute) and func.attr in ("load", "loads") and isinstance(func.value, ast.Name) and func.value.id in modules

    return [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any(strict(call) for call in ast.walk(node)) and GAME_FILE.search(_code_strings(node))]


class GameJsonReaderTests(unittest.TestCase):
    def test_a_strict_read_of_a_game_file_is_seen(self) -> None:
        for source, found in (('import json\ndef f(p):\n    return json.loads((p / "mod_info.json").read_text())', ["f"]), ('from json import load as l\ndef f(p):\n    l(open("a.ship"))', ["f"]),
                              ('import json as j\ndef f(p):\n    "reads mod_info.json"\n    return j.loads(p)', []), ('import json\ndef f(p):\n    return json.dumps("mod_info.json")', [])):
            with self.subTest(source):
                self.assertEqual(strict_reads(source), found)

    def test_no_new_one_and_no_name_that_is_gone(self) -> None:
        now = {f"{path.relative_to(PACKAGE).as_posix()}:{name}" for path in python_sources(PACKAGE) for name in strict_reads(path.read_text(encoding="utf-8"))}
        self.assertEqual(sorted(now - set(KNOWN)), [], "read a game file with mod_files.read_mod_info or scan_json._load_lenient_json_file; if it is a file of ours, name the function in KNOWN and say which")
        self.assertEqual(sorted(set(KNOWN) - now), [], "gone: take it out of KNOWN")


if __name__ == "__main__":
    unittest.main()
