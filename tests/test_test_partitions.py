"""B5 partition completeness, stale-marker refusal and timing failure semantics."""
from __future__ import annotations

import ast
import io
import unittest
from pathlib import Path

from tests.run_partitioned import TimedResult, flatten, select


TESTS = Path(__file__).resolve().parent


def _imported_test_classes(source: str, classes: dict[str, set[str]]) -> list[str]:
    """Test classes a module imports by name: discovery finds their tests there too and runs them again."""
    return [f"{node.module}.{name.name}" for node in ast.parse(source).body if isinstance(node, ast.ImportFrom)
            for name in node.names if name.name in classes.get(node.module or "", ())]


class ImportedTestClassTests(unittest.TestCase):
    def test_no_module_imports_a_class_that_holds_tests(self):
        sources = {f"tests.{path.stem}": path.read_text(encoding="utf-8-sig") for path in sorted(TESTS.glob("test_*.py"))}
        classes = {module: {c.name for c in ast.parse(source).body if isinstance(c, ast.ClassDef) and c.bases  # a plain helper class is not collected
                            and any(isinstance(f, ast.FunctionDef) and f.name.startswith("test") for f in c.body)}
                   for module, source in sources.items()}
        found = {module: names for module, source in sources.items() if (names := _imported_test_classes(source, classes))}
        self.assertEqual({}, found, "use `from tests import test_x` and `test_x.SomeTests()`: a class imported by name runs twice, and by two modules stops the shards")

    def test_the_pattern_is_recognised(self):
        classes = {"tests.test_a": {"ATests"}}
        self.assertEqual(["tests.test_a.ATests"], _imported_test_classes("from tests.test_a import ATests, helper", classes))
        self.assertEqual([], _imported_test_classes("from tests.test_a import helper\nfrom tests import test_a", classes))


class PartitionTests(unittest.TestCase):
    def test_partitions_are_disjoint_complete_and_preserve_order(self):
        cases = [unittest.TestCase('runTest'), PartitionTests('test_new_cases_default_to_fast')]
        slow = {cases[1].id()}
        fast_cases = select(cases, slow, 'fast')
        slow_cases = select(cases, slow, 'slow')
        self.assertEqual(fast_cases, cases[:1])
        self.assertEqual(slow_cases, cases[1:])
        self.assertEqual(select(cases, slow, 'all'), cases)
        self.assertFalse({c.id() for c in fast_cases} & {c.id() for c in slow_cases})
        self.assertEqual(set(cases), set(fast_cases + slow_cases))

    def test_new_cases_default_to_fast(self):
        case = unittest.TestCase('runTest')
        self.assertEqual(select([case], set(), 'fast'), [case])
        self.assertEqual(select([case], set(), 'slow'), [])

    def test_stale_markers_and_duplicate_ids_are_errors(self):
        case = unittest.TestCase('runTest')
        with self.assertRaisesRegex(ValueError, 'Unknown slow-test IDs'):
            select([case], {'removed.test'}, 'fast')
        with self.assertRaisesRegex(ValueError, 'Duplicate.*runTest'):
            select([case, case], set(), 'all')

    def test_nested_suites_flatten_without_dropping_cases(self):
        case = unittest.TestCase('runTest')
        self.assertEqual(list(flatten(unittest.TestSuite([unittest.TestSuite([case])]))), [case])

    def test_timing_keeps_failure_and_skip_outcomes(self):
        class Outcomes(unittest.TestCase):
            def test_failure(self):
                self.fail('expected fixture failure')

            @unittest.skip('expected fixture skip')
            def test_skip(self):
                pass
        cases = list(flatten(unittest.defaultTestLoader.loadTestsFromTestCase(Outcomes)))
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=TimedResult).run(unittest.TestSuite(cases))
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(result.testsRun, 2)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(set(result.seconds), {case.id() for case in cases})
        self.assertTrue(all(seconds >= 0 for seconds in result.seconds.values()))
