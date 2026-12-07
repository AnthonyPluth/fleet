import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from fake_gh import REPO, SHA, Fake

from fleet_tools import gh

RUNS = f"GET repos/{REPO}/actions/runs?head_sha={SHA}&per_page=100"
CHECKS = f"GET repos/{REPO}/commits/{SHA}/check-runs?per_page=100"
STATUS = f"GET repos/{REPO}/commits/{SHA}/status?per_page=100"
PULL = f"GET repos/{REPO}/pulls/7"
LOG = """2026-12-07T10:00:00.0000000Z Current runner version: '2.330.0'
2026-12-07T10:00:01.0000000Z ##[group]Run actions/checkout@0123456789abcdef0123456789abcdef01234567
2026-12-07T10:00:01.1000000Z with:
2026-12-07T10:00:01.2000000Z ##[endgroup]
2026-12-07T10:00:02.0000000Z Syncing repository: example/app
2026-12-07T10:00:03.0000000Z ##[group]Run make check
2026-12-07T10:00:03.1000000Z make check
2026-12-07T10:00:03.2000000Z shell: /usr/bin/bash -e {0}
2026-12-07T10:00:03.3000000Z ##[endgroup]
2026-12-07T10:00:04.0000000Z poetry run ruff check .
2026-12-07T10:00:04.5000000Z All checks passed!
2026-12-07T10:00:05.0000000Z poetry run python -m unittest discover tests
2026-12-07T10:00:09.0000000Z ======================================================================
2026-12-07T10:00:09.0000000Z FAIL: test_it (tests.test_app.AppTest.test_it)
2026-12-07T10:00:09.0000000Z ----------------------------------------------------------------------
2026-12-07T10:00:09.0000000Z Traceback (most recent call last):
2026-12-07T10:00:09.0000000Z   File "/home/runner/work/app/app/tests/test_app.py", line 9, in test_it
2026-12-07T10:00:09.0000000Z     self.assertEqual(1, 2)
2026-12-07T10:00:09.0000000Z AssertionError: 1 != 2
2026-12-07T10:00:09.0000000Z
2026-12-07T10:00:09.0000000Z ----------------------------------------------------------------------
2026-12-07T10:00:09.0000000Z Ran 120 tests in 3.100s
2026-12-07T10:00:09.0000000Z
2026-12-07T10:00:09.0000000Z FAILED (failures=1)
2026-12-07T10:00:09.1000000Z make: *** [Makefile:40: test] Error 1
2026-12-07T10:00:09.2000000Z ##[error]Process completed with exit code 2.
2026-12-07T10:00:10.0000000Z Post job cleanup.
2026-12-07T10:00:10.1000000Z ##[group]Run some cleanup that mentions FAILED (nothing)
2026-12-07T10:00:10.2000000Z Cleaning up orphan processes
"""


def run(number: int, name: str, status: str, conclusion: str | None, created: str = "2026-12-07T10:00:00Z",
        workflow: int | None = None) -> dict[str, Any]:
    return {"id": number, "name": name, "workflow_id": workflow or number, "event": "pull_request", "status": status,
            "conclusion": conclusion, "created_at": created}


def check(number: int, name: str, slug: str, status: str, conclusion: str | None, **output: str) -> dict[str, Any]:
    return {"id": number, "name": name, "app": {"slug": slug}, "status": status, "conclusion": conclusion,
            "output": output}


