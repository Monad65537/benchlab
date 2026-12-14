"""Command-line interface for BenchLab."""

import argparse
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TextIO

from .engine import run
from .results import Run, median_changes, read_run, write_run, write_text


def print_line(message: str, stream: TextIO) -> None:
    try:
        print(message, file=stream)
    except UnicodeEncodeError as exc:
        escaped = message.encode(exc.encoding, errors="backslashreplace").decode(exc.encoding)
        print(escaped, file=stream)


def threshold_value(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("threshold must be a finite nonnegative number") from exc
    if not value.is_finite() or value < 0:
        raise argparse.ArgumentTypeError("threshold must be a finite nonnegative number")
    return value


def compare(baseline: Run, current: Run, threshold: Decimal) -> int:
    changes = median_changes(baseline, current)
    for field in ("python_version", "platform", "warmup", "repeat"):
        before = getattr(baseline, field)
        after = getattr(current, field)
        if before != after:
            label = field.replace("_", " ")
            print_line(f"warning: {label} differs (baseline {before!r}, current {after!r})", sys.stderr)

    has_regression = False
    for name, change in changes.items():
        regression = change is None or change > threshold
        has_regression |= regression
        percentage = "+infinity" if change is None else f"{change:+.2f}%"
        status = "REGRESSION" if regression else "OK"
        print_line(f"{name}: {percentage} ({status})", sys.stdout)
    return int(has_regression)


def markdown_report(results: Run) -> str:
    environment = [
        ("Timestamp", results.timestamp),
        ("Python version", results.python_version),
        ("Platform", results.platform),
        ("Warmup iterations", str(results.warmup)),
        ("Measured iterations", str(results.repeat)),
        ("Result schema version", str(results.schema_version)),
    ]
    lines = ["# BenchLab report", "", "## Environment", ""]
    for label, value in environment:
        escaped = re.sub(r"([\\`*_{}\[\]<>#&])", r"\\\1", value)
        lines.append(f"- **{label}** {escaped}")
    lines.extend([
        "",
        "## Measurements",
        "",
        "All timings are in nanoseconds (ns).",
        "",
        "| Benchmark | Min | Max | Mean | Median | Population stdev | p95 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for name, measurement in sorted(results.benchmarks.items()):
        stats = measurement.statistics_ns
        lines.append(
            f"| `{name}` | {stats.min} | {stats.max} | {stats.mean:.2f} | "
            f"{stats.median:.2f} | {stats.stdev:.2f} | {stats.p95} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchlab", description="Benchmark Python functions.")
    subcommands = parser.add_subparsers(dest="command", required=True)

    run_parser = subcommands.add_parser("run", help="measure benchmarks in a Python file")
    run_parser.add_argument("module", type=Path, help="Python file containing bench_ functions")
    run_parser.add_argument("--warmup", type=int, default=3, help="warmups per benchmark (default 3)")
    run_parser.add_argument("--repeat", type=int, default=20, help="samples per benchmark (default 20)")
    run_parser.add_argument("--output", type=Path, required=True, help="destination JSON file")

    compare_parser = subcommands.add_parser("compare", help="check two results for regressions")
    compare_parser.add_argument("baseline", type=Path, help="baseline JSON file")
    compare_parser.add_argument("current", type=Path, help="current JSON file")
    compare_parser.add_argument(
        "--threshold", type=threshold_value, default="10", help="allowed median increase in %% (default 10)"
    )

    report_parser = subcommands.add_parser("report", help="write a Markdown report")
    report_parser.add_argument("results", type=Path, help="input JSON file")
    report_parser.add_argument("--output", type=Path, required=True, help="destination Markdown file")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            write_run(args.output, run(args.module, args.warmup, args.repeat))
        elif args.command == "compare":
            return compare(read_run(args.baseline), read_run(args.current), args.threshold)
        else:
            write_text(args.output, markdown_report(read_run(args.results)))
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt) as exc:
        print_line(f"benchlab: error: {str(exc) or type(exc).__name__}", sys.stderr)
        return 2
    return 0
