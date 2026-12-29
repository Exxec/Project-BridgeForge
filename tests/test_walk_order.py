"""A file system lists a folder in its own order: NTFS by name, ext4 by hash. A scan that takes that order gives another report on
another machine, and another answer where only the first find counts (CI on Ubuntu, 2026-12-29). ROADMAP-3 106.3."""
import ast
import unittest
from pathlib import Path

SCAN = Path(__file__).resolve().parent.parent / "bridgeforge" / "scan"
WALKS = {"rglob", "glob", "iterdir"}
ORDER_FREE = {"sorted", "set", "frozenset", "any", "all", "bool", "len", "sum", "min", "max"}


def unsorted_walks(source: str) -> list[ast.Call]:
    """The rglob, glob and iterdir calls whose order reaches the code around them."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def order_free(node: ast.AST) -> bool:
        while node in parents and not isinstance(node, ast.stmt):
            node = parents[node]
            if isinstance(node, ast.SetComp) or isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ORDER_FREE:
                return True
        return False

    return [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in WALKS and not order_free(node)]


class WalkOrderTests(unittest.TestCase):
    def test_what_counts_as_unsorted(self) -> None:
        for source, count in (("for p in root.rglob('*'): pass", 1), ("x = [p for p in root.iterdir()]", 1), ("x = list(root.glob('*'))", 1),
                              ("for p in sorted(root.rglob('*')): pass", 0), ("x = {p for p in root.iterdir()}", 0),
                              ("x = any(p for p in root.glob('*'))", 0), ("for p in sorted(a):\n    x = list(p.iterdir())", 1)):
            with self.subTest(source):
                self.assertEqual(len(unsorted_walks(source)), count)

    def test_the_scanner_sorts_every_walk(self) -> None:
        found = [f"{path.name}:{call.lineno}" for path in sorted(SCAN.glob("*.py")) for call in unsorted_walks(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [], "wrap the walk in sorted()")