def failing() -> dict[str, Any]:
    return {
        PULL: {"number": 7, "head": {"sha": SHA}},
        RUNS: {"total_count": 4, "workflow_runs": [
            run(11, "fleet CI", "completed", "failure", "2026-12-07T10:00:00Z", workflow=1),
            run(10, "fleet CI", "completed", "failure", "2026-12-07T09:00:00Z", workflow=1),
            run(12, "Release check", "completed", "success"),
            run(13, "Self-test", "in_progress", None),
        ]},
        f"GET repos/{REPO}/actions/runs/11/jobs?per_page=100": {"total_count": 2, "jobs": [
            {"id": 111, "name": "check", "status": "completed", "conclusion": "failure",
             "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "make check", "conclusion": "failure"}]},
            {"id": 112, "name": "other", "status": "completed", "conclusion": "cancelled", "steps": []},
            {"id": 113, "name": "lint", "status": "completed", "conclusion": "success", "steps": []},
        ]},
        f"GET repos/{REPO}/actions/runs/13/jobs?per_page=100": {"total_count": 1, "jobs": [
            {"id": 131, "name": "self-test", "status": "in_progress", "conclusion": None, "steps": []}]},
        f"GET repos/{REPO}/actions/jobs/111/logs": {"__text__": LOG},
        CHECKS: {"total_count": 3, "check_runs": [
            check(111, "check", "github-actions", "completed", "failure"),
            check(901, "CodeQL", "github-advanced-security", "completed", "failure", title="1 new alert",
                  summary="A new alert:\n\nSQL injection in app/db.py"),
            check(902, "codecov/patch", "codecov", "completed", "success"),
        ]},
        STATUS: {"state": "failure", "statuses": [
            {"context": "Merge gate", "state": "failure", "description": "Failed: 1 open P1|P2 review comment"},
            {"context": "Second review", "state": "success", "description": "Not risky"},
        ]},
    }


def passing() -> dict[str, Any]:
    return {
        PULL: {"number": 7, "head": {"sha": SHA}},
        RUNS: {"workflow_runs": [run(12, "Release check", "completed", "success"), run(14, "Docs", "completed", "skipped")]},
        CHECKS: {"check_runs": [check(902, "codecov/patch", "codecov", "completed", "neutral")]},
        STATUS: {"state": "success", "statuses": [{"context": "Merge gate", "state": "success", "description": "Passed"}]},
    }


def running() -> dict[str, Any]:
    return {
        PULL: {"number": 7, "head": {"sha": SHA}},
        RUNS: {"workflow_runs": [run(12, "Release check", "completed", "success"), run(13, "Self-test", "queued", None)]},
        f"GET repos/{REPO}/actions/runs/13/jobs?per_page=100": {"jobs": []},
        CHECKS: {"check_runs": [check(903, "CodeQL", "github-advanced-security", "in_progress", None)]},
        STATUS: {"state": "pending", "statuses": [{"context": "Merge gate", "state": "pending", "description": "Waiting"}]},
    }


class CiWhyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = Fake(self)

    def test_failing_jobs_checks_and_statuses_with_only_the_useful_log_lines(self) -> None:
        code, out, err = self.fake.main(failing(), "ci-why", "7", "--repo", REPO)
        self.assertEqual(code, 1, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], f"{REPO}@0123456 (#7): 4 failing: fleet CI / check, fleet CI / other, CodeQL, "
                                   "Merge gate; still running: Self-test")
        self.assertEqual(lines[1], "FAILED job: fleet CI / check (job 111): failure; step 'make check' failed")
        self.assertEqual(lines[2:12], [
            "  FAIL: test_it (tests.test_app.AppTest.test_it)",
            "  Traceback (most recent call last):",
            '    File "/home/runner/work/app/app/tests/test_app.py", line 9, in test_it',
            "      self.assertEqual(1, 2)",
            "  AssertionError: 1 != 2",
            "  Ran 120 tests in 3.100s",
            "  FAILED (failures=1)",
            "  make: *** [Makefile:40: test] Error 1",
            "  ##[error]Process completed with exit code 2.",
            "FAILED job: fleet CI / other (job 112): cancelled",
        ])
        self.assertEqual(lines[12:], [
            "FAILED check: CodeQL (check run 901, github-advanced-security): failure",
            "  1 new alert",
            "  A new alert:",
            "  SQL injection in app/db.py",
            "FAILED status: Merge gate (failure): Failed: 1 open P1|P2 review comment",
        ])
        for noise in ("Post job cleanup", "shell:", "Syncing", "All checks passed", "cleanup that mentions"):
            self.assertNotIn(noise, out)
        called = [call["call"] for call in self.fake.calls()]
        self.assertNotIn(f"GET repos/{REPO}/actions/runs/10/jobs?per_page=100", called)
        self.assertNotIn(f"GET repos/{REPO}/actions/runs/12/jobs?per_page=100", called)
        self.assertNotIn(f"GET repos/{REPO}/actions/jobs/112/logs", called)

    def test_the_log_excerpt_is_capped(self) -> None:
        answers = failing()
        noisy = "".join(f"2026-12-07T10:00:05.0000000Z app/m{n}.py:1: error: bad  [misc]\n" for n in range(80))
        answers[f"GET repos/{REPO}/actions/jobs/111/logs"] = {
            "__text__": f"2026-12-07T10:00:03.0000000Z ##[group]Run make lint\n{noisy}2026-12-07T10:00:09Z ##[error]Process completed with exit code 1.\n"}
        code, out, _ = self.fake.main(answers, "ci-why", "7", "--repo", REPO, "--max-lines", "10")
        self.assertEqual(code, 1)
        lines = out.splitlines()
        start = lines.index("FAILED job: fleet CI / check (job 111): failure; step 'make check' failed")
        excerpt = lines[start + 1:lines.index("FAILED job: fleet CI / other (job 112): cancelled")]
        self.assertEqual(len(excerpt), 11)
        self.assertIn("  … 71 more lines dropped (--max-lines 10) …", excerpt)
        self.assertEqual(excerpt[-1], "  ##[error]Process completed with exit code 1.")

    def test_a_step_whose_only_error_is_its_exit_code_shows_its_last_lines(self) -> None:
        answers = failing()
        answers[f"GET repos/{REPO}/actions/jobs/111/logs"] = {"__text__": "\n".join(f"2026-12-07T10:00:0{n}.0000000Z {line}" for n, line in enumerate((
            "##[group]Run poetry install --no-root", "poetry install --no-root", "##[endgroup]",
            "Creating virtualenv app in /home/runner/work/app/app/.venv", "Installing dependencies from lock file", "",
            "pyproject.toml changed significantly since poetry.lock was last generated. Run `poetry lock` to fix the lock file.",
            "##[error]Process completed with exit code 1.", "##[end-action id=__run_3;outcome=failure]",
            "##[group]Run docker rm -f app-test-pg")))}
        code, out, _ = self.fake.main(answers, "ci-why", "7", "--repo", REPO)
        self.assertEqual(code, 1)
        lines = out.splitlines()
        start = lines.index("FAILED job: fleet CI / check (job 111): failure; step 'make check' failed")
        self.assertEqual(lines[start + 1:start + 5], [
            "  Creating virtualenv app in /home/runner/work/app/app/.venv",
            "  Installing dependencies from lock file",
            "  pyproject.toml changed significantly since poetry.lock was last generated. Run `poetry lock` to fix the lock file.",
            "  ##[error]Process completed with exit code 1.",
        ])
        self.assertEqual(lines[start + 5], "FAILED job: fleet CI / other (job 112): cancelled")

    def test_all_passed_is_one_line(self) -> None:
        code, out, _ = self.fake.main(passing(), "ci-why", "7", "--repo", REPO)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"{REPO}@0123456 (#7): all passed (4 workflow runs, check runs and statuses)\n")
        self.assertFalse([call for call in self.fake.calls() if "/jobs" in call["call"]])

    def test_nothing_failed_yet_says_what_is_still_running(self) -> None:
        code, out, _ = self.fake.main(running(), "ci-why", "--sha", SHA, "--repo", REPO)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"{REPO}@0123456: nothing failed yet; still running: Self-test, CodeQL, Merge gate\n")
        self.assertNotIn(PULL, [call["call"] for call in self.fake.calls()])

    def test_a_commit_nothing_reported_on(self) -> None:
        answers: dict[str, Any] = {RUNS: {"workflow_runs": []}, CHECKS: {"check_runs": []}, STATUS: {"statuses": []}}
        code, out, _ = self.fake.main(answers, "ci-why", "--sha", SHA, "--repo", REPO)
        self.assertEqual((code, out), (0, f"{REPO}@0123456: nothing has reported on this commit yet\n"))

    def test_an_unreadable_log_is_said_and_the_rest_still_reported(self) -> None:
        answers = failing()
        del answers[f"GET repos/{REPO}/actions/jobs/111/logs"]
        code, out, _ = self.fake.main(answers, "ci-why", "7", "--repo", REPO)
        self.assertEqual(code, 1)
        self.assertIn("  (its log can't be read: `gh api repos/example/app/actions/jobs/111/logs` (GET) failed: ", out)
        self.assertIn("FAILED status: Merge gate", out)

    def test_usage_and_gh_errors_exit_2(self) -> None:
        for argv in (["ci-why"], ["ci-why", "7", "--sha", SHA], ["ci-why", "--sha", "abc123"], ["ci-why", "7", "--repo", "nope"]):
            with self.subTest(argv=argv):
                code, out, err = self.fake.main({}, *argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue(err.startswith("fleet ci-why: "), err)
        code, _, err = self.fake.main({}, "ci-why", "7", "--repo", REPO)
        self.assertEqual(code, 2)
        self.assertIn("HTTP 404", err)


class RepositoryTest(unittest.TestCase):
    def test_the_repository_comes_from_origins_url(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            for url in ("https://github.com/example/app", "https://github.com/example/app.git", "git@github.com:example/app.git",
                        "ssh://git@github.com/example/app.git", "http://local_proxy@127.0.0.1:41234/git/example/app"):
                with self.subTest(url=url):
                    subprocess.run(["git", "remote", "remove", "origin"], cwd=root, capture_output=True, check=False)
                    subprocess.run(["git", "remote", "add", "origin", url], cwd=root, check=True)
                    self.assertEqual(gh.repository(root), REPO)
            subprocess.run(["git", "remote", "remove", "origin"], cwd=root, check=True)
            with self.assertRaises(gh.GhError):
                gh.repository(root)
        self.assertEqual(gh.repository(Path("/"), "other/repo"), "other/repo")

    def test_pages_are_joined(self) -> None:
        self.assertEqual(gh.combine({"total_count": 2, "jobs": [1], "x": {"nodes": [1]}},
                                    {"total_count": 2, "jobs": [2], "x": {"nodes": [2]}}),
                         {"total_count": 2, "jobs": [1, 2], "x": {"nodes": [1, 2]}})
        self.assertEqual(gh.documents('[1]\n[2] {"a": 1}'), [[1], [2], {"a": 1}])


if __name__ == "__main__":
    unittest.main()
