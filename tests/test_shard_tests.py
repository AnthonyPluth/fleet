import contextlib
import io
import json
import os
import subprocess
import sys
import types
import unittest
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from consumers import temporary, write

from fleet_tools import cli, shard_tests

FAKES = Path(__file__).resolve().parent / "fakes"
TWO_CLASSES = "import unittest\n\n\nclass {0}(unittest.TestCase):\n    def test_one(self):\n        pass\n\n    def test_two(self):\n        pass\n"

ONE_TEST = "import unittest\n\n\nclass {0}(unittest.TestCase):\n    def test_one(self):\n        pass\n"
SHARDED_AT_EVERY_DEPTH = """import contextlib, sys, unittest
from fleet_tools import cli, shard_tests


@contextlib.contextmanager
def choosing(choose):
    original = unittest.TestLoader.discover
    unittest.TestLoader.discover = lambda self, *args, **kwargs: choose(original(self, *args, **kwargs))
    try:
        yield
    finally:
        unittest.TestLoader.discover = original


shard_tests.choosing = choosing
sys.exit(cli.main({argv!r}))
"""
LOAD_TESTS = """from pathlib import Path


def load_tests(loader, standard_tests, pattern):
    standard_tests.addTests(loader.discover(str(Path(__file__).parent), pattern=pattern or "test*.py", top_level_dir="."))
    return standard_tests
"""

def make_class(name: str, methods: int) -> type[unittest.TestCase]:
    body: dict[str, Any] = {f"test_{index}": (lambda self: None) for index in range(methods)}
    made: type[unittest.TestCase] = type(name, (unittest.TestCase,), body)
    made.__module__ = "tests.fake"
    return made


def make_suite(sizes: Sequence[int], repeat: Sequence[int] = ()) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    classes = [make_class(f"Case{index}", size) for index, size in enumerate(sizes)]
    suites = [loader.loadTestsFromTestCase(made) for made in classes]
    suites += [loader.loadTestsFromTestCase(classes[index]) for index in repeat]
    return unittest.TestSuite(unittest.TestSuite([suite]) for suite in suites)


def verified(suite: unittest.TestSuite, total: int, split_from: int = 0) -> list[str]:
    with mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite):
        return shard_tests.verify(shard_tests.case_ids([suite]), total, {}, split_from)


