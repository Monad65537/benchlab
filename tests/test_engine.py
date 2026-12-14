from pathlib import Path
from types import SimpleNamespace

import pytest

from benchlab import engine


def test_discovery_order_and_timing(tmp_path, monkeypatch):
    events_file = tmp_path / "events.txt"
    module = tmp_path / "benchmarks.py"
    module.write_text(
        f"""
from pathlib import Path
from time import sleep as bench_imported

bench_constant = 1
events_file = Path({str(events_file)!r})

def record(name):
    with events_file.open("a", encoding="utf-8") as stream:
        stream.write(name)

def bench_z():
    record("z")

def bench_a():
    record("a")

bench_alias = bench_a
""",
        encoding="utf-8",
    )
    timings = iter([100, 110, 200, 225, 400, 420, 500, 540])
    monkeypatch.setattr(engine, "time", SimpleNamespace(perf_counter_ns=lambda: next(timings)))

    results = engine.run(module, warmup=2, repeat=2)

    assert list(results.benchmarks) == ["bench_a", "bench_z"]
    assert events_file.read_text(encoding="utf-8") == "aaaazzzz"
    assert results.benchmarks["bench_a"].samples_ns == [10, 25]
    assert results.benchmarks["bench_z"].samples_ns == [20, 40]
    assert next(timings, None) is None


@pytest.mark.parametrize(
    "definition",
    [
        "def bench_invalid(arg): pass",
        "def bench_invalid(*, optional=None): pass",
        "def bench_invalid(*args): pass",
        "async def bench_invalid(): pass",
        "async def bench_invalid(): yield 1",
        "def bench_invalid(): yield 1",
    ],
)
def test_invalid_functions_fail_before_any_benchmark_runs(tmp_path, definition):
    module = tmp_path / "benchmarks.py"
    module.write_text(
        "def bench_first(): raise AssertionError('ran an invalid suite')\n" + definition,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"bench_invalid.*zero parameters"):
        engine.run(module, warmup=0, repeat=1)


def test_no_discovered_benchmarks(tmp_path):
    module = tmp_path / "benchmarks.py"
    module.write_text("from time import sleep as bench_sleep\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no benchmark functions"):
        engine.run(module, warmup=0, repeat=1)


@pytest.mark.parametrize("warmup, repeat", [(-1, 1), (0, 0), (False, 1), (0, 2.5)])
def test_invalid_iteration_counts(warmup, repeat):
    with pytest.raises(ValueError, match="must be .* integer"):
        engine.run(Path("unused.py"), warmup=warmup, repeat=repeat)


@pytest.mark.parametrize(("warmup", "phase"), [(1, "warmup"), (0, "measurement")])
def test_benchmark_exception_identifies_phase(tmp_path, monkeypatch, warmup, phase):
    module = tmp_path / "benchmarks.py"
    module.write_text("def bench_error(): raise RuntimeError('boom')\n", encoding="utf-8")
    monkeypatch.setattr(engine, "time", SimpleNamespace(perf_counter_ns=lambda: 100))
    with pytest.raises(ValueError, match=f"bench_error.*{phase} iteration 1: RuntimeError: boom"):
        engine.run(module, warmup=warmup, repeat=1)
