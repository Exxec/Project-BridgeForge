"""Sound files the game cannot play (ROADMAP-3 93.31).

The game decodes `.ogg` as Vorbis only. Bultach Coalition 1.1.7's `melta_fire.ogg` was FLAC in an Ogg container: "This Ogg bitstream does
not contain Vorbis audio data". All 834 of 0.98.5a-RC10's own files are Vorbis, and so are 2,950 of the 2,951 in Done/ (2026-12-24);
the other is empty.
"""
from __future__ import annotations

from pathlib import Path

from ..models import ScanResult
from .scan_common import _relative

_HEAD = 27 + 255 + 8  # an Ogg page header, its longest segment table and the first packet's name
_CODECS = {b"OpusHead": "Opus", b"Speex   ": "Speex", b"\x7fFLAC\x01\x00": "FLAC"}


def ogg_problem(head: bytes) -> str | None:
    """What keeps a file starting with `head` from being Ogg Vorbis, or None."""
    if not head:
        return "empty"
    if head[:4] != b"OggS" or len(head) < 28:
        return "not an Ogg file"
    first = 27 + head[26]
    packet = head[first:first + 8]
    if packet[:7] == b"\x01vorbis":
        return None
    codec = next((name for mark, name in _CODECS.items() if packet[:5] == mark[:5]), None)
    return f"{codec} audio in an Ogg container" if codec else "an Ogg file with no Vorbis audio in it"


def _scan_sound_files(root: Path, result: ScanResult) -> None:
    for path in sorted(p for p in root.rglob("*") if p.suffix.lower() == ".ogg" and p.is_file()):
        try:
            with path.open("rb") as handle:
                problem = ogg_problem(handle.read(_HEAD))
        except OSError as exc:
            problem = f"unreadable ({exc})"
        if problem:
            result.add(
                id="sound-file-not-vorbis", category="assets", severity="medium", classification="REVIEW", confidence="DETERMINISTIC",
                explanation="The game plays .ogg files as Vorbis only, and this one is not. A sound that names it cannot play. Check whether "
                            "anything uses it; if so, convert it (`ffmpeg -i in.ogg -c:a libvorbis out.ogg`) or take the file from another copy of the mod.",
                file=_relative(root, path), evidence=[problem])
