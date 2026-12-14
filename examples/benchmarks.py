"""Example callables for the BenchLab quick start."""


def bench_sort() -> list[int]:
    return sorted(range(1_000, 0, -1))


def bench_sum_squares() -> int:
    return sum(number * number for number in range(1_000))
