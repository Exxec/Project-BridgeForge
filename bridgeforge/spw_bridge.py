from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, TypeGuard

"""SPW performance bridge (roadmap P6).

File-level only, by design (`docs/REVIVAL_ASSURANCE_PLAN.md` principle 4): this module never
imports anything from the Starsector Performance Workbench (SPW) repository. It only reads SPW's
own JSON/log artifacts, exactly as any other consumer of those files would.

SPW's `performance-report.json` is `spw-performance-1` (`spw/interchange.py`): per mod, how many execution samples were
attributed to it. That is a count, kept as a count here: a share of the CPU cannot be worked out from it, because samples that
belong to no mod are not in the file (ROADMAP-3 107.3). Reports written before that schema existed are still read by key:
`ingest_spw_report` recognizes a handful of plausible spellings for "per-mod entries", "CPU share", "top scripts" and "startup
time", and reports whatever it can't find as an explicit limitation rather than guessing or raising.
"""

SPW_PERFORMANCE_SCHEMA = "spw-performance-1"
SAMPLES_METRIC, SAMPLES_UNIT = "attributed_execution_samples", "samples"

# Per-mod list may be spelled any of these at the top level.
_MOD_LIST_KEYS = ("mods", "per_mod", "attribution", "mod_attribution")
# Within one per-mod entry, the mod identifier.
_MOD_ID_KEYS = ("mod_id", "id", "mod", "owner")
# Within one per-mod entry, its CPU share (0..1 or a percentage; both are passed through as-is,
# with whichever key matched recorded so a reader can tell them apart).
_CPU_SHARE_KEYS = ("cpu_share", "cpu_fraction", "cpu_percent", "cpu_pct")
_CPU_FRACTION_KEYS = ("cpu_share", "cpu_fraction")  # 0..1, the unit of the gate's `cpu_share` limits; the others are percentages
# Within one per-mod entry, its heaviest every-frame scripts.
_TOP_SCRIPTS_KEYS = ("top_scripts", "hot_scripts", "heaviest_scripts", "scripts")
# Startup time, either a flat number at the top level or a per-mod breakdown.
_STARTUP_TOP_KEYS = ("startup_ms", "startup_time_ms", "startup")
_STARTUP_PER_MOD_KEYS = ("per_mod", "by_mod", "per_mod_ms")


class SpwBridgeError(ValueError):
    """Raised when an SPW report or a log path cannot be read at all."""


def _first_present(data: dict, keys: tuple[str, ...]):
    for key in keys:
        if key in data:
            return key, data[key]
    return None, None


def _is_number(value: object) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _normalize_samples_entry(entry: dict) -> dict[str, Any]:
    """One mod of a `spw-performance-1` report. `attributed_samples` stays None where SPW could not tell: never 0."""
    samples = entry.get("attributed_samples")
    confidence = entry.get("attribution_confidence")
    limitations = [str(entry["limitation"])] if entry.get("limitation") else []
    if samples is None and confidence != "UNKNOWN":
        limitations.append("no sample was attributed to this mod alone; SPW does not say which mods share the samples of a class")
    return {"mod_id": entry.get("mod_id"), "attributed_samples": samples if _is_number(samples) else None,
            "malformed": samples is not None and not _is_number(samples),
            "attribution_confidence": confidence, "cpu_share": None, "cpu_share_key": None, "top_scripts": [],
            "limitations": limitations}


def _normalize_mod_entry(entry: dict) -> dict[str, Any]:
    _id_key, mod_id = _first_present(entry, _MOD_ID_KEYS)
    cpu_key, cpu_value = _first_present(entry, _CPU_SHARE_KEYS)
    scripts_key, scripts_value = _first_present(entry, _TOP_SCRIPTS_KEYS)
    limitations: list[str] = []
    if mod_id is None:
        limitations.append("no recognized mod-identifier key on this entry")
    if cpu_key is None:
        limitations.append("no recognized CPU-share key on this entry")
    scripts: list[dict[str, Any]] = []
    if isinstance(scripts_value, list):
        for script in scripts_value:
            if isinstance(script, dict):
                scripts.append(script)
            elif isinstance(script, str):
                scripts.append({"name": script})
    elif scripts_key is not None:
        limitations.append(f"'{scripts_key}' was present but not a list")
    return {
        "mod_id": mod_id,
        "cpu_share": cpu_value,
        "cpu_share_key": cpu_key,
        "top_scripts": scripts,
        "limitations": limitations,
    }


