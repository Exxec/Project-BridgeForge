"""ROADMAP-3 105.1 ratchet: exception handlers that say nothing may only shrink, per module.

`silent` is a handler whose whole body is `pass`, `...`, `continue`, an empty return or one empty assignment (`rows = []`): whatever it skipped, nobody hears of it (the
pattern behind item 104). `broad` is a bare `except:`, `except Exception` or `except BaseException` that raises nothing on. A new one either counts what
it skipped (`corpus_coverage.Reason`, a `skipped` list) or says in a comment on the handler why nothing needs saying; a tool
directive (`# noqa`, `# type: ignore`, `# pragma: no cover`) is not a reason. `tests/silent_handlers_baseline.json` holds what was there on 2026-12-22; regenerate it with
`python -m tests.test_silent_handlers --write` only after converting handlers, never to admit new ones.
"""
from __future__ import annotations

import ast
import io
import json
import re
import sys
import tokenize
import unittest
from pathlib import Path

import tests.support  # noqa: F401  installs the registry guard when this module runs alone (96.5 C4)
from bridgeforge.source_paths import python_sources

PACKAGE = Path(__file__).resolve().parent.parent / "bridgeforge"
BASELINE = Path(__file__).resolve().parent / "silent_handlers_baseline.json"
DIRECTIVE = re.compile(r"noqa(:\s*[A-Z]+\d+([\s,]+[A-Z]+\d+)*)?|type:\s*ignore(\[[^\]]*\])?|pragma:\s*no (cover|branch)", re.I)
EMPTY_CALLS = {"dict", "frozenset", "list", "set", "tuple"}
BROAD = {"BaseException", "Exception"}


def _is_empty(value: ast.expr | None) -> bool:
    if value is None:
        return True
    if isinstance(value, ast.Constant):
        return not value.value
    if isinstance(value, (ast.List, ast.Set, ast.Tuple)):
        return all(_is_empty(item) for item in value.elts)
    if isinstance(value, ast.Dict):
        return not value.keys
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in EMPTY_CALLS and not value.args and not value.keywords


def _is_silent(handler: ast.ExceptHandler) -> bool:
    if len(handler.body) != 1:
        return False
    statement = handler.body[0]
    if isinstance(statement, ast.Expr):
        return isinstance(statement.value, ast.Constant) and statement.value.value is ...
    return isinstance(statement, (ast.Pass, ast.Continue)) or (isinstance(statement, (ast.Return, ast.Assign)) and _is_empty(statement.value))


def _is_broad(handler: ast.ExceptHandler) -> bool:
    if any(isinstance(node, ast.Raise) for statement in handler.body for node in ast.walk(statement)):
        return False
    caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(kind is None or (isinstance(kind, ast.Name) and kind.id in BROAD) for kind in caught)


def _reason_lines(text: str) -> set[int]:
    """Lines with a comment that says something beyond a tool directive."""
    comments = (token for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type == tokenize.COMMENT)
    return {token.start[0] for token in comments if re.search(r"\w", DIRECTIVE.sub("", token.string))}


def unexplained_handlers(text: str) -> dict[str, list[int]]:
    reasons = _reason_lines(text)
    found: dict[str, list[int]] = {"silent": [], "broad": []}
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.ExceptHandler):
            continue
        first = node.body[0]
        # The whole handler when it is one statement; otherwise the `except` line and any comment before the first statement.
        last = first.end_lineno if _is_silent(node) else max(node.lineno, first.lineno - 1)
        if reasons & set(range(node.lineno, last + 1)):
            continue
        if _is_silent(node):
            found["silent"].append(node.lineno)
        if _is_broad(node):
            found["broad"].append(node.lineno)
    return {kind: sorted(lines) for kind, lines in found.items() if lines}


def handlers_by_module() -> dict[str, dict[str, list[int]]]:
    found = {path.relative_to(PACKAGE).as_posix(): unexplained_handlers(path.read_text(encoding="utf-8")) for path in python_sources(PACKAGE)}
    return {module: row for module, row in found.items() if row}