def quietly(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = cli.main(["shard-tests", *argv])
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 1
    return code, out.getvalue()


def make_app(test: unittest.TestCase, classes: Sequence[str] = ("Alpha", "Beta", "Gamma")) -> Path:
    root = temporary(test).resolve()
    write(root, "tests/__init__.py", "")
    for name in classes:
        write(root, f"tests/test_{name.lower()}.py", TWO_CLASSES.format(name))
    return root


class PlanTest(unittest.TestCase):
    def test_every_test_runs_exactly_once_for_any_shard_count(self) -> None:
        suite = make_suite([1, 2, 3, 5, 8, 13, 1, 1, 4], repeat=(2, 5))
        for total in range(1, 12):
            self.assertEqual(verified(suite, total), [], total)

    def test_a_class_found_twice_runs_twice_as_without_shards(self) -> None:
        for split_from in (0, 2):
            suite = make_suite([3, 2], repeat=(0,))
            shards = shard_tests.plan(suite, 2, {}, split_from)
            ran = sum((shard_tests.case_ids(shard) for shard in shards), Counter[str]())
            self.assertEqual(ran, shard_tests.case_ids([suite]))
            self.assertEqual(ran["tests.fake.Case0.test_0"], 2)

    def test_the_heaviest_classes_are_spread_out(self) -> None:
        suite = make_suite([1] * 6)
        weights = {f"tests.fake.Case{index}": float(seconds) for index, seconds in enumerate([90, 80, 10, 10, 10, 5])}
        shards = shard_tests.plan(suite, 2, weights, 0)
        loads = sorted(sum(weights[shard_tests.class_name(part)] for part in shard) for shard in shards)
        self.assertEqual(loads, [100, 105])

    def test_a_shard_runs_its_heaviest_classes_first(self) -> None:
        suite = make_suite([1] * 8)
        weights = {f"tests.fake.Case{index}": float(seconds) for index, seconds in enumerate([5, 50, 1, 30, 2, 40, 3, 20])}
        for shard in shard_tests.plan(suite, 2, weights, 0):
            seconds = [weights[shard_tests.class_name(part)] for part in shard]
            self.assertEqual(seconds, sorted(seconds, reverse=True))

    def test_the_plan_does_not_depend_on_the_run(self) -> None:
        suite = make_suite([4, 4, 2, 7, 1, 1, 3])
        weights = {"tests.fake.Case3": 50.0}

        def ids(split_from: int) -> list[list[str]]:
            return [[case.id() for part in shard for case in shard_tests.suite_cases(part)]
                    for shard in shard_tests.plan(suite, 3, weights, split_from)]

        for split_from in (0, 4):
            self.assertEqual(ids(split_from), ids(split_from))

    def test_a_class_without_a_weight_counts_by_its_tests(self) -> None:
        suite = make_suite([10, 1, 1, 1])
        shards = shard_tests.plan(suite, 2, {}, 0)
        alone = [shard for shard in shards if len(shard) == 1]
        self.assertEqual(len(alone), 1)
        self.assertEqual(shard_tests.class_name(alone[0][0]), "tests.fake.Case0")

    def test_every_test_runs_once_for_one_to_twelve_shards_split_or_not(self) -> None:
        sizes = [120, *(1 + index % 9 for index in range(39))]
        suite = make_suite(sizes)
        self.assertEqual(suite.countTestCases(), sum(sizes))
        for split_from in (0, 50):
            for total in range(1, 13):
                with self.subTest(split_from=split_from, total=total):
                    ran = Counter(case.id() for shard in shard_tests.plan(suite, total, {}, split_from)
                                  for part in shard for case in shard_tests.suite_cases(part))
                    self.assertEqual(ran, Counter(case.id() for case in shard_tests.suite_cases(suite)))
                    self.assertEqual(verified(suite, total, split_from), [])

    def test_no_class_is_split_by_default(self) -> None:
        suite = make_suite([120, 60, 3])
        for total in range(1, 4):
            for name in ("Case0", "Case1", "Case2"):
                holding = [shard for shard in shard_tests.plan(suite, total, {}, 0)
                           if any(case.id().startswith(f"tests.fake.{name}.") for part in shard for case in shard_tests.suite_cases(part))]
                self.assertEqual(len(holding), 1, (total, name))

    def test_a_split_class_is_one_suite_in_each_shard(self) -> None:
        started: list[str] = []
        ran: list[str] = []
        large = make_class("Large", 60)
        large.setUpClass = classmethod(lambda cls: started.append(cls.__name__))  # type: ignore[method-assign,assignment]
        large.setUp = lambda self: ran.append(self.id())  # type: ignore[method-assign]
        loader = unittest.TestLoader()
        suite = unittest.TestSuite([loader.loadTestsFromTestCase(large), loader.loadTestsFromTestCase(make_class("Small", 2))])
        shards = shard_tests.plan(suite, 3, {}, 50)
        for number, shard in enumerate(shards, 1):
            mine = [part for part in shard if shard_tests.class_name(part) == "tests.fake.Large"]
            self.assertEqual(len(mine), 1)
            ids = [case.id() for case in shard_tests.suite_cases(mine[0])]
            self.assertIn(len(ids), range(17, 24))
            self.assertEqual(ids, sorted(ids))
            self.assertTrue(mine[0].run(unittest.TestResult()).wasSuccessful())
            self.assertEqual(started, ["Large"] * number)
        self.assertEqual(sorted(ran), sorted(f"tests.fake.Large.test_{index}" for index in range(60)))

    def test_a_split_class_spreads_its_measured_weight(self) -> None:
        suite = make_suite([50, 1, 1])
        weights = {"tests.fake.Case0": 100.0, "tests.fake.Case1": 50.0, "tests.fake.Case2": 1.0}
        loads = [sum(part.weight for part in shard) for shard in shard_tests.deal(suite, 2, weights, 50)]
        self.assertAlmostEqual(loads[0], loads[1], delta=3)
        whole = [sum(part.weight for part in shard) for shard in shard_tests.deal(suite, 2, weights, 0)]
        self.assertGreater(abs(whole[0] - whole[1]), 40)
        self.assertAlmostEqual(sum(loads), sum(whole))


class WeightsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = temporary(self)

    def test_weights_are_the_seconds_of_each_class_summed_over_its_tests(self) -> None:
        write(self.directory, "timings/a.json", json.dumps({"tests": [
            {"module": "tests.x", "class": "A", "test": "t1", "seconds": 1.5},
            {"module": "tests.x", "class": "A", "test": "t2", "seconds": 0.5}]}))
        write(self.directory, "timings/shard-2/b.json", json.dumps({"tests": [
            {"module": "tests.y", "class": "B", "test": "t1", "seconds": 3.0}]}))
        target = self.directory / "weights.json"
        code, _ = quietly(["weights", str(self.directory / "timings"), "--to", str(target)])
        self.assertEqual(code, 0)
        self.assertEqual(shard_tests.load_weights(target), {"tests.x.A": 2.0, "tests.y.B": 3.0})

    def test_a_directory_with_no_timings_leaves_the_weights_as_they_are(self) -> None:
        write(self.directory, "weights.json", '{"tests.x.A": 2.0}\n')
        write(self.directory, "timings/a.json", json.dumps({"tests": []}))
        for timings in ("timings", "missing"):
            code, printed = quietly(["weights", str(self.directory / timings), "--to", str(self.directory / "weights.json")])
            self.assertEqual(code, 1)
            self.assertIn(f"no timings in {self.directory / timings}", printed)
        self.assertEqual(shard_tests.load_weights(self.directory / "weights.json"), {"tests.x.A": 2.0})

    def test_a_timing_file_that_cant_be_read_leaves_the_weights_as_they_are(self) -> None:
        write(self.directory, "weights.json", '{"tests.x.A": 2.0}\n')
        for text in ("not json", '{"tests": [{"module": "tests.x"}]}', "[]"):
            write(self.directory, "timings/a.json", text)
            code, printed = quietly(["weights", str(self.directory / "timings"), "--to", str(self.directory / "weights.json")])
            self.assertEqual(code, 2, text)
            self.assertIn("a.json", printed)
        self.assertEqual(shard_tests.load_weights(self.directory / "weights.json"), {"tests.x.A": 2.0})

    def test_a_weights_file_that_isnt_there_is_fine_and_said(self) -> None:
        printed = io.StringIO()
        with contextlib.redirect_stderr(printed):
            self.assertEqual(shard_tests.load_weights(self.directory / "none.json"), {})
            self.assertEqual(shard_tests.load_weights(None), {})
        self.assertEqual(printed.getvalue().count("\n"), 1)
        self.assertIn("none.json", printed.getvalue())


def write_all(directory: Path, total: int = 3, sizes: Sequence[int] = (3, 2, 4, 1)) -> None:
    suite = make_suite(sizes)
    everything = sorted(shard_tests.case_ids([suite]).elements())
    for index, shard in enumerate(shard_tests.plan(suite, total, {}, 0), 1):
        shard_tests.write_shard_ids(directory, index, total, everything, sorted(shard_tests.case_ids(shard).elements()))


def edit(directory: Path, index: int, change: Callable[[dict[str, Any]], object]) -> None:
    path = directory / f"shard-{index}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    change(record)
    path.write_text(json.dumps(record), encoding="utf-8")


class CoveredTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = temporary(self)

    def assert_problem(self, text: str, total: int = 3) -> None:
        problems = shard_tests.covered(self.directory, total)
        self.assertTrue(any(text in problem for problem in problems), problems)

    def test_a_complete_set_passes(self) -> None:
        write_all(self.directory)
        self.assertEqual(shard_tests.covered(self.directory, 3), [])

    def test_the_command_exits_by_the_result(self) -> None:
        write_all(self.directory)
        self.assertEqual(quietly(["covered", str(self.directory), "--total", "3"])[0], 0)
        (self.directory / "shard-2.json").unlink()
        code, printed = quietly(["covered", str(self.directory), "--total", "3"])
        self.assertEqual(code, 1)
        self.assertIn("shard 2 of 3 wrote no file", printed)

    def test_the_command_needs_the_total(self) -> None:
        write_all(self.directory)
        self.assertEqual(quietly(["covered", str(self.directory)])[0], 2)

    def test_an_empty_directory_fails(self) -> None:
        self.assertTrue(shard_tests.covered(self.directory, 3))
        self.assertTrue(shard_tests.covered(self.directory / "missing", 3))

    def test_a_missing_shard_file_fails(self) -> None:
        write_all(self.directory)
        (self.directory / "shard-2.json").unlink()
        self.assert_problem("shard 2 of 3 wrote no file")

    def test_a_test_no_shard_selected_fails(self) -> None:
        write_all(self.directory)
        edit(self.directory, 1, lambda record: record["selected"].pop())
        self.assert_problem("discovered 1 time(s), chosen 0 time(s)")

    def test_a_test_two_shards_selected_fails(self) -> None:
        write_all(self.directory)
        extra = json.loads((self.directory / "shard-2.json").read_text(encoding="utf-8"))["selected"][0]
        edit(self.directory, 1, lambda record: record["selected"].append(extra))
        self.assert_problem(f"{extra}: discovered 1 time(s), chosen 2 time(s)")

    def test_shards_that_discovered_different_tests_fail(self) -> None:
        write_all(self.directory)
        edit(self.directory, 3, lambda record: record["discovered"].append("tests.fake.Other.test_0"))
        self.assert_problem("discovered different tests")

    def test_shards_that_disagree_on_the_total_fail(self) -> None:
        write_all(self.directory)
        edit(self.directory, 2, lambda record: record.update(total=4))
        self.assert_problem("disagree on the total")

    def test_covered_needs_the_number_of_shards_that_ran(self) -> None:
        write_all(self.directory)
        self.assert_problem("shard 4 of 4 wrote no file", total=4)
        self.assert_problem("say there are 3 shards, not 4", total=4)
        self.assert_problem("say there are 3 shards, not 2", total=2)
        self.assertEqual(quietly(["covered", str(self.directory), "--total", "4"])[0], 1)

    def test_a_file_named_for_another_shard_fails(self) -> None:
        write_all(self.directory)
        edit(self.directory, 2, lambda record: record.update(index=1))
        self.assert_problem("shard-2.json: says it is shard 1")
        self.assert_problem("shard 2 of 3 wrote no file")

    def test_an_unreadable_file_fails(self) -> None:
        write_all(self.directory)
        for text in ("not json", "[]", '{"index": 1, "total": 3}'):
            (self.directory / "shard-1.json").write_text(text, encoding="utf-8")
            self.assert_problem("unreadable")

    def test_a_long_list_of_problems_says_how_many_more(self) -> None:
        write_all(self.directory, sizes=(40, 2, 3))
        edit(self.directory, 1, lambda record: record.update(selected=[]))
        code, printed = quietly(["covered", str(self.directory), "--total", "3"])
        self.assertEqual(code, 1)
        self.assertIn("  and 20 more", printed)


class RunShardTest(unittest.TestCase):
    def run_with(self, stop: BaseException | None, ids_dir: Path | None = None, sizes: Sequence[int] = (3, 2, 4, 1),
                 split_from: int = 0) -> tuple[int, list[unittest.TestSuite], unittest.TestSuite, str]:
        suite = make_suite(sizes)
        seen: list[unittest.TestSuite] = []

        def fake_main(arguments: list[str]) -> None:
            seen.append(unittest.TestLoader().discover("tests", top_level_dir="."))
            if stop is not None:
                raise stop

        printed = io.StringIO()
        with self.library(fake_main), \
                mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite), \
                contextlib.redirect_stderr(printed):
            code = shard_tests.run_shard(2, 3, ["-s", "tests"], {}, split_from, ids_dir)
        return code, seen, suite, printed.getvalue()

    def library(self, main: Callable[[list[str]], None]) -> contextlib.AbstractContextManager[object]:
        package, module = types.ModuleType("unittest_parallel"), types.ModuleType("unittest_parallel.main")
        module.main = main  # type: ignore[attr-defined]
        return mock.patch.dict(sys.modules, {"unittest_parallel": package, "unittest_parallel.main": module})

    def test_the_run_gets_only_its_share_and_the_ids_are_written(self) -> None:
        folder = temporary(self)
        code, seen, suite, printed = self.run_with(SystemExit(0), folder / "ids")
        record = json.loads((folder / "ids" / "shard-2.json").read_text(encoding="utf-8"))
        expected = shard_tests.case_ids(shard_tests.plan(suite, 3, {}, 0)[1])
        self.assertEqual(code, 0)
        self.assertEqual(Counter(case.id() for case in shard_tests.suite_cases(seen[0])), expected)
        self.assertEqual((record["index"], record["total"]), (2, 3))
        self.assertEqual(record["discovered"], sorted(shard_tests.case_ids([suite]).elements()))
        self.assertEqual(record["selected"], sorted(expected.elements()))
        self.assertEqual(printed, f"Shard 2 of 3: {expected.total()} of 10 tests\n")

    def test_no_ids_are_written_without_the_option(self) -> None:
        with mock.patch.object(shard_tests, "write_shard_ids") as written:
            self.run_with(SystemExit(0))
        written.assert_not_called()

    def test_a_directory_the_surrounding_run_named_is_left_alone(self) -> None:
        folder = temporary(self)
        with mock.patch.dict(os.environ, {"SHARD_IDS_DIR": str(folder)}):
            self.run_with(SystemExit(0))
            self.assertEqual(os.environ["SHARD_IDS_DIR"], str(folder))
        self.assertEqual(list(folder.iterdir()), [])

    def test_the_loader_is_restored(self) -> None:
        suite = make_suite([1])
        with mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite):
            before = unittest.TestLoader.discover
            with self.library(lambda arguments: None), contextlib.redirect_stderr(io.StringIO()):
                shard_tests.run_shard(1, 1, [], {}, 0, None)
            self.assertIs(unittest.TestLoader.discover, before)

    def test_the_loader_is_restored_when_the_run_raises(self) -> None:
        def boom(arguments: list[str]) -> None:
            raise RuntimeError("boom")

        suite = make_suite([1])
        with mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite):
            before = unittest.TestLoader.discover
            with self.library(boom), self.assertRaises(RuntimeError):
                shard_tests.run_shard(1, 1, [], {}, 0, None)
            self.assertIs(unittest.TestLoader.discover, before)

    def test_a_discovery_after_the_runs_own_is_left_alone(self) -> None:
        suite = make_suite([3, 2, 4, 1])
        seen: list[int] = []

        def fake_main(arguments: list[str]) -> None:
            seen.extend(unittest.TestLoader().discover("tests").countTestCases() for _ in range(2))

        with self.library(fake_main), mock.patch.object(unittest.TestLoader, "discover", lambda self, *a, **k: suite), \
                contextlib.redirect_stderr(io.StringIO()):
            shard_tests.run_shard(1, 3, [], {}, 0, None)
        self.assertLess(seen[0], 10)
        self.assertEqual(seen[1], 10)

    def test_the_exit_code_follows_the_run(self) -> None:
        for stop, code in [(SystemExit(0), 0), (SystemExit(3), 3), (SystemExit(None), 0), (SystemExit("message"), 1), (None, 0)]:
            with self.subTest(stop=repr(stop)):
                self.assertEqual(self.run_with(stop)[0], code)
        self.assertIn("message\n", self.run_with(SystemExit("message"))[3])

    def test_a_failed_run_never_exits_as_a_passed_one(self) -> None:
        for given, code in [(255, 255), (256, 255), (512, 255), (100_000, 255), (-1, 1), (-256, 1), (True, 1), ("", 1), (("a", "b"), 1)]:
            with self.subTest(given=given):
                status = self.run_with(SystemExit(given))[0]
                self.assertEqual(status, code)
                done = subprocess.run([sys.executable, "-c", f"import sys; sys.exit({status})"], check=False)
                self.assertEqual(done.returncode, code)

    def test_a_run_that_never_looked_for_tests_fails(self) -> None:
        def leaves(arguments: list[str]) -> None:
            raise SystemExit(0)

        for main in (leaves, lambda arguments: None):
            printed = io.StringIO()
            with self.library(main), contextlib.redirect_stderr(printed):
                self.assertEqual(shard_tests.run_shard(1, 3, ["--help"], {}, 0, None), 1)
            self.assertEqual(printed.getvalue(), "shard 1 of 3 ended before it chose any tests\n")

    def test_a_shard_with_no_tests_fails_and_says_what_to_do(self) -> None:
        folder = temporary(self)
        code, seen, _, printed = self.run_with(None, folder / "ids", sizes=(5,))
        self.assertEqual((code, seen), (1, []))
        self.assertEqual(printed, "shard 2 of 3 has no tests: lower the number of shards\n")
        self.assertFalse((folder / "ids").exists())
        self.assertEqual(self.run_with(None, sizes=(5,), split_from=5)[0], 0)

    def test_a_run_that_finds_no_test_at_all_doesnt_blame_the_shards(self) -> None:
        code, _, _, printed = self.run_with(None, sizes=())
        self.assertEqual((code, printed), (1, "no tests found, so none to split over 3 shards\n"))


