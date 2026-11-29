"""Repeat the existing spec bound under normal/CPU contention without relaxing its threshold."""

import json
import multiprocessing
import os
import time
import unittest


def burn(stop):
    value = 1
    while not stop.is_set():
        value = (value * 1664525 + 1013904223) % 4294967296


def main():
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName("test_api_spec")
    matches = []

    def visit(items):
        for item in items:
            if isinstance(item, unittest.TestSuite):
                visit(item)
            elif (
                item._testMethodName
                == "test_a_spec_whose_references_expand_without_bound_is_refused_quickly"
            ):
                matches.append(type(item))

    visit(suite)
    if len(matches) != 1:
        raise RuntimeError("Expected one timing regression")
    records = []
    for workers in (0, min(4, os.cpu_count() or 1)):
        stop = multiprocessing.Event()
        processes = [
            multiprocessing.Process(target=burn, args=(stop,)) for _ in range(workers)
        ]
        for process in processes:
            process.start()
        try:
            for repeat in range(5):
                case = matches[0](
                    "test_a_spec_whose_references_expand_without_bound_is_refused_quickly"
                )
                result = unittest.TestResult()
                started = time.monotonic()
                case.run(result)
                records.append(
                    {
                        "workers": workers,
                        "repeat": repeat,
                        "seconds": round(time.monotonic() - started, 4),
                        "loadavg": os.getloadavg(),
                        "passed": result.wasSuccessful(),
                        "failures": [
                            detail for _, detail in result.failures + result.errors
                        ],
                    }
                )
        finally:
            stop.set()
            for process in processes:
                process.join(3)
                if process.is_alive():
                    process.terminate()
    print(json.dumps(records, indent=2))
    raise SystemExit(0 if all(row["passed"] for row in records) else 1)


if __name__ == "__main__":
    main()
