# BenchLab

BenchLab is a Python CLI that times functions, saves measurements as JSON, compares median execution times, and generates Markdown reports. It requires Python 3.12 or later and has no runtime dependencies outside the standard library.

## Installation

From the repository root, create and activate a virtual environment.

```sh
python -m venv .venv
source .venv/bin/activate
```

On Windows PowerShell, activate it with `.\.venv\Scripts\Activate.ps1`. Then install BenchLab.

```sh
python -m pip install .
```

Use `python -m pip install ".[dev]"` to install pytest and Ruff as well.

## Quick start

Record a baseline, make the code change you want to measure, then record and compare a current run.

```sh
benchlab run examples/benchmarks.py --warmup 3 --repeat 20 --output baseline.json
benchlab run examples/benchmarks.py --warmup 3 --repeat 20 --output current.json
benchlab compare baseline.json current.json --threshold 10
benchlab report current.json --output report.md
```

### Example comparison

```text
bench_sort: -2.50% (OK)
bench_sum_squares: +12.00% (REGRESSION)
```

### Example report

| Benchmark | Min | Max | Mean | Median | Population stdev | p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `bench_sort` | 4500 | 5500 | 5000.00 | 5000.00 | 500.00 | 5500 |

The table uses nanoseconds. A generated report also includes the timestamp, Python version, platform, iteration counts, and result schema version.

## CLI reference

| Command | Behavior |
| --- | --- |
| `benchlab run MODULE --output FILE [--warmup N] [--repeat N]` | Loads a Python source file and writes JSON. Defaults are 3 warmups and 20 measured iterations per benchmark. Warmup must be at least 0 and repeat at least 1. |
| `benchlab compare BASELINE CURRENT [--threshold PERCENT]` | Compares medians. The threshold defaults to 10 and accepts finite nonnegative numbers. Both files must contain the same benchmark names and use supported result schemas. |
| `benchlab report RESULTS --output FILE` | Validates the results file and writes a Markdown report. |

| Exit code | Meaning |
| --- | --- |
| 0 | Success or no detected regressions |
| 1 | One or more performance regressions |
| 2 | Invalid input or a handled execution failure |

## Methodology

- Define functions directly in the supplied module with names starting with `bench_`. Each must be synchronous and declare zero parameters. Imported functions, aliases under other names, and non-function objects are skipped. Generators and invalid benchmark signatures fail the run. Benchmarks execute in name order.
- Decorators that drop function metadata such as its name can hide benchmarks from discovery. Callable wrappers such as those returned by `functools.cache` may also prevent discovery.
- Loading a benchmark file executes trusted Python code. Run only files you trust. BenchLab loads the module by file path. Sibling imports follow Python's existing import path and are not resolved relative to the benchmark file automatically. Install supporting modules in the same environment or make them importable through `PYTHONPATH`.
- Each benchmark runs its warmups first. BenchLab then records one `time.perf_counter_ns()` elapsed duration per measured call. Warmups and module loading are outside the measurements. Exceptions during module loading or benchmark calls, including `asyncio.CancelledError` and `SystemExit`, produce exit code 2 and leave any existing result file intact. BenchLab also handles `KeyboardInterrupt` with exit code 2. This contract covers errors that reach the CLI's handlers. Forcible process termination can bypass them.
- JSON schema version 1 stores raw integer nanosecond samples and each benchmark's minimum, maximum, arithmetic mean, median, population standard deviation, and p95 in nanoseconds. The nearest-rank p95 is the sample at one-based index `ceil(0.95 × n)` in the ascending list of `n` measured samples.
- The percentage change is `100 × (current median − baseline median) / baseline median`. An increase must strictly exceed the threshold to count as a regression. Two zero medians count as 0% change. A positive current median with a zero baseline is reported as `+infinity` and counts as a regression at every valid threshold.
- Comparison rejects missing or additional benchmark names and warns if the Python version, platform, warmup count, or repeat count differs.

## Limitations

Threshold-based detection is a heuristic. It does not test statistical significance. Short calls can be dominated by timer and call overhead. CPU load, virtualization, power settings, and shared CI runners can shift results. Warmups and measurements share a process and do not reset benchmark state. Compare results from the same machine or comparable CI runners with matching Python versions and iteration settings.

On POSIX, atomically written JSON and Markdown files retain the temporary file's restrictive permissions.

## CI integration

Make a baseline from a known-good revision available to the job. Use the same benchmark definitions and iteration settings on both revisions. For instance, download the baseline artifact into the job's working directory, then run the following as a CI step.

```sh
benchlab run examples/benchmarks.py --warmup 3 --repeat 20 --output current.json
benchlab compare baseline.json current.json --threshold 10
```

Exit code 1 fails the step on a regression. Exit code 2 fails it when the benchmark or comparison cannot complete. The repository's CI also runs the tests and lint checks on Python 3.12 and 3.13 on Windows and Ubuntu.
