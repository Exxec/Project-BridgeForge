"""ROADMAP-3 93.16: an agent is told when the source it edits is compiled into a jar, and which fields the fix may move."""
from __future__ import annotations

import json
import unittest
import zipfile
from pathlib import Path

from bridgeforge.bytecode.src_to_jar import moved_state_fields
from bridgeforge.jar_backed import jars_of_sources, movable_fields, packet_lines
from bridgeforge.revive import build_packets, render_packet
from tests.support import resolved_temp_dir
from tests.support import write_text as _write
from tests.test_atlas import class_bytes

STATE = {"id": "hullmod-instance-state", "classification": "REVIEW", "severity": "medium", "confidence": "HEURISTIC", "explanation": "e"}


def _mod(working: Path) -> None:
    _write(working / "mod_info.json", json.dumps({"id": "m", "name": "M", "version": "1", "jars": ["jars/m.jar"]}))
    (working / "jars").mkdir(parents=True)
    with zipfile.ZipFile(working / "jars/m.jar", "w") as jar:
        jar.writestr("data/hullmods/Arm.class", class_bytes("data/hullmods/Arm"))
    _write(working / "src/data/hullmods/Arm.java", "package data.hullmods;\npublic class Arm { float turn; }\n")
    _write(working / "data/hullmods/Loose.java", "package data.hullmods;\npublic class Loose { float turn; }\n")


class JarBackedTests(unittest.TestCase):
    def test_only_a_source_whose_class_a_jar_holds_is_named(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root)
            found = jars_of_sources(root, ["src/data/hullmods/Arm.java", "data/hullmods/Loose.java", "data/x.csv", "gone.java"])
        self.assertEqual(found, {"src/data/hullmods/Arm.java": ["jars/m.jar"]})

    def test_every_declared_jar_that_holds_the_class_and_no_other(self) -> None:
        with resolved_temp_dir() as root:
            _mod(root)
            for name in ("b", "undeclared"):
                (root / f"jars/{name}.jar").write_bytes((root / "jars/m.jar").read_bytes())
            _write(root / "mod_info.json", json.dumps({"id": "m", "jars": ["jars/m.jar", "jars/b.jar"]}))
            self.assertEqual(jars_of_sources(root, ["src/data/hullmods/Arm.java"]), {"src/data/hullmods/Arm.java": ["jars/m.jar", "jars/b.jar"]})
            _write(root / "mod_info.json", json.dumps({"id": "m"}))
            self.assertEqual(jars_of_sources(root, ["src/data/hullmods/Arm.java"]), {})

    def test_the_packet_says_what_may_move_and_the_rebuild_allows_the_same(self) -> None:
        with resolved_temp_dir() as root:
            working = root / "working"
            _mod(working)
            findings = [{**STATE, "file": "src/data/hullmods/Arm.java", "evidence": ["field:turn", "field:aim"]},
                        {**STATE, "id": "a-first-finding", "file": "src/data/hullmods/Arm.java", "evidence": ["line:2", "field:notThis"]},
                        {**STATE, "file": "data/hullmods/Loose.java", "evidence": ["field:turn"]}]
            packets = {p["file"]: p for p in build_packets(root, findings, [{"finding": "hullmod-instance-state", "state": "FIXER_REFUSED", "reason": "r"}], vanilla_core=None)}
            backed, loose = packets["src/data/hullmods/Arm.java"], packets["data/hullmods/Loose.java"]
            text = render_packet(backed)
            for packet in packets.values():
                _write(root / "reports/escalations" / f"{packet['id']}.json", json.dumps(packet))
            allowed = moved_state_fields(root)
        self.assertIn("`src/data/hullmods/Arm.java` is compiled into `jars/m.jar`", text)
        self.assertIn("The fix may move these fields and no others: `aim`, `turn`.", text)
        self.assertIn("`readResolve`", text)
        self.assertNotIn("compiled into a jar", render_packet(loose))
        self.assertEqual((movable_fields(backed), allowed), (["aim", "turn"], ["aim", "turn"]))

    def test_another_finding_moves_no_field(self) -> None:
        packet = {"findings": [{"id": "removed-api-call", "evidence": ["line:3"]}], "jar_sources": {"src/A.java": ["jars/m.jar"]}}
        self.assertIn("This fix moves or removes no field.", "\n".join(packet_lines(packet)))


if __name__ == "__main__":
    unittest.main()