def _normalize_startup(data: dict) -> dict[str, Any]:
    top_key, top_value = _first_present(data, _STARTUP_TOP_KEYS)
    per_mod: dict[str, Any] = {}
    limitations: list[str] = []
    if isinstance(top_value, dict):
        _pm_key, pm_value = _first_present(top_value, _STARTUP_PER_MOD_KEYS)
        if isinstance(pm_value, dict):
            per_mod = pm_value
        total = top_value.get("total_ms")
    elif isinstance(top_value, (int, float)):
        total = top_value
    else:
        total = None
        if top_key is None:
            limitations.append("no recognized startup-time key at the report's top level")
    return {"total_ms": total, "per_mod_ms": per_mod, "limitations": limitations}


def ingest_spw_report(path: Path) -> dict[str, Any]:
    """Read SPW's `performance-report.json` and normalize it into per-mod CPU share, top scripts
    and startup time. Never writes, never imports SPW code -- see the module docstring."""
    report_path = Path(path).expanduser().resolve()
    if not report_path.is_file():
        raise SpwBridgeError(f"{report_path} is not an existing file.")
    try:
        raw = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpwBridgeError(f"{report_path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise SpwBridgeError(f"{report_path} did not parse to a JSON object.")

    limitations: list[str] = []
    counts_samples = raw.get("schema_version") == SPW_PERFORMANCE_SCHEMA
    normalize = _normalize_samples_entry if counts_samples else _normalize_mod_entry
    list_key, mod_list = _first_present(raw, _MOD_LIST_KEYS)
    per_mod: list[dict[str, Any]] = []
    if isinstance(mod_list, list):
        for entry in mod_list:
            if isinstance(entry, dict):
                per_mod.append(normalize(entry))
    elif list_key is not None:
        limitations.append(f"'{list_key}' was present but not a list")
    else:
        limitations.append("no recognized per-mod list key at the report's top level")

    startup = _normalize_startup(raw)
    limitations.extend(startup.pop("limitations"))
    if counts_samples:
        limitations.extend(str(item) for item in raw.get("limitations") or [])
        if raw.get("startup_limitation"):
            limitations.append(f"startup: {raw['startup_limitation']}")

    return {
        "schema_version": 1,
        "mode": "READ_ONLY_SPW_REPORT",
        "source": str(report_path),
        "report_schema_version": raw.get("schema_version"),
        "metric": raw.get("metric"),
        "unit": raw.get("unit"),
        "total_attributed_samples": raw.get("total_attributed_samples"),
        "per_mod": per_mod,
        "startup": startup,
        "limitations": limitations,
    }


# --- log spam (P6) -----------------------------------------------------------------------------

_LOG_LINE_RE = re.compile(r"^(?P<millis>\d+)\s+\[(?P<thread>[^\]]*)\]\s+(?P<level>\S+)\s+(?P<logger>\S+)\s+-\s+(?P<message>.*)$")
# Strip an object's identity-hash / memory address suffix so genuinely repeated log statements
# still group together, e.g. "...advance called with null engine@1a2b3c4" style noise.
_ADDRESS_SUFFIX_RE = re.compile(r"@[0-9a-fA-F]{4,}")


def _normalize_message(message: str) -> str:
    return _ADDRESS_SUFFIX_RE.sub("@*", message).strip()


def log_spam(log_path: Path, mod_prefixes: list[str], *, min_repeats: int = 5) -> dict[str, Any]:
    """Count repeated identical (post-normalization) log lines per mod prefix.

    Real motivation (`docs/REVIVAL_ASSURANCE_PLAN.md` P6): Arkgneisis's
    `loa_awacs_order_manager ... advance called with null engine` logs every frame. A line whose
    logger or message has one of `mod_prefixes` at the start of a word and repeats at least `min_repeats` times is
    reported as spam, grouped by that prefix and sorted by count, descending. The total counts a line once, however many prefixes it has.
    """
    path = Path(log_path).expanduser().resolve()
    if not path.is_file():
        raise SpwBridgeError(f"{path} is not an existing file.")
    prefixes = list(mod_prefixes or [])
    starts = {prefix: re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(prefix)}") for prefix in prefixes}
    counts: dict[str, dict[str, dict[str, Any]]] = {prefix: {} for prefix in prefixes}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line_no, raw in enumerate(lines, start=1):
        match = _LOG_LINE_RE.match(raw)
        message = match.group("message") if match else raw
        logger = match.group("logger") if match else ""
        haystack = f"{logger} {message}"
        for prefix in prefixes:
            if not starts[prefix].search(haystack):
                continue
            key = _normalize_message(message)
            bucket = counts[prefix].setdefault(key, {"count": 0, "first_line": line_no, "lines": []})
            bucket["count"] += 1
            bucket["last_line"] = line_no
            bucket["lines"].append(line_no)

    by_prefix: dict[str, list[dict[str, Any]]] = {}
    spam_lines: set[int] = set()
    for prefix, messages in counts.items():
        entries = [
            {"message": message, "count": info["count"], "first_line": info["first_line"], "last_line": info.get("last_line", info["first_line"])}
            for message, info in messages.items()
            if info["count"] >= min_repeats
        ]
        entries.sort(key=lambda e: e["count"], reverse=True)
        by_prefix[prefix] = entries
        spam_lines.update(line_no for info in messages.values() if info["count"] >= min_repeats for line_no in info["lines"])

    return {
        "schema_version": 1,
        "mode": "READ_ONLY_LOG_SPAM",
        "log": str(path),
        "mod_prefixes": prefixes,
        "min_repeats": min_repeats,
        "lines_read": len(lines),
        "by_prefix": by_prefix,
        "total_spam_lines": len(spam_lines),
    }


# --- performance gate (P6) ----------------------------------------------------------------------


NOT_MEASURED = "NOT_MEASURED"
_RANK = {"PASS": 0, "WARN": 1, NOT_MEASURED: 2, "FAIL": 3}


def report_metrics(report: dict[str, Any]) -> tuple[dict[str, float], dict[str, str], dict[str, float]]:
    """({metric: value}, {metric: why it was not measured, or not measured whole}, {metric: the most it can be}) of an ingested
    SPW report.

    `attributed_samples` and `cpu_share` are the largest of any one mod. A mod whose samples SPW could not tell apart may hold
    more than the largest known, so the metric is then in both: `perf_gate` can still fail it, and cannot pass it. The report's
    total also counts samples it names no mod for: the game's own, and those of a class several mods carry. All of them could be
    the largest mod's, which is the most the metric can be."""
    values: dict[str, float] = {}
    missing: dict[str, str] = {}
    at_most: dict[str, float] = {}
    mods = report.get("per_mod") or []
    if report.get("report_schema_version") == SPW_PERFORMANCE_SCHEMA:
        missing["cpu_share"] = "the report counts samples; a share of the CPU cannot be worked out from them"
        if (report.get("metric"), report.get("unit")) != (SAMPLES_METRIC, SAMPLES_UNIT):
            missing["attributed_samples"] = f"the report measures {report.get('metric')} in {report.get('unit')}, not {SAMPLES_METRIC} in {SAMPLES_UNIT}"
        else:
            known = [m["attributed_samples"] for m in mods if _is_number(m.get("attributed_samples"))]
            unknown = [str(m.get("mod_id")) for m in mods if not _is_number(m.get("attributed_samples"))
                       and (m.get("attribution_confidence") in (None, "UNKNOWN") or m.get("malformed"))]
            total = report.get("total_attributed_samples")
            if known:
                values["attributed_samples"] = max(known)
                if _is_number(total) and total >= sum(known):
                    at_most["attributed_samples"] = max(known) + total - sum(known)
                else:
                    missing["attributed_samples"] = "the report's total is missing or less than its mods' samples"
            if unknown:
                missing["attributed_samples"] = f"samples unknown for {', '.join(unknown[:5])}{' ...' if len(unknown) > 5 else ''}"
            elif not known and "attributed_samples" not in missing:
                missing["attributed_samples"] = "no sample was attributed to any mod"
    else:
        missing["attributed_samples"] = "the report does not count samples"
        shares = [m["cpu_share"] for m in mods if m.get("cpu_share_key") in _CPU_FRACTION_KEYS and _is_number(m.get("cpu_share"))]
        if shares:
            values["cpu_share"] = max(shares)
        if len(shares) < len(mods) or not mods:
            percent = sorted({str(m["cpu_share_key"]) for m in mods if m.get("cpu_share_key") and m["cpu_share_key"] not in _CPU_FRACTION_KEYS})
            missing["cpu_share"] = (f"given as {', '.join(percent)}, not as a fraction" if percent
                                    else f"{len(mods) - len(shares)} of {len(mods)} mods have no CPU share")
    startup_ms = (report.get("startup") or {}).get("total_ms")
    if _is_number(startup_ms):
        values["startup_ms"] = startup_ms
    else:
        missing["startup_ms"] = "the report has no start-up time"
    return values, missing, at_most


def _check(metric: str, value: float | None, bounds: object, reason: str | None, at_most: float | None) -> dict[str, Any]:
    """One limit against one metric. `reason` says why the value is missing or covers only a part; `at_most` is the most it can be."""
    limits = bounds if isinstance(bounds, dict) else {}
    unusable = sorted(str(name) for name, limit in limits.items() if name not in ("warn", "fail") or not _is_number(limit))
    warn_at, fail_at = (limit if _is_number(limit := limits.get(name)) else None for name in ("warn", "fail"))
    highest = value if at_most is None else at_most
    if unusable or not limits:
        result, reason = NOT_MEASURED, f"the thresholds file gives it no usable limit ({', '.join(unusable) or 'nothing'}); it takes numbers named warn and fail"
    elif value is not None and fail_at is not None and value >= fail_at:
        result = "FAIL"  # also for a part: the whole can only be larger
    elif value is None or reason:
        result, reason = NOT_MEASURED, reason or "not in the reports given"
    elif highest is not None and any(limit is not None and value < limit <= highest for limit in (warn_at, fail_at)):
        result, reason = NOT_MEASURED, f"it is between {value:g} and {highest:g}: the rest of the samples belong to no single mod in the report"
    else:
        result = "WARN" if warn_at is not None and value >= warn_at else "PASS"
    return {"metric": metric, "value": value, "warn_at": warn_at, "fail_at": fail_at, "result": result, "reason": reason}


def perf_gate(summary: dict[str, Any], thresholds: dict[str, Any] | None,
              not_measured: dict[str, str] | None = None, at_most: dict[str, float] | None = None) -> dict[str, Any]:
    """PASS / WARN / NOT_MEASURED / FAIL a performance summary against owner-set thresholds.

    `summary` carries flat numeric metrics (e.g. `attributed_samples`, `startup_ms`, `spam_count`). `thresholds` maps a metric
    name to `{"warn": x, "fail": y}` (either bound optional); every metric it names is required, so one that is missing is
    NOT_MEASURED and the gate does not pass. `not_measured` says why, or that a value covers only a part, and `at_most` how large it can be
    (`report_metrics`): a limit between the two is NOT_MEASURED. A limit that is no number, or under another name, passes nothing.
    A measured FAIL outranks NOT_MEASURED, and `checks` lists both. No thresholds (`None` or `{}`) means **report-only**: every
    metric is reported but nothing ever fails or warns, matching the roadmap's "defaults to report-only" requirement.
    """
    measured = {metric: value for metric, value in summary.items() if _is_number(value)}
    reasons = not_measured or {}
    if not thresholds:
        checks: list[dict[str, Any]] = [{"metric": metric, "value": value, "warn_at": None, "fail_at": None, "result": "REPORT_ONLY", "reason": reasons.get(metric)}
                  for metric, value in measured.items()]
        status = "REPORT_ONLY"
    else:
        checks = [_check(metric, measured.get(metric), bounds, reasons.get(metric), (at_most or {}).get(metric)) for metric, bounds in thresholds.items()]
        checks += [{"metric": metric, "value": value, "warn_at": None, "fail_at": None, "result": "REPORT_ONLY", "reason": reasons.get(metric)}
                   for metric, value in measured.items() if metric not in thresholds]
        status = max((str(check["result"]) for check in checks if check["result"] in _RANK), key=_RANK.__getitem__)
    return {
        "schema_version": 2,
        "mode": "READ_ONLY_PERF_GATE",
        "report_only": not thresholds,
        "status": status,
        "checks": checks,
        "not_measured": {metric: reason for metric, reason in reasons.items() if metric not in measured},
    }
