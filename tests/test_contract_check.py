"""ROADMAP-3 108.1: a pair that no longer fits is named with its first field, and a repository that cannot be fetched never passes."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from bridgeforge import contract_check as check
from bridgeforge.genome.contract import contract_files, contract_sha256, write_contract
from tests.support import resolved_temp_dir, write_text as _write

ALL_CONSUMERS = check.GENE_CONSUMERS
EXPORTER = '''import json, os
assert "GH_TOKEN" not in os.environ
def performance_export(analysis, inventory, hashes, level):
    owners = analysis["attribution"]["samples_by_owner"]
    return {"schema_version": "spw-performance-1", "mods": [
        {"mod_id": mod["id"], "attribution_confidence": "MIXED_STATIC_OWNER", "attributed_samples": owners.get(mod["id"])} for mod in inventory["mods"]]}
def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
'''
READER = '''import json, unittest
from pathlib import Path
class T(unittest.TestCase):
    def test_version(self):
        self.assertEqual(json.loads(Path("COPY/CONTRACT.json").read_text(encoding="utf-8"))["schema_version"], KNOWN)
'''


class ContractCheckTests(unittest.TestCase):
    def _check(self, *, exporter: str = EXPORTER, known: object = None, older: bool = False, missing: tuple[str, ...] = (), reader: str = READER) -> dict[tuple[str, str], dict]:
        consumers = {consumer.repo: consumer for consumer in ALL_CONSUMERS}

        def fetch(repo: str, folder: Path) -> str:
            if repo in missing:
                raise check.Inaccessible("could not read Username")
            _write(folder / "spw" / "__init__.py", "")
            _write(folder / "spw" / "interchange.py", exporter)
            copy = consumers[repo].copy
            digest = "0" * 64 if older else contract_sha256()
            if copy:
                write_contract(folder / copy)
                _write(folder / "tests" / "__init__.py", "")
                _write(folder / "tests" / "test_gene_contract.py", reader.replace("COPY", copy).replace("KNOWN", repr(known or self._version())))
                if older:
                    schema = folder / copy / "gene.schema.json"
                    schema.write_text(schema.read_text(encoding="utf-8").replace('"title"', '"heading"', 1), encoding="utf-8")
            _write(folder / check.PIN, digest + "\n")
            return "c" * 40

        with resolved_temp_dir() as root, mock.patch.dict(os.environ, {"GH_TOKEN": "secret"}):
            rows = check.check(fetch, "b" * 40, Path(root))
        self.rows = rows
        return {(row["contract"], row["repo"]): row for row in rows}

    @staticmethod
    def _version() -> int:
        import json
        return json.loads(contract_files()["CONTRACT.json"])["schema_version"]

    def test_pairs_that_fit_name_both_commits(self) -> None:
        rows = self._check()
        self.assertEqual({"OK"}, {row["outcome"] for row in rows.values()}, rows)
        self.assertEqual({("b" * 40, "c" * 40)}, {(row["bridgeforge_commit"], row["commit"]) for row in rows.values()})
        self.assertEqual(0, check.exit_code(self.rows))

    def test_an_exporter_that_changed_is_broken_at_its_first_field(self) -> None:
        breaks = {'"attributed_samples": owners': ('"samples": owners', "mods[busy_mod].attributed_samples: put in 120, read None"),
                  '"mod_id": mod': ('"name": mod', "mods[].mod_id: 'busy_mod'"),
                  "spw-performance-1": ("spw-performance-2", "schema_version: 'spw-performance-2'"),
                  'owners.get(mod["id"])': ('owners.get(mod["id"], 0)', "mods[quiet_mod].attributed_samples: put in None, read 0"),
                  "def performance_export": ("def export", "SPW's exporter failed: ImportError")}
        for old, (new, field) in breaks.items():
            with self.subTest(new), mock.patch.object(check, "GENE_CONSUMERS", ()):
                row = self._check(exporter=EXPORTER.replace(old, new))["spw-performance", check.SPW]
                self.assertEqual("BROKEN", row["outcome"])
                self.assertIn(field, row["detail"])
                self.assertEqual(1, check.exit_code(self.rows))

    def test_a_reader_of_an_older_contract_is_broken_and_the_first_difference_is_named(self) -> None:
        row = self._check(known=999, older=True)["bridgeforge-gene", "Exxec/SPW"]
        self.assertEqual("BROKEN", row["outcome"])
        self.assertIn("gene.schema.json /heading (removed)", row["detail"])
        self.assertIn("test_version", row["detail"])

    def test_an_older_pin_whose_reader_still_fits_passes_and_one_that_is_not_run_here_is_unchecked(self) -> None:
        rows = self._check(older=True)
        self.assertEqual("OK", rows["bridgeforge-gene", "Exxec/SPW"]["outcome"])
        self.assertEqual("NOT_RUN", rows["bridgeforge-gene", "Exxec/Project-Go"]["outcome"])
        self.assertEqual("NOT_RUN", rows["bridgeforge-gene", "Exxec/Project-Salvor"]["outcome"])
        self.assertEqual(2, check.exit_code(self.rows))
        self.assertNotIn("Exxec/Project-Go", check.unchecked_beyond(self.rows, ()))

    def test_a_project_whose_pin_is_gone_is_not_excused_as_an_older_one(self) -> None:
        current = {"gene.schema.json": b"{}"}
        go = next(consumer for consumer in check.GENE_CONSUMERS if consumer.repo == "Exxec/Project-Go")
        with resolved_temp_dir() as root:
            for pinned, excused in ((None, False), ("0" * 64, True)):
                if pinned:
                    _write(root / check.PIN, pinned)
                    if go.copy:
                        (root / go.copy).mkdir(parents=True)
                row = {"repo": go.repo, **check.gene_result(go, current, "1" * 64, root)}
                self.assertEqual("NOT_RUN", row["outcome"])
                self.assertEqual([] if excused else [go.repo], check.unchecked_beyond([row], ()))

    def test_a_reader_whose_tests_are_gone_does_not_pass(self) -> None:
        self.assertEqual("BROKEN", self._check(reader="import unittest\n")["bridgeforge-gene", "Exxec/SPW"]["outcome"])

    def test_a_reader_kept_below_src_is_found(self) -> None:
        reader = check.GeneConsumer("Exxec/Any", "copy", ("-m", "unittest", "tests.test_gene_contract"))
        with resolved_temp_dir() as root:
            _write(root / "src/reader_pkg/__init__.py", "ANSWER = 42\n")
            _write(root / "tests/__init__.py", "")
            _write(root / "tests/test_gene_contract.py", "import unittest\nfrom reader_pkg import ANSWER\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(ANSWER, 42)\n")
            self.assertEqual("OK", check.gene_result(reader, {"gene.schema.json": b"{}"}, "1" * 64, root)["outcome"])
            self.assertEqual({"PYTHONPATH": os.pathsep.join((str(root), str(root / "src")))}, check.import_path(root, root))
            self.assertEqual({}, check.import_path(root / "tests"))

    def test_a_repository_that_cannot_be_fetched_is_inaccessible_not_ok(self) -> None:
        rows = self._check(missing=("Exxec/RevenantLib",))
        row = rows["bridgeforge-gene", "Exxec/RevenantLib"]
        self.assertEqual(("INACCESSIBLE", None), (row["outcome"], row["commit"]))
        self.assertEqual(2, check.exit_code(self.rows))
        self.assertIn("not fetched", check.render(self.rows))


if __name__ == "__main__":
    unittest.main()
