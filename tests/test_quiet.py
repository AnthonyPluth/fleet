import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fleet_tools import cli, quiet

UNITTEST = """test_error (test_x.T.test_error) ... ERROR
test_fail (test_x.T.test_fail) ... FAIL
test_ok (test_x.T.test_ok) ... noise noise noise noise noise
ok

======================================================================
ERROR: test_error (test_x.T.test_error)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/app/tests/test_x.py", line 13, in test_error
    raise ValueError("boom")
ValueError: boom

======================================================================
FAIL: test_fail (test_x.T.test_fail)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/app/tests/test_x.py", line 10, in test_fail
    self.assertEqual(1, 2)
AssertionError: 1 != 2

----------------------------------------------------------------------
Ran 3 tests in 0.002s

FAILED (failures=1, errors=1)
"""

PYTEST = """============================= test session starts ==============================
collected 2 items

tests/test_a.py .F                                                       [100%]

=================================== FAILURES ===================================
__________________________________ test_fail ___________________________________

    def test_fail():
>       assert 1 == 2
E       assert 1 == 2

tests/test_a.py:5: AssertionError
=========================== short test summary info ============================
FAILED tests/test_a.py::test_fail - assert 1 == 2
========================= 1 failed, 1 passed in 0.01s ==========================
"""

VITEST = """ RUN  v3.2.4 /app/frontend

 ✓ src/lib/ok.test.ts (1 test) 2ms
 \u276f src/lib/math.test.ts (2 tests | 1 failed) 5ms
   ✓ math > adds 1ms
   \u00d7 math > subtracts 3ms
     → expected 1 to be 2 // Object.is equality

⎯⎯⎯⎯⎯⎯⎯ Failed Tests 1 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  src/lib/math.test.ts > math > subtracts
AssertionError: expected 1 to be 2 // Object.is equality

- Expected
+ Received

 \u276f src/lib/math.test.ts:9:21
      8|   it("subtracts", () => {
      9|     expect(3 - 2).toBe(2);
       |                   ^

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[1/1]⎯

 Test Files  1 failed | 1 passed (2)
      Tests  1 failed | 2 passed (3)
   Start at  10:00:00
   Duration  1.20s
"""

RUFF = """I001 [*] Import block is un-sorted or un-formatted
 --> app/bad.py:1:1
  |
1 | import os
  | ^^^^^^^^^
2 | x: int = "a"
  |
help: Organize imports

F401 [*] `os` imported but unused
 --> app/bad.py:1:8
  |
1 | import os
  |        ^^
  |
help: Remove unused import: `os`

Found 2 errors.
[*] 2 fixable with the `--fix` option.
"""

RUFF_CONCISE = """app/bad.py:1:8: F401 [*] `os` imported but unused
Found 1 error.
"""

MYPY = """app/bad.py:2: error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]
app/bad.py:9:5: note: Revealed type is "builtins.int"
Found 1 error in 1 file (checked 12 source files)
"""

ESLINT = """
/app/frontend/src/lib/a.ts
   3:7  error    'unused' is assigned a value but never used  @typescript-eslint/no-unused-vars
  10:1  warning  Unexpected console statement                no-console

/app/frontend/src/lib/b.ts
  1:1  warning  Unexpected console statement  no-console

✖ 3 problems (1 error, 2 warnings)
"""

SVELTE_CHECK = """====================================
Loading svelte-check in workspace: /app/frontend
Getting Svelte diagnostics...

/app/frontend/src/routes/+page.svelte:12:5
Error: Type 'string' is not assignable to type 'number'. (ts)
  let count: number = "x";

/app/frontend/src/routes/+page.svelte:20:1
Warn: Unused CSS selector "p" (svelte)

====================================
svelte-check found 1 error and 1 warning in 1 file
"""


def filtered(text: str, max_lines: int = quiet.MAX_LINES) -> list[str]:
    return quiet.excerpt(quiet.clean(text), max_lines)