class CommandTest(unittest.TestCase):
    def fleet(self, *argv: str, **variables: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-s", "-m", "fleet_tools.cli", "shard-tests", *argv], cwd=cli.ROOT, text=True,
                              capture_output=True, check=False, env={**os.environ, "PYTHONPATH": str(FAKES), **variables})

    def test_the_run_starts_in_the_apps_root_before_the_library_is_imported(self) -> None:
        app = make_app(self)
        record = temporary(self) / "record.json"
        done = self.fleet("run", "1", "1", "--root", str(app), "--", "-t", ".", "-s", "tests", FAKE_PARALLEL_RECORD=str(record))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(record.read_text(encoding="utf-8")),
                         {"cwd": str(app), "path": str(app), "arguments": ["-t", ".", "-s", "tests"]})

    def test_the_shards_of_a_real_tree_run_every_test_once(self) -> None:
        app = make_app(self)
        write(app, "tools/weights.json", '{"tests.test_beta.Beta": 9.0}')
        for index in ("1", "2"):
            done = self.fleet("run", index, "2", "--root", str(app), "--weights", "tools/weights.json", "--split-from", "2", "--ids-dir",
                              "ids", "--", "-t", ".", "-s", "tests", "--level", "class", "-j", "2")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(f"Shard {index} of 2: 3 of 6 tests", done.stderr)
        covered = self.fleet("covered", str(app / "ids"), "--total", "2")
        self.assertEqual((covered.returncode, covered.stdout),
                         (0, "every shard found the same tests and every test was chosen by exactly one shard\n"))

    def make_nested_app(self) -> Path:
        app = make_app(self, ())
        write(app, "tests/more/__init__.py", LOAD_TESTS)
        for index in range(4):
            write(app, f"tests/more/test_case{index}.py", ONE_TEST.format(f"Case{index}"))
        return app

    def test_a_package_that_discovers_its_own_tests_is_sharded_once(self) -> None:
        app = self.make_nested_app()
        selected: Counter[str] = Counter()
        for index in (1, 2):
            done = self.fleet("run", str(index), "2", "--root", str(app), "--ids-dir", "ids", "--", "-t", ".", "-s", "tests")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(done.stderr.count("Shard "), 1)
            self.assertIn(f"Shard {index} of 2: 2 of 4 tests\n", done.stderr)
            selected.update(json.loads((app / "ids" / f"shard-{index}.json").read_text(encoding="utf-8"))["selected"])
        self.assertEqual(selected, Counter(f"tests.more.test_case{index}.Case{index}.test_one" for index in range(4)))
        self.assertEqual(shard_tests.covered(app / "ids", 2), [])
        done = self.fleet("check", "1", "2", "4", "--root", str(app))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_check_makes_the_selection_a_run_makes(self) -> None:
        app = self.make_nested_app()
        argv = ["shard-tests", "check", "1", "2", "--root", str(app)]
        done = subprocess.run([sys.executable, "-s", "-c", SHARDED_AT_EVERY_DEPTH.format(argv=argv)], cwd=cli.ROOT, text=True,
                              capture_output=True, check=False)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("1 shards: every test runs exactly once\n2 shards: FAILED\n", done.stdout)
        self.assertRegex(done.stdout, r"tests\.more\.test_case\d\.Case\d\.test_one: discovered 1 time\(s\), run 0 time\(s\) across 2 shards")

    def test_a_failing_test_fails_its_shard(self) -> None:
        app = make_app(self)
        write(app, "tests/test_alpha.py", TWO_CLASSES.format("Alpha").replace("pass", "self.fail('on purpose')"))
        codes = [self.fleet("run", index, "3", "--root", str(app), "--", "-t", ".", "-s", "tests").returncode for index in ("1", "2", "3")]
        self.assertEqual(sorted(codes), [0, 0, 2])

    def test_more_shards_than_classes_fails_the_run_and_the_check(self) -> None:
        app = make_app(self)
        done = self.fleet("run", "4", "4", "--root", str(app), "--", "-t", ".", "-s", "tests")
        self.assertEqual((done.returncode, done.stderr), (1, "shard 4 of 4 has no tests: lower the number of shards\n"))
        done = self.fleet("check", "3", "4", "--root", str(app))
        self.assertEqual(done.returncode, 1)
        self.assertIn("3 shards: every test runs exactly once\n4 shards: FAILED\n  shard 4 of 4 has no tests: lower the number of shards\n",
                      done.stdout)
        self.assertEqual(self.fleet("check", "4", "--root", str(app), "--split-from", "2").returncode, 0)

    def test_check_proves_one_to_twelve_shards_by_default_and_prints_the_sizes_of_the_most(self) -> None:
        app = make_app(self, [f"Case{index}" for index in range(12)])
        done = self.fleet("check", "--root", str(app))
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:12], [f"{total} shards: every test runs exactly once" for total in range(1, 13)])
        self.assertEqual(lines[12], "shard 1: 1 classes, 2 tests, about 1 test-seconds, longest class 1s")
        self.assertEqual(len(lines), 24)

    def test_check_fails_when_a_test_module_cant_be_imported(self) -> None:
        app = make_app(self)
        write(app, "tests/test_broken.py", "import a_package_this_python_lacks\n")
        done = self.fleet("check", "1", "--root", str(app))
        self.assertEqual(done.returncode, 1)
        self.assertIn("a_package_this_python_lacks", done.stderr)
        self.assertNotIn("exactly once", done.stdout)

    def test_check_fails_when_there_are_no_tests(self) -> None:
        app = make_app(self, ())
        done = self.fleet("check", "1", "--root", str(app))
        self.assertEqual((done.returncode, done.stderr), (1, "fleet shard-tests: no tests found in tests/\n"))

    def test_without_the_library_the_run_says_which_python_it_is(self) -> None:
        done = self.fleet("run", "1", "1", "--root", str(make_app(self)), "--", "-s", "tests", PYTHONPATH="")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stderr, f"fleet shard-tests: {sys.executable} has no unittest_parallel: run this with the app's own Python\n")

    def test_a_bad_argument_is_refused(self) -> None:
        app = make_app(self)
        write(app, "weights.json", '["not", "weights"]')
        for argv in (["run", "0", "3", "--root", str(app)], ["run", "4", "3", "--root", str(app)], ["run", "1", "3"],
                     ["run", "1", "3", "--root", str(app / "missing")], ["check", "0", "--root", str(app)],
                     ["check", "--root", str(app), "--split-from", "-1"], ["check", "1", "--root", str(app), "--weights", "weights.json"],
                     ["run", "1", "1", "--root", str(app), "-s", "tests"], ["covered", str(app), "--total", "0"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.fleet(*argv).returncode, 2)

    def test_jobs_follow_the_cpus(self) -> None:
        self.assertEqual([shard_tests.jobs(cpus) for cpus in (1, 2, 8, 64)], [4, 4, 8, 16])
        with mock.patch.object(shard_tests, "cpus", return_value=8):
            self.assertEqual(quietly(["jobs"]), (0, "8\n"))


if __name__ == "__main__":
    unittest.main()
