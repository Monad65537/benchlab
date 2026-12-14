import json
from dataclasses import asdict

import pytest

from benchlab.results import Measurement, Run, read_run, summarize, write_run


def test_statistics_and_nearest_rank():
    stats = summarize([4, 1, 3, 2])
    assert stats.min == 1
    assert stats.max == 4
    assert stats.mean == 2.5
    assert stats.median == 2.5
    assert stats.stdev == pytest.approx(1.11803398875)
    assert stats.p95 == 4
    assert summarize(list(range(20, 0, -1))).p95 == 19
    assert summarize(list(range(21, 0, -1))).p95 == 20
    assert asdict(summarize([0])) == dict.fromkeys(asdict(stats), 0)


@pytest.fixture
def sample_run():
    samples = [3, 6]
    return Run(
        "3.12.10", "test-platform", "2026-01-01T00:00:00+00:00", 0, 2,
        {"bench_work": Measurement(samples, summarize(samples))},
    )


def test_json_round_trip(tmp_path, sample_run):
    path = tmp_path / "current.json"
    write_run(path, sample_run)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert data["benchmarks"]["bench_work"]["samples_ns"] == [3, 6]
    assert read_run(path) == sample_run


@pytest.mark.parametrize(
    ("replace", "message"),
    [
        ('"schema_version": 2', "unsupported schema version"),
        ('"schema_version": true', "unsupported schema version"),
        ('"repeat": -1', "positive integer"),
        ('"repeat": 3', "contain 3 measurements"),
        ('"warmup": true', "nonnegative integer"),
        ('"samples_ns": [true, 6]', "nonnegative integer nanoseconds"),
        ('"samples_ns": [3.0, 6]', "nonnegative integer nanoseconds"),
        ('"samples_ns": [-3, 6]', "nonnegative integer nanoseconds"),
        ('"median": NaN', "invalid JSON number"),
        ('"median": Infinity', "invalid JSON number"),
        ('"median": 1e999', "invalid median statistic"),
        ('"median": true', "invalid median statistic"),
        ('"median": -1', "invalid median statistic"),
        ('"median": 5', "statistics do not match"),
        ('"timestamp": "2026-01-01T00:00:00"', "must include a UTC offset"),
        ('"python_version": ""', "nonempty single-line string"),
    ],
)
def test_invalid_result_fields(tmp_path, sample_run, replace, message):
    path = tmp_path / "invalid.json"
    data = json.dumps(asdict(sample_run))
    key = replace.split(":", maxsplit=1)[0]
    original = {
        '"schema_version"': "1",
        '"repeat"': "2",
        '"warmup"': "0",
        '"samples_ns"': "[3, 6]",
        '"median"': "4.5",
        '"timestamp"': '"2026-01-01T00:00:00+00:00"',
        '"python_version"': '"3.12.10"',
    }[key]
    path.write_text(data.replace(f"{key}: {original}", replace), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        read_run(path)


@pytest.mark.parametrize(
    "content",
    ["{", "[]", '{"schema_version": 1}', '{"schema_version": 1, "schema_version": 1}'],
)
def test_malformed_results(tmp_path, content):
    path = tmp_path / "invalid.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read results from"):
        read_run(path)