class FilterTest(unittest.TestCase):
    def test_unittest_keeps_each_failure_and_the_summary(self) -> None:
        shown = filtered(UNITTEST)
        self.assertEqual(shown[0], "ERROR: test_error (test_x.T.test_error)")
        self.assertIn("ValueError: boom", shown)
        self.assertIn("FAIL: test_fail (test_x.T.test_fail)", shown)
        self.assertIn("AssertionError: 1 != 2", shown)
        self.assertEqual(shown[-2:], ["Ran 3 tests in 0.002s", "FAILED (failures=1, errors=1)"])
        self.assertFalse([line for line in shown if "noise" in line or line.startswith(("===", "---"))])

    def test_pytest_keeps_the_assertion_and_the_summary(self) -> None:
        shown = filtered(PYTEST)
        for line in ("E       assert 1 == 2", "tests/test_a.py:5: AssertionError",
                     "FAILED tests/test_a.py::test_fail - assert 1 == 2"):
            self.assertIn(line, shown)
        self.assertTrue(shown[-1].startswith("=") and "1 failed, 1 passed" in shown[-1])
        self.assertFalse([line for line in shown if "test session starts" in line or "collected" in line])

    def test_vitest_keeps_the_failing_test_and_its_counts(self) -> None:
        shown = filtered(VITEST)
        self.assertIn(" FAIL  src/lib/math.test.ts > math > subtracts", shown)
        self.assertIn("AssertionError: expected 1 to be 2 // Object.is equality", shown)
        self.assertIn("   \u00d7 math > subtracts 3ms", shown)
        self.assertIn(" Test Files  1 failed | 1 passed (2)", shown)
        self.assertIn("      Tests  1 failed | 2 passed (3)", shown)
        self.assertFalse([line for line in shown if "✓" in line or "Duration" in line or "RUN" in line])

    def test_ruff_keeps_the_rules_their_places_and_the_count(self) -> None:
        shown = filtered(RUFF)
        self.assertEqual(shown, ["I001 [*] Import block is un-sorted or un-formatted", " --> app/bad.py:1:1",
                                 "help: Organize imports", "F401 [*] `os` imported but unused", " --> app/bad.py:1:8",
                                 "help: Remove unused import: `os`", "Found 2 errors."])
        self.assertEqual(filtered(RUFF_CONCISE), RUFF_CONCISE.splitlines())

    def test_mypy_keeps_errors_notes_and_the_count(self) -> None:
        self.assertEqual(filtered(MYPY), MYPY.splitlines())

    def test_eslint_keeps_errors_with_their_file_and_drops_warnings(self) -> None:
        self.assertEqual(filtered(ESLINT), [
            "/app/frontend/src/lib/a.ts",
            "   3:7  error    'unused' is assigned a value but never used  @typescript-eslint/no-unused-vars",
            "✖ 3 problems (1 error, 2 warnings)"])

    def test_svelte_check_keeps_errors_with_their_place_and_drops_warnings(self) -> None:
        self.assertEqual(filtered(SVELTE_CHECK), [
            "/app/frontend/src/routes/+page.svelte:12:5",
            "Error: Type 'string' is not assignable to type 'number'. (ts)",
            "svelte-check found 1 error and 1 warning in 1 file"])

    def test_colours_and_carriage_returns_are_cleaned(self) -> None:
        text = "\x1b[31mapp/bad.py:2: error: bad  [misc]\x1b[0m\nprogress 10%\rprogress 100%\r\n"
        self.assertEqual(quiet.clean(text), ["app/bad.py:2: error: bad  [misc]", "progress 100%"])

    def test_output_without_a_known_pattern_shows_its_last_lines(self) -> None:
        lines = [f"line {number}" for number in range(1, 101)]
        shown = quiet.excerpt(lines, quiet.MAX_LINES)
        self.assertEqual(shown[0], "(no known failure pattern; the last 40 of 100 lines)")
        self.assertEqual(shown[1:], lines[-40:])
        self.assertEqual(quiet.excerpt(lines[:10], quiet.MAX_LINES), lines[:10])
        self.assertEqual(quiet.excerpt(lines, 5)[1:], lines[-5:])

    def test_the_cap_keeps_the_start_and_the_end_and_says_how_many_were_dropped(self) -> None:
        lines = [f"app/m{number}.py:1: error: bad  [misc]" for number in range(200)]
        shown = quiet.excerpt(lines, 20)
        self.assertEqual(len(shown), 21)
        self.assertEqual(shown[:15], lines[:15])
        self.assertEqual(shown[15], "… 180 more lines dropped (--max-lines 20) …")
        self.assertEqual(shown[16:], lines[-5:])

    def test_long_lines_are_cut(self) -> None:
        shown = quiet.excerpt(["x" * 5000], 10)
        self.assertEqual(len(shown[0]), quiet.WIDTH + 2)

    def test_an_error_line_that_is_not_a_unittest_header_stays_one_line(self) -> None:
        lines = ["#12 exporting layers", "ERROR: failed to build: exit code: 1", "##[group]Reference", "builder-1/abc",
                 "##[endgroup]", "Build summary supported!"]
        self.assertEqual(quiet.useful(lines), ["ERROR: failed to build: exit code: 1"])

    def test_a_weak_match_alone_falls_back_to_the_last_lines(self) -> None:
        lines = ["Installing dependencies", "", "the lock file is out of date", "##[error]Process completed with exit code 1."]
        weak = re.compile(r"^##\[error\]Process completed")
        self.assertEqual(quiet.excerpt(lines, 10), ["##[error]Process completed with exit code 1."])
        self.assertEqual(quiet.excerpt(lines, 10, weak=weak), [line for line in lines if line])


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        patcher = mock.patch.object(tempfile, "tempdir", str(self.tmp))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_quiet(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["quiet", *argv])
        return code, out.getvalue()

    def test_a_passing_command_prints_one_line_and_saves_nothing(self) -> None:
        code, out = self.run_quiet("--", sys.executable, "-c", "print('lots of output\\n' * 500)")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^ok: \S+ -c .* \(\d+\.\ds\)\n$")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_failing_command_prints_why_saves_everything_and_exits_with_its_code(self) -> None:
        script = ("import sys\nprint('collecting')\nprint('app/bad.py:2: error: bad  [misc]', flush=True)\n"
                  "print('Found 1 error in 1 file (checked 3 source files)', file=sys.stderr, flush=True)\nsys.exit(3)")
        code, out = self.run_quiet("--", sys.executable, "-c", script)
        self.assertEqual(code, 3)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("FAILED (exit 3): "), lines[0])
        self.assertEqual(lines[1:3], ["app/bad.py:2: error: bad  [misc]", "Found 1 error in 1 file (checked 3 source files)"])
        self.assertTrue(lines[3].startswith("full output (3 lines): "), lines[3])
        saved = Path(lines[3].split(": ", 1)[1])
        self.assertEqual(saved.parent, self.tmp)
        self.assertEqual(saved.read_text(encoding="utf-8").splitlines()[0], "collecting")
        self.assertEqual(len(lines), 4)

    def test_stdout_and_stderr_share_one_pipe_in_the_order_they_were_written(self) -> None:
        script = ("import sys\nfor n in range(20):\n    stream = sys.stderr if n % 2 else sys.stdout\n"
                  "    print(f'app/m{n}.py:1: error: bad  [misc]', file=stream, flush=True)\nsys.exit(1)")
        code, out = self.run_quiet("--", sys.executable, "-c", script)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[1:21], [f"app/m{n}.py:1: error: bad  [misc]" for n in range(20)])

    def test_max_lines_caps_the_failure_output(self) -> None:
        script = "import sys\nfor n in range(50): print(f'app/m{n}.py:1: error: bad  [misc]')\nsys.exit(1)"
        code, out = self.run_quiet("--max-lines", "8", "--", sys.executable, "-c", script)
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1 + 8 + 1 + 1)
        self.assertIn("… 42 more lines dropped (--max-lines 8) …", lines)

    def test_a_missing_command_fails_with_127(self) -> None:
        code, out = self.run_quiet("--", str(self.tmp / "no-such-command"))
        self.assertEqual(code, 127)
        self.assertTrue(out.startswith("FAILED (exit 127): "))

    def test_no_command_is_a_usage_error(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.run_quiet("--")[0], 2)
        self.assertIn("name the command after --", err.getvalue())

    def test_capture_runs_a_function_quietly(self) -> None:
        def noisy() -> int:
            print("app/bad.py:2: error: bad  [misc]")
            print("on stderr", file=sys.stderr)
            return 1

        result = quiet.capture("noisy", noisy)
        self.assertEqual((result.code, result.output), (1, "app/bad.py:2: error: bad  [misc]\non stderr\n"))

        def broken() -> int:
            raise RuntimeError("it broke")

        crashed = quiet.capture("broken", broken)
        self.assertEqual(crashed.code, 1)
        self.assertIn("RuntimeError: it broke", crashed.output)


if __name__ == "__main__":
    unittest.main()
