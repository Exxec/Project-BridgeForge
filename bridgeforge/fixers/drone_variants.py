"""Fixer: drone-system-variant-missing, only where the droneVariant is a wing id (ROADMAP-3 104.21)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from bridgeforge.scan.scan_drone_variants import FINDING, missing_drone_variants
from bridgeforge.scan.scanner import _parse_json

from bridgeforge.scan.scan_json_load import blank_comments
from .common import FileChange, FixerError, _decode, _encode


def _fix_drone_system_variant_missing(root: Path, options: dict) -> list[FileChange]:
    """Name the wing's own variant where a drone system names the wing. Any other missing variant is left for a person: nothing
    says which ship was meant."""
    if not options.get("vanilla_core"):
        raise FixerError(f"--vanilla-core is required for {FINDING}.")
    hits = missing_drone_variants(root, Path(options["vanilla_core"]).expanduser().resolve(), options.get("provider_roots"))
    changes = []
    for path, hit in hits.items():
        if not hit["wing_variant"]:
            continue
        raw = path.read_bytes()
        text, had_bom = _decode(raw)
        values = list(re.finditer(rf"""(["'])droneVariant\1\s*:\s*(["'])(?P<id>{re.escape(hit['variant'])})\2""", blank_comments(text)))
        if len(values) != 1:
            raise FixerError(f"{path}: {len(values)} droneVariant values; edit by hand.")
        start, end = values[0].span("id")
        after = text[:start] + hit["wing_variant"] + text[end:]
        try:
            expected, edited = {**_parse_json(text)[0], "droneVariant": hit["wing_variant"]}, _parse_json(after)[0]
        except json.JSONDecodeError as exc:
            raise FixerError(f"Edited {path} failed to re-parse: {exc}") from exc
        if edited != expected:
            raise FixerError(f"{path}: the edit would change more than droneVariant; edit by hand.")
        changes.append(FileChange(path=path, before=raw, after=_encode(after, had_bom)))
    if not changes:
        raise FixerError("No drone system names a wing instead of its variant.")
    return changes
