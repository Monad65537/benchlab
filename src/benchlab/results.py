"""Summarize, serialize, validate, and compare benchmark results."""

import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from statistics import mean, median, pstdev
from tempfile import NamedTemporaryFile
from typing import Any

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Statistics:
    min: int
    max: int
    mean: int | float
    median: int | float
    stdev: float
    p95: int


@dataclass(frozen=True)
class Measurement:
    samples_ns: list[int]
    statistics_ns: Statistics


@dataclass(frozen=True)
class Run:
    python_version: str
    platform: str
    timestamp: str
    warmup: int
    repeat: int
    benchmarks: dict[str, Measurement]
    schema_version: int = SCHEMA_VERSION


def validate_counts(warmup: int, repeat: int) -> None:
    if type(warmup) is not int or warmup < 0:
        raise ValueError("warmup must be a nonnegative integer")
    if type(repeat) is not int or repeat < 1:
        raise ValueError("repeat must be a positive integer")


def summarize(samples: list[int]) -> Statistics:
    ordered = sorted(samples)
    rank = (95 * len(ordered) + 99) // 100
    return Statistics(
        min=ordered[0],
        max=ordered[-1],
        mean=mean(ordered),
        median=median(ordered),
        stdev=pstdev(ordered),
        p95=ordered[rank - 1],
    )


def write_text(path: Path, content: str) -> None:
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(content)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def write_run(path: Path, run: Run) -> None:
    write_text(path, json.dumps(asdict(run), indent=2, sort_keys=True, allow_nan=False) + "\n")


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def invalid_constant(value: str) -> None:
    raise ValueError(f"invalid JSON number {value!r}")


def read_run(path: Path) -> Run:
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=unique_object,
            parse_constant=invalid_constant,
        )
        return validate_run(data)
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError(f"cannot read results from {path}: {exc}") from exc


def validate_run(data: Any) -> Run:
    if not isinstance(data, dict) or "schema_version" not in data:
        raise ValueError("expected a JSON object with a schema_version")
    version = data["schema_version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema version {version!r}")
    if data.keys() != Run.__dataclass_fields__.keys():
        raise ValueError("unexpected or missing result fields")
    for field in ("python_version", "platform", "timestamp"):
        value = data[field]
        if not isinstance(value, str) or not value.strip() or value.splitlines() != [value]:
            raise ValueError(f"{field} must be a nonempty single-line string")
    if datetime.fromisoformat(data["timestamp"]).utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    validate_counts(data["warmup"], data["repeat"])
    if not isinstance(data["benchmarks"], dict) or not data["benchmarks"]:
        raise ValueError("expected a nonempty benchmarks object")

    benchmarks = {}
    for name, measurement in data["benchmarks"].items():
        if not name.startswith("bench_") or not name.isidentifier():
            raise ValueError(f"invalid benchmark name {name!r}")
        benchmarks[name] = validate_measurement(name, measurement, data["repeat"])
    return Run(**(data | {"benchmarks": benchmarks}))


def validate_measurement(name: str, data: Any, repeat: int) -> Measurement:
    if not isinstance(data, dict) or data.keys() != {"samples_ns", "statistics_ns"}:
        raise ValueError(f"{name}: expected samples_ns and statistics_ns")
    samples = data["samples_ns"]
    if not isinstance(samples, list) or len(samples) != repeat:
        raise ValueError(f"{name}: samples_ns must contain {repeat} measurements")
    if any(type(sample) is not int or sample < 0 or not math.isfinite(sample) for sample in samples):
        raise ValueError(f"{name}: samples must be nonnegative integer nanoseconds")
    reported = data["statistics_ns"]
    if not isinstance(reported, dict) or reported.keys() != Statistics.__dataclass_fields__.keys():
        raise ValueError(f"{name}: unexpected or missing statistics")
    for key, value in reported.items():
        allowed_types = (int,) if key in ("min", "max", "p95") else (int, float)
        if type(value) not in allowed_types or value < 0 or not math.isfinite(value):
            raise ValueError(f"{name}: invalid {key} statistic")
    expected = summarize(samples)
    if reported != asdict(expected):
        raise ValueError(f"{name}: statistics do not match the recorded samples")
    return Measurement(samples, expected)


def median_changes(baseline: Run, current: Run) -> dict[str, Fraction | None]:
    """Return percentage changes, using None for a positive change from zero."""
    missing = baseline.benchmarks.keys() - current.benchmarks.keys()
    additional = current.benchmarks.keys() - baseline.benchmarks.keys()
    if missing or additional:
        missing_names = ", ".join(sorted(missing)) or "(none)"
        additional_names = ", ".join(sorted(additional)) or "(none)"
        raise ValueError(
            f"incompatible benchmark sets (missing: {missing_names}; additional: {additional_names})"
        )

    changes = {}
    for name in sorted(baseline.benchmarks):
        before = Fraction(baseline.benchmarks[name].statistics_ns.median)
        after = Fraction(current.benchmarks[name].statistics_ns.median)
        if before:
            changes[name] = 100 * (after - before) / before
        else:
            changes[name] = None if after else Fraction(0)
    return changes
