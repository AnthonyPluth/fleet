import contextlib
import io
import json
import os
import sys
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from consumers import temporary

from fleet_tools import cli, test_results

AWKWARD = """<a href="x">\t'b' & ]]> &amp; <!-- é \U0001f600\nthe next line"""


class Samples:
    class Outcomes(unittest.TestCase):
        def test_error(self) -> None:
            raise ValueError("an error \x1b[31min red\x1b[0m")

        @unittest.expectedFailure
        def test_expected(self) -> None:
            self.fail("expected")

        def test_failure(self) -> None:
            self.fail("a failure")

        def test_skip(self) -> None:
            self.skipTest("a reason")

        def test_success(self) -> None:
            pass

        @unittest.expectedFailure
        def test_unexpected(self) -> None:
            pass

    class Parts(unittest.TestCase):
        def tearDown(self) -> None:
            if self._testMethodName == "test_failure_then_error":
                raise ValueError("while tidying")

        def test_failure_then_error(self) -> None:
            self.fail("first")

        def test_one_subtest_errors(self) -> None:
            for number in range(3):
                with self.subTest(number=number):
                    self.assertNotEqual(number, 0, "wrong")
                    if number == 1:
                        raise ValueError("broken")

        def test_one_subtest_fails(self) -> None:
            for number in range(3):
                with self.subTest(number=number):
                    self.assertNotEqual(number, 1, "wrong")

        def test_one_subtest_skips(self) -> None:
            for number in range(3):
                with self.subTest(number=number):
                    if number == 1:
                        self.skipTest("not here")

    class Awkward(unittest.TestCase):
        def test_skip(self) -> None:
            self.skipTest(AWKWARD)

    class NoSetUp(unittest.TestCase):
        @classmethod
        def setUpClass(cls) -> None:
            raise ValueError("no database")

        def test_never(self) -> None:
            pass


def run_class(result: type[test_results.JUnitResult | test_results.TimingResult], tests: type[unittest.TestCase], **variables: str) -> str:
    printed = io.StringIO()
    suite = unittest.TestLoader().loadTestsFromTestCase(tests)
    with mock.patch.dict(os.environ, variables), contextlib.redirect_stderr(printed):
        unittest.TextTestRunner(resultclass=result).run(suite)
    return printed.getvalue()


def outcomes(suite: ET.Element) -> dict[str, list[str]]:
    return {case.attrib["name"]: [child.tag for child in case] for case in suite}


class JUnitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = temporary(self) / "junit"

    def junit(self, tests: type[unittest.TestCase], **variables: str) -> ET.Element:
        self.printed = run_class(test_results.JUnitResult, tests, JUNIT_DIR=str(self.directory), **variables)
        (path,) = self.directory.glob("*.xml")
        return ET.parse(path).getroot()

    def test_the_junit_file_has_each_outcome(self) -> None:
        suite = self.junit(Samples.Outcomes, JUNIT_SUITE="example")
        self.assertEqual(suite.tag, "testsuite")
        self.assertEqual(suite.attrib, {"name": "example", "tests": "6", "failures": "2", "errors": "1", "skipped": "1"})
        self.assertEqual(outcomes(suite), {"test_error": ["error"], "test_expected": [], "test_failure": ["failure"],
                                           "test_skip": ["skipped"], "test_success": [], "test_unexpected": ["failure"]})
        self.assertEqual({case.attrib["classname"] for case in suite}, {f"{__name__}.Samples.Outcomes"})
        self.assertEqual([case.attrib["message"] for case in suite.iter("skipped")], ["a reason"])
        self.assertIn("AssertionError: a failure", suite.findtext("testcase/failure") or "")
        for case in suite:
            self.assertRegex(case.attrib["time"], r"^0\.\d{3}$")

    def test_text_an_xml_file_cant_hold_doesnt_break_the_file(self) -> None:
        self.assertIn("ValueError: an error ?[31min red?[0m", self.junit(Samples.Outcomes).findtext("testcase/error") or "")
        allowed = "\t\n\r ~\x7f\x85\xa0\ud7ff\ue000\ufffd\U00010000\U0010ffff"
        refused = "\x00\x08\x0b\x0c\x0e\x1b\x1f\ud800\udfff\ufffe\uffff"
        self.assertEqual(test_results.xml_text(allowed + refused), allowed + "?" * len(refused))
        ET.fromstring(f"<a>{test_results.xml_text(allowed + refused)}</a>".encode())

    def test_markup_and_line_ends_read_back_as_they_were(self) -> None:
        suite = self.junit(Samples.Awkward, JUNIT_SUITE=AWKWARD)
        self.assertEqual(suite.attrib["name"], AWKWARD)
        (skipped,) = suite.iter("skipped")
        self.assertEqual((skipped.text, skipped.attrib["message"]), (AWKWARD, AWKWARD.splitlines()[0]))

    def test_a_test_is_one_case_whatever_its_parts_did(self) -> None:
        suite = self.junit(Samples.Parts)
        self.assertEqual(outcomes(suite), {"test_failure_then_error": ["error"], "test_one_subtest_errors": ["error"],
                                           "test_one_subtest_fails": ["failure"], "test_one_subtest_skips": ["skipped"]})
        self.assertEqual((suite.attrib["tests"], suite.attrib["errors"], suite.attrib["failures"]), ("4", "2", "1"))
        text = {case.attrib["name"]: "".join(case.itertext()) for case in suite}
        self.assertIn("AssertionError: first", text["test_failure_then_error"])
        self.assertIn("ValueError: while tidying", text["test_failure_then_error"])
        self.assertIn("ValueError: broken", text["test_one_subtest_errors"])

    def test_a_class_that_couldnt_start_is_an_error_that_took_no_time(self) -> None:
        (case,) = self.junit(Samples.NoSetUp)
        self.assertEqual((case.attrib["name"], case.attrib["time"]), (f"setUpClass ({__name__}.Samples.NoSetUp)", "0.000"))
        self.assertIn("ValueError: no database", case.findtext("error") or "")

    def test_the_suite_has_a_name_without_the_variable(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("JUNIT_SUITE", None)
            self.assertEqual(self.junit(Samples.Outcomes).attrib["name"], "tests")

    def test_nothing_is_written_without_a_directory(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("JUNIT_DIR", None)
            run_class(test_results.JUnitResult, Samples.Outcomes)
        self.assertFalse(self.directory.exists())


class PrintedTest(unittest.TestCase):
    def test_a_failure_is_printed(self) -> None:
        for result in (test_results.JUnitResult, test_results.TimingResult):
            with self.subTest(result=result.__name__):
                printed = run_class(result, Samples.Outcomes)
                self.assertIn("AssertionError: a failure", printed)
                self.assertIn("ValueError: an error", printed)
                self.assertIn("FAILED (failures=1, errors=1, skipped=1, expected failures=1, unexpected successes=1)", printed)


class TimingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = temporary(self) / "timings"

    def timings(self, tests: type[unittest.TestCase]) -> dict[str, object]:
        run_class(test_results.TimingResult, tests, TIMINGS_DIR=str(self.directory))
        (path,) = self.directory.glob("*.json")
        data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def app(self, **counters: object) -> None:
        tests, shared = types.ModuleType("tests"), types.ModuleType("tests.shared")
        vars(shared).update(counters)
        patched = mock.patch.dict(sys.modules, {"tests": tests, "tests.shared": shared})
        patched.start()
        self.addCleanup(patched.stop)

    def test_timings_without_the_apps_phases(self) -> None:
        for shared in (False, True):
            with self.subTest(shared=shared):
                if shared:
                    self.app()
                data = self.timings(Samples.Outcomes)
                self.assertEqual((data["phases"], data["ended"]), ({}, 0))
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["test-timings", str(self.directory)]), 0)
                self.assertIn("6 tests, ", out.getvalue())
                self.assertIn(f"{__name__}.Samples.Outcomes.test_failure", out.getvalue())
                for path in self.directory.iterdir():
                    path.unlink()

    def test_the_apps_phases_are_what_this_run_added(self) -> None:
        phases, ended = {"schema": 5.0}, [2]
        self.app(PHASES=phases, ENDED=ended)

        class Counted(unittest.TestCase):
            @classmethod
            def setUpClass(cls) -> None:
                phases["schema"] += 1.0

            def test_adds(self) -> None:
                phases["schema"] += 0.5
                phases["clean"] = 0.25
                ended[0] += 1

        data = self.timings(Counted)
        self.assertEqual((data["phases"], data["ended"]), ({"schema": 1.5, "clean": 0.25}, 1))
        tests = data["tests"]
        assert isinstance(tests, list)
        self.assertEqual([(test["test"], test["phases"]) for test in tests], [("test_adds", {"schema": 0.5, "clean": 0.25})])

    def test_an_app_whose_shared_module_is_broken_is_told(self) -> None:
        root = temporary(self)
        (root / "tests").mkdir()
        (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (root / "tests" / "shared.py").write_text("import a_package_this_python_lacks\n", encoding="utf-8")
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(root), *sys.path]):
            sys.modules.pop("tests", None)
            sys.modules.pop("tests.shared", None)
            with self.assertRaises(ModuleNotFoundError) as raised:
                test_results.TimingResult(sys.stderr, True, 1)
        self.assertEqual(raised.exception.name, "a_package_this_python_lacks")


class StandardLibraryTest(unittest.TestCase):
    def test_neither_class_needs_unittest_parallel(self) -> None:
        self.assertNotIn("unittest_parallel", Path(test_results.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
