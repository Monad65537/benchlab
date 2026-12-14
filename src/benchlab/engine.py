"""Discover benchmarks and measure each invocation."""

import inspect
import platform
import sys
import time
from asyncio import CancelledError
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from uuid import uuid4

from .results import Measurement, Run, summarize, validate_counts


def discover(module: ModuleType) -> dict[str, Callable[[], object]]:
    benchmarks = {}
    for name, function in sorted(vars(module).items()):
        if (
            not name.startswith("bench_")
            or not inspect.isfunction(function)
            or function.__module__ != module.__name__
            or function.__name__ != name
        ):
            continue
        try:
            original = inspect.unwrap(function)
            has_parameters = bool(inspect.signature(function).parameters)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"cannot inspect benchmark {name!r}: {exc}") from exc
        if any(
            inspect.iscoroutinefunction(candidate)
            or inspect.isasyncgenfunction(candidate)
            or inspect.isgeneratorfunction(candidate)
            for candidate in (function, original)
        ) or has_parameters:
            raise ValueError(
                f"benchmark {name!r} must be a synchronous, non-generator function with zero parameters"
            )
        benchmarks[name] = function
    if not benchmarks:
        raise ValueError("no benchmark functions found (expected names starting with 'bench_')")
    return benchmarks


def run(path: Path, warmup: int, repeat: int) -> Run:
    validate_counts(warmup, repeat)
    path = path.resolve()
    if path.suffix != ".py" or not path.is_file():
        raise ValueError(f"expected a Python source file: {path}")

    name = f"_benchlab_{uuid4().hex}"
    spec = spec_from_file_location(name, path)
    if spec is None:
        raise ValueError(f"cannot load benchmark module: {path}")
    module = module_from_spec(spec)
    sys.modules[name] = module
    try:
        try:
            # Compile the current source so an old bytecode cache cannot affect a run.
            exec(compile(path.read_bytes(), str(path), "exec", dont_inherit=True), vars(module))
        except (Exception, CancelledError, SystemExit, GeneratorExit) as exc:
            raise ValueError(f"cannot load {path}: {type(exc).__name__}: {exc}") from exc

        timestamp = datetime.now(UTC).isoformat()
        measurements = {
            name: measure(name, function, warmup, repeat)
            for name, function in discover(module).items()
        }
    finally:
        sys.modules.pop(name, None)
    return Run(platform.python_version(), platform.platform(), timestamp, warmup, repeat, measurements)


def measure(
    name: str, function: Callable[[], object], warmup: int, repeat: int
) -> Measurement:
    samples = []
    for phase, count in (("warmup", warmup), ("measurement", repeat)):
        for iteration in range(1, count + 1):
            try:
                if phase == "warmup":
                    function()
                else:
                    start = time.perf_counter_ns()
                    function()
                    end = time.perf_counter_ns()
                    samples.append(end - start)
            except (Exception, CancelledError, SystemExit, GeneratorExit) as exc:
                raise ValueError(
                    f"benchmark {name!r} failed during {phase} iteration {iteration}: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
    return Measurement(samples, summarize(samples))
