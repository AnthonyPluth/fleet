import os
import shutil
import tempfile
import unittest

import psycopg

from tests.shared import URL


class RunnerTest(unittest.TestCase):
    @unittest.skipUnless(URL, "SQLite has no server")
    def test_the_servers_own_settings_win_over_the_workflows(self) -> None:
        with psycopg.connect(URL) as connection:
            found = [connection.execute(f"SHOW {name}").fetchone() for name in ("shared_buffers", "log_checkpoints", "fsync")]
        self.assertEqual(found, [("256MB",), ("off",), ("off",)])

    @unittest.skipUnless("GITHUB_ACTIONS" in os.environ, "only the workflow installs it")
    def test_the_debian_package_is_installed(self) -> None:
        self.assertIsNotNone(shutil.which("hello"))

    @unittest.skipUnless("GITHUB_ACTIONS" in os.environ, "only the workflow sets it")
    def test_temporary_files_are_in_memory(self) -> None:
        self.assertEqual(tempfile.gettempdir(), "/dev/shm")
