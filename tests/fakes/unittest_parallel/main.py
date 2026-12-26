import argparse
import importlib
import json
import os
import sys
import unittest
from collections.abc import Iterator, Sequence
from pathlib import Path

RECORD_VARIABLE = "FAKE_PARALLEL_RECORD"
AT_IMPORT = {"cwd": os.getcwd(), "path": sys.path[0]}


def class_suites(suite: unittest.TestSuite) -> Iterator[unittest.TestSuite]:
    if any(isinstance(item, unittest.TestCase) for item in suite):
        yield suite
        return
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from class_suites(item)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="unittest-parallel")
    parser.add_argument("-t", "--top-level-directory")
    parser.add_argument("-s", "--start-directory", default=".")
    parser.add_argument("-j", "--jobs", type=int, default=0)
    parser.add_argument("--level", choices=["module", "class", "test"], default="module")
    parser.add_argument("--result", default="unittest.TextTestResult")
    args = parser.parse_args(argv)
    if RECORD_VARIABLE in os.environ:
        Path(os.environ[RECORD_VARIABLE]).write_text(json.dumps({**AT_IMPORT, "arguments": argv}), encoding="utf-8")
    module, name = args.result.rsplit(".", 1)
    result_class = getattr(importlib.import_module(module), name)
    suite = unittest.TestLoader().discover(args.start_directory, top_level_dir=args.top_level_directory)
    failed = 0
    for part in class_suites(suite):
        result = unittest.TextTestRunner(resultclass=result_class).run(part)
        failed += len(result.errors) + len(result.failures) + len(result.unexpectedSuccesses)
    if failed:
        parser.exit(min(255, failed))
