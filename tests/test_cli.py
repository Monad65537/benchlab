import io
import sys
from types import SimpleNamespace

import pytest

from benchlab import engine
from benchlab.cli import main
from benchlab.results import Measurement, Run, read_run, summarize, write_run


def write_results(path, samples, *, warmup=0, python_version="3.12.10", platform="test-platform"):
    write_run(
        path,
        Run(
            python_version, platform, "2026-01-01T00:00:00+00:00", warmup,
            len(next(iter(samples.values()))),
            {name: Measurement(values, summarize(values)) for name, values in samples.items()},
        ),
    )


@pytest.mark.parametrize(
    ("before", "after", "threshold", "code", "percentage"),
    [
        (100, 110, None, 0, "+10.00%"),
        (1_000, 1_001, "0.1", 0, "+0.10%"),
        (1_000, 1_001, "0.09999999999999999999", 1, "+0.10%"),
        (100, 111, "10", 1, "+11.00%"),
        (100, 90, "0", 0, "-10.00%"),
        (1, 0, "0", 0, "-100.00%"),
        (0, 0, "0", 0, "+0.00%"),
        (0, 1, "1e100", 1, "+infinity"),
    ],
)
def test_compare_exit_codes(tmp_path, capsys, before, after, threshold, code, percentage):
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    write_results(baseline, {"bench_work": [before]})
    write_results(current, {"bench_work": [after]})

    args = ["compare", str(baseline), str(current)]
    if threshold is not None:
        args += ["--threshold", threshold]
    assert main(args) == code
    captured = capsys.readouterr()
    status = "REGRESSION" if code == 1 else "OK"
    assert captured.out == f"bench_work: {percentage} ({status})\n"
    assert not captured.err


def test_compare_incompatible_sets(tmp_path, capsys):
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    write_results(baseline, {"bench_kept": [1], "bench_removed": [1]})
    write_results(current, {"bench_kept": [1], "bench_added": [1]})

    assert main(["compare", str(baseline), str(current)]) == 2
    captured = capsys.readouterr()
    assert "missing: bench_removed; additional: bench_added" in captured.err
    assert not captured.out


@pytest.mark.parametrize(("after", "code", "status"), [(110, 0, "OK"), (111, 1, "REGRESSION")])
def test_compare_unicode_on_legacy_stdout(tmp_path, monkeypatch, after, code, status):
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    write_results(baseline, {"bench_\u03bb": [100]})
    write_results(current, {"bench_\u03bb": [after]})

    with io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="\n") as stdout:
        with monkeypatch.context() as patch:
            patch.setattr(sys, "stdout", stdout)
            assert main(["compare", str(baseline), str(current)]) == code
        stdout.flush()
        assert stdout.encoding == "cp1252"
        assert stdout.buffer.getvalue().decode("cp1252") == (
            f"bench_\\u03bb: +{after - 100}.00% ({status})\n"
        )


def test_compare_warns_about_environment_and_configuration(tmp_path, capsys):
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    write_results(baseline, {"bench_work": [1]})
    write_results(
        current, {"bench_work": [1, 1]}, warmup=1, python_version="3.13.0", platform="other"
    )
    assert main(["compare", str(baseline), str(current)]) == 0
    captured = capsys.readouterr()
    for field in ("python version", "platform", "warmup", "repeat"):
        assert f"warning: {field} differs" in captured.err


@pytest.mark.parametrize("value", ["-1", "-1e-999", "nan", "inf", "invalid"])
def test_compare_invalid_threshold(value, capsys):
    with pytest.raises(SystemExit) as error:
        main(["compare", "baseline.json", "current.json", f"--threshold={value}"])
    assert error.value.code == 2
    assert "threshold must be a finite nonnegative number" in capsys.readouterr().err


def test_run_and_report(tmp_path, monkeypatch):
    module = tmp_path / "benchmarks.py"
    module.write_text("def bench_work(): pass\n", encoding="utf-8")
    timings = iter([100, 110, 200, 220])
    monkeypatch.setattr(engine, "time", SimpleNamespace(perf_counter_ns=lambda: next(timings)))
    current = tmp_path / "current.json"
    report = tmp_path / "report.md"

    assert main(["run", str(module), "--warmup", "0", "--repeat", "2", "--output", str(current)]) == 0
    assert main(["report", str(current), "--output", str(report)]) == 0
    results = read_run(current)
    text = report.read_text(encoding="utf-8")
    assert "nanoseconds (ns)" in text
    assert "| Min | Max | Mean | Median | Population stdev | p95 |" in text
    assert "| `bench_work` | 10 | 20 | 15.00 | 15.00 | 5.00 | 20 |" in text
    assert f"**Timestamp** {results.timestamp}" in text
    assert f"**Python version** {results.python_version}" in text
    assert "**Platform** " in text
    assert "**Warmup iterations** 0" in text
    assert "**Measured iterations** 2" in text
    assert "**Result schema version** 1" in text


def test_run_failure_preserves_existing_output(tmp_path, capsys, monkeypatch):
    module = tmp_path / "benchmarks.py"
    module.write_text(
        "def bench_first(): pass\ndef bench_second(): raise RuntimeError('failure')\n",
        encoding="utf-8",
    )
    output = tmp_path / "baseline.json"
    output.write_text("existing result", encoding="utf-8")
    monkeypatch.setattr(engine, "time", SimpleNamespace(perf_counter_ns=lambda: 100))
    assert main(["run", str(module), "--repeat", "1", "--output", str(output)]) == 2
    assert "bench_second' failed during warmup iteration 1" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "existing result"


def test_run_rejects_invalid_module(tmp_path, capsys):
    module = tmp_path / "benchmarks.py"
    output = tmp_path / "baseline.json"
    args = ["run", str(module), "--output", str(output)]
    assert main(args) == 2
    assert "expected a Python source file" in capsys.readouterr().err
    module.write_text("def broken syntax\n", encoding="utf-8")
    assert main(args) == 2
    assert "SyntaxError" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ("raise CancelledError('stopped')", "cannot load"),
        ("def bench_work(): raise CancelledError('stopped')", "failed during measurement"),
    ],
)
def test_run_handles_cancellation(tmp_path, capsys, monkeypatch, body, where):
    module = tmp_path / "benchmarks.py"
    module.write_text(f"from asyncio import CancelledError\n{body}\n", encoding="utf-8")
    output = tmp_path / "current.json"
    monkeypatch.setattr(engine, "time", SimpleNamespace(perf_counter_ns=lambda: 100))

    args = ["run", str(module), "--warmup", "0", "--repeat", "1", "--output", str(output)]
    assert main(args) == 2
    error = capsys.readouterr().err
    assert where in error
    assert "CancelledError: stopped" in error
    assert "Traceback" not in error
    assert not output.exists()


def test_report_rejects_invalid_json(tmp_path, capsys):
    current = tmp_path / "current.json"
    current.write_text("{", encoding="utf-8")
    report = tmp_path / "report.md"
    assert main(["report", str(current), "--output", str(report)]) == 2
    assert "cannot read results" in capsys.readouterr().err
    assert not report.exists()