def _baseline() -> dict[str, dict[str, int]]:
    return json.loads(BASELINE.read_text(encoding="utf-8"))["modules"]


class SilentHandlerRatchetTests(unittest.TestCase):
    def test_silent_and_broad_handlers_only_shrink(self) -> None:
        baseline = _baseline()
        grown = [f"{module}: {len(lines)} {kind} handler(s) at lines {lines}, baseline {baseline.get(module, {}).get(kind, 0)}"
                 for module, row in handlers_by_module().items() for kind, lines in row.items()
                 if len(lines) > baseline.get(module, {}).get(kind, 0)]
        self.assertEqual(grown, [], "count or report what the handler skipped, or give the reason in a comment on it; do not raise the baseline")

    def test_the_baseline_is_not_stale_after_conversions(self) -> None:
        """A converted handler must lower the baseline too, or the next silent one hides under the old number."""
        current = handlers_by_module()
        stale = [f"{module}: {kind} baseline {number}, now {len(current.get(module, {}).get(kind, []))}"
                 for module, row in _baseline().items() for kind, number in row.items()
                 if len(current.get(module, {}).get(kind, [])) < number]
        self.assertEqual(stale, [], "run `python -m tests.test_silent_handlers --write` to record the lower counts")

    def test_the_detector_on_each_form(self) -> None:
        attempt = "def f():\n  for x in y:\n    try:\n      g()\n"
        cases = {
            "    except OSError:\n      pass\n": {"silent": [5]},
            "    except OSError:\n      continue\n": {"silent": [5]},
            "    except OSError:\n      return\n": {"silent": [5]},
            "    except OSError:\n      return None\n": {"silent": [5]},
            "    except OSError:\n      return False\n": {"silent": [5]},
            "    except OSError:\n      return {}\n": {"silent": [5]},
            "    except OSError:\n      return set()\n": {"silent": [5]},
            "    except OSError:\n      return [], None\n": {"silent": [5]},
            "    except Exception:\n      pass\n": {"silent": [5], "broad": [5]},
            "    except:\n      h()\n": {"broad": [5]},
            "    except (OSError, Exception) as e:\n      h(e)\n": {"broad": [5]},
            "    except Exception:  # noqa: BLE001\n      pass\n": {"silent": [5], "broad": [5]},
            "    except Exception:  # noqa: BLE001 - a hint only\n      pass\n": {},
            "    except OSError:\n      pass  # already gone\n": {},
            "    except OSError:\n      # already gone\n      pass\n": {},
            "    except Exception as e:\n      h(e)  # about h, not about the breadth\n": {"broad": [5]},
            "    except OSError:\n      return ['unread']\n": {},
            "    except OSError:\n      ...\n": {"silent": [5]},
            "    except OSError:\n      rows = []\n": {"silent": [5]},
            "    except OSError:\n      rows = ['unread']\n": {},
            "    except Exception:  # noqa: BLE001 S110\n      pass\n": {"silent": [5], "broad": [5]},
            "    except Exception:  # pragma: no cover\n      pass\n": {"silent": [5], "broad": [5]},
            "    except OSError:  # type: ignore[misc]\n      pass\n": {"silent": [5]},
            "    except BaseException:\n      clean()\n      raise\n": {},
            "    except OSError:\n      skipped.append(x)\n      continue\n": {},
        }
        for handler, expected in cases.items():
            with self.subTest(handler=handler):
                self.assertEqual(unexplained_handlers(attempt + handler), expected)


if __name__ == "__main__":
    if "--write" in sys.argv:
        rows = {module: {kind: len(lines) for kind, lines in row.items()} for module, row in handlers_by_module().items()}
        BASELINE.write_text(json.dumps({"schema_version": 1, "modules": rows}, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print("wrote", BASELINE, {kind: sum(row.get(kind, 0) for row in rows.values()) for kind in ("silent", "broad")})
    else:
        unittest.main()
