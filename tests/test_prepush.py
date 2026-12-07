import argparse
import contextlib
import io
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fleet_tools import cli, drift, prepush
from fleet_tools.checks import runner

GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
TABLE = """
[tool.fleet.prepush]
commands = [
  "test -f pyproject.toml && echo lint is clean",
  "echo 'app/bad.py:2: error: Incompatible types  [assignment]'; echo 'Found 1 error in 1 file'; exit 1",
]
"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True,
                          env={**os.environ, **GIT_ENV}).stdout.strip()


class Consumer:
    def __init__(self, test: unittest.TestCase, table: str = "") -> None:
        directory = tempfile.TemporaryDirectory()
        test.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "app"
        self.root.mkdir()
        (self.root / "pyproject.toml").write_text(f'[project]\nname = "app"\n{table}', encoding="utf-8")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "chore: start")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(self.root, "checkout", "-q", "-b", "work")
        self.seen: dict[str, argparse.Namespace] = {}
        self.codes = {"checks": 0, "drift": 0}

    def fake(self, name: str, said: str) -> mock.Mock:
        def run(args: argparse.Namespace) -> int:
            self.seen[name] = args
            print(said)
            return self.codes[name]

        return mock.Mock(side_effect=run)

    def prepush(self, *argv: str, root: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(runner, "run", self.fake("checks", "Fleet checks passed: commit trailers.")), \
                mock.patch.object(drift, "run", self.fake("drift", "fleet drift: no drift.")), \
                mock.patch.object(tempfile, "tempdir", str(self.root.parent)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["prepush", "--root", str(root or self.root), *argv])
        return code, out.getvalue(), err.getvalue()


class StepsTest(unittest.TestCase):
    def test_without_the_table_it_runs_fleet_checks_and_drift_only(self) -> None:
        app = Consumer(self)
        code, out, _ = app.prepush()
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertRegex(lines[0], r"^ok: fleet checks --commits origin/main\.\.HEAD \(\d+\.\ds\)$")
        self.assertRegex(lines[1], r"^ok: fleet drift \(\d+\.\ds\)$")
        self.assertRegex(lines[2], r"^fleet prepush: all 2 steps passed \(\d+\.\ds\)$")
        self.assertEqual(app.seen["checks"].commits, "origin/main..HEAD")
        self.assertEqual(app.seen["checks"].root, app.root.resolve())
        self.assertIsNone(app.seen["checks"].pr_event)
        self.assertEqual(app.seen["drift"].root, app.root.resolve())

    def test_the_tables_commands_run_from_the_root_and_a_failure_shows_only_why(self) -> None:
        app = Consumer(self, TABLE)
        code, out, _ = app.prepush()
        self.assertEqual(code, 1, out)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("ok: fleet checks"))
        self.assertTrue(lines[1].startswith("ok: fleet drift"))
        self.assertTrue(lines[2].startswith("ok: test -f pyproject.toml && echo lint is clean ("), lines[2])
        self.assertTrue(lines[3].startswith("FAILED (exit 1): echo 'app/bad.py:2"), lines[3])
        self.assertNotIn("lint is clean\n", out)
        details = lines[lines.index("") + 1:]
        self.assertTrue(details[0].startswith("FAILED (exit 1): echo"))
        self.assertEqual(details[1:3], ["app/bad.py:2: error: Incompatible types  [assignment]", "Found 1 error in 1 file"])
        self.assertTrue(details[3].startswith("full output (2 lines): "))
        self.assertRegex(lines[-1], r"^fleet prepush: 1 of 4 steps failed \(\d+\.\ds\): echo 'app/bad\.py")

    def test_every_step_runs_even_after_one_fails(self) -> None:
        app = Consumer(self, TABLE)
        app.codes["checks"] = 1
        code, out, _ = app.prepush()
        self.assertEqual(code, 1)
        self.assertIn("drift", app.seen)
        self.assertIn("ok: test -f pyproject.toml", out)
        self.assertIn("FAILED (exit 1): fleet checks --commits origin/main..HEAD", out)
        self.assertIn("\nFleet checks passed: commit trailers.\n", out)
        self.assertIn("fleet prepush: 2 of 4 steps failed", out)

    def test_the_base_follows_origins_default_branch_or_the_flag(self) -> None:
        app = Consumer(self)
        git(app.root, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        git(app.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        app.prepush()
        self.assertEqual(app.seen["checks"].commits, "origin/trunk..HEAD")
        git(app.root, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        app.prepush()
        self.assertEqual(app.seen["checks"].commits, "origin/main..HEAD")
        app.prepush("--base", "main")
        self.assertEqual(app.seen["checks"].commits, "main..HEAD")

    def test_commands_that_are_not_a_list_of_strings_are_a_config_error(self) -> None:
        for table in ('[tool.fleet.prepush]\ncommands = "make lint"\n', '[tool.fleet.prepush]\ncommands = ["ok", 3]\n',
                      '[tool.fleet]\nprepush = "make lint"\n'):
            with self.subTest(table=table):
                app = Consumer(self, table)
                code, out, err = app.prepush()
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("fleet prepush: [tool.fleet.prepush]", err)

    def test_the_real_fleet_checks_and_drift_run_on_the_branch(self) -> None:
        app = Consumer(self)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(tempfile, "tempdir", str(app.root.parent)):
            code = cli.main(["prepush", "--root", str(app.root)])
        self.assertEqual(code, 1)
        self.assertIn("ok: fleet checks --commits origin/main..HEAD", out.getvalue())
        self.assertIn("FAILED (exit 1): fleet drift", out.getvalue())
        self.assertIn("AGENTS.md doesn't exist", out.getvalue())


class HookTest(unittest.TestCase):
    def test_it_installs_a_hook_that_runs_the_shim(self) -> None:
        app = Consumer(self)
        code, out, _ = app.prepush("--install-hook")
        self.assertEqual(code, 0)
        hook = app.root / ".git" / "hooks" / "pre-push"
        self.assertEqual(out, f"fleet prepush: installed the pre-push hook at {hook.resolve()}\n")
        self.assertIn(prepush.HOOK_MARK, hook.read_text(encoding="utf-8").splitlines())
        self.assertTrue(hook.stat().st_mode & stat.S_IXUSR)
        self.assertEqual(app.seen, {})
        shim = app.root / "tools" / "fleet"
        shim.parent.mkdir()
        shim.write_text('#!/bin/sh\necho "shim $*" > "$(dirname "$0")/ran"\n', encoding="utf-8")
        shim.chmod(0o755)
        subprocess.run([str(hook), "origin", "https://example.invalid/app"], cwd=app.root / "tools", check=True,
                       stdin=subprocess.DEVNULL)
        self.assertEqual((app.root / "tools" / "ran").read_text(encoding="utf-8"), "shim prepush\n")

    def test_installing_again_keeps_or_updates_its_own_hook(self) -> None:
        app = Consumer(self)
        app.prepush("--install-hook")
        code, out, _ = app.prepush("--install-hook")
        self.assertEqual(code, 0)
        self.assertIn("already installed", out)
        hook = app.root / ".git" / "hooks" / "pre-push"
        hook.write_text(f"#!/bin/sh\n{prepush.HOOK_MARK}\necho an older one\n", encoding="utf-8")
        code, out, _ = app.prepush("--install-hook")
        self.assertEqual(code, 0)
        self.assertIn("updated the pre-push hook", out)
        self.assertEqual(hook.read_text(encoding="utf-8"), prepush.HOOK)

    def test_it_never_overwrites_a_hook_it_did_not_write(self) -> None:
        app = Consumer(self)
        hook = app.root / ".git" / "hooks" / "pre-push"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\nmake lint\n", encoding="utf-8")
        code, out, err = app.prepush("--install-hook")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("is another pre-push hook", err)
        self.assertEqual(hook.read_text(encoding="utf-8"), "#!/bin/sh\nmake lint\n")

    def test_a_worktree_installs_it_in_the_common_git_directory(self) -> None:
        app = Consumer(self)
        tree = app.root.parent / "tree"
        git(app.root, "worktree", "add", "-q", "-b", "other", str(tree))
        code, out, _ = app.prepush("--install-hook", root=tree)
        self.assertEqual(code, 0, out)
        self.assertTrue((app.root / ".git" / "hooks" / "pre-push").is_file())
        self.assertFalse((tree / ".git").is_dir())


if __name__ == "__main__":
    unittest.main()
