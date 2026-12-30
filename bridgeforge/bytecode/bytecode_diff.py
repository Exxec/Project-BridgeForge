from __future__ import annotations
from typing import Any

from bridgeforge.bytecode.bytecode import inspect_bytecode


def _shape(reference: dict[str, Any]) -> tuple[object, object]:
    return reference.get("kind"), reference.get("opcode")


def _method_shape(method: list[dict[str, Any]], key: str) -> list[object]:
    return [item.get(key) for item in method]


def diff_bytecode(before_inputs: list, after_inputs: list) -> dict[str, Any]:
    """Compare normalized symbolic inventories; never compare raw class bytes."""
    before = inspect_bytecode(before_inputs)
    after = inspect_bytecode(after_inputs)
    old = {item["class_name"]: item for item in before["classes"]}
    new = {item["class_name"]: item for item in after["classes"]}
    changed: list[dict[str, Any]] = []
    for name in sorted(set(old) & set(new)):
        previous, current = old[name], new[name]
        old_refs, new_refs = previous["references"], current["references"]
        reference_changes = [
            {"index": index, "before": left, "after": right}
            for index, (left, right) in enumerate(zip(old_refs, new_refs)) if left != right
        ]
        if len(old_refs) != len(new_refs): reference_changes.append({"kind": "reference-count", "before": len(old_refs), "after": len(new_refs)})
        invariants = {
            "same_class_name": previous["class_name"] == current["class_name"],
            "same_class_file_version": previous["class_file_version"] == current["class_file_version"],
            "same_fields": previous["fields"] == current["fields"],
            "same_methods": previous["methods"] == current["methods"],
            "same_reference_shape": len(old_refs) == len(new_refs) and all(_shape(left) == _shape(right) for left, right in zip(old_refs, new_refs)),
            "same_instruction_counts": _method_shape(previous["methods"], "instruction_count") == _method_shape(current["methods"], "instruction_count"),
            "same_opcode_sequence": _method_shape(previous["methods"], "opcode_sequence") == _method_shape(current["methods"], "opcode_sequence"),
            "same_branch_counts": _method_shape(previous["methods"], "branch_count") == _method_shape(current["methods"], "branch_count"),
            "same_exception_tables": _method_shape(previous["methods"], "exception_table_count") == _method_shape(current["methods"], "exception_table_count"),
        }
        bodies = changed_methods(previous, current)["changed"]  # a string, a number or a case label: no reference and no opcode shows it (106.3 G11)
        if reference_changes or bodies or any(value is False for value in invariants.values()):
            changed.append({"class_name": name, "reference_changes": reference_changes, "changed_methods": bodies, "invariants": invariants})
    return {"schema_version": 1, "mode": "SEMANTIC_DIFF_ONLY", "added_classes": sorted(set(new) - set(old)), "removed_classes": sorted(set(old) - set(new)), "changed_classes": changed}


def changed_methods(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """Method-level verdict for one class present in two inspections (ROADMAP-3 82.9): methods keyed by (name, descriptor), compared by `body_digest`
    (opcodes plus every operand, switch targets and try ranges too; never line numbers). Bytecode decides here; a decompiled diff only explains."""
    old = {(m["name"], m["descriptor"]): m for m in before.get("method_details", [])}
    new = {(m["name"], m["descriptor"]): m for m in after.get("method_details", [])}
    as_row = lambda key: {"name": key[0], "descriptor": key[1]}
    return {"changed": [as_row(key) for key in sorted(set(old) & set(new)) if old[key].get("body_digest") != new[key].get("body_digest")],
            "added": [as_row(key) for key in sorted(set(new) - set(old))], "removed": [as_row(key) for key in sorted(set(old) - set(new))]}
