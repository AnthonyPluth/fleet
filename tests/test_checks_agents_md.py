import unittest
from pathlib import Path

from consumers import (
    RUNWAY,
    WAYPOINT,
    checks,
    commit,
    copy,
    empty_consumer,
    git,
    ran,
    write,
)

from fleet_tools import config
from fleet_tools.checks import agents_md_size

ROOT = Path(__file__).resolve().parent.parent
CODEX_DEFAULT = 32 * 1024
OVER = (" over the {} that [tool.fleet] agents-md-max-bytes sets: an agent that stops at its own limit (Codex's "
        "project_doc_max_bytes, 32768 by default) never reads the end; move what only some tasks need into a file it links "
        "to (the fleet-agent-instructions skill)")


def limited(test: unittest.TestCase, value: str) -> Path:
    root = empty_consumer(test)
    write(root, "pyproject.toml", f"[tool.fleet]\nagents-md-max-bytes = {value}\n")
    return root


class Size(unittest.TestCase):
    def test_a_file_at_the_limit_passes_and_one_byte_more_fails(self) -> None:
        root = limited(self, "10")
        write(root, "AGENTS.md", "x" * 10)
        self.assertEqual(checks(root), [])
        write(root, "AGENTS.md", "x" * 11)
        self.assertEqual(checks(root), ["AGENTS.md is 11 bytes," + OVER.format(10)])

    def test_it_counts_bytes_not_characters(self) -> None:
        root = limited(self, "10")
        write(root, "AGENTS.md", "\N{EM DASH}" * 4)
        self.assertEqual(checks(root), ["AGENTS.md is 12 bytes," + OVER.format(10)])

    def test_the_files_from_the_root_down_to_a_directory_count_together(self) -> None:
        root = limited(self, "10")
        write(root, "AGENTS.md", "x" * 6)
        write(root, "web/AGENTS.md", "x" * 4)
        write(root, "api/AGENTS.md", "x" * 4)
        self.assertEqual(checks(root), [])
        write(root, "web/src/AGENTS.md", "x")
        self.assertEqual(checks(root), ["AGENTS.md + web/AGENTS.md + web/src/AGENTS.md, which a session started in web/src "
                                        "reads together, are 11 bytes," + OVER.format(10)])

    def test_only_the_file_that_crosses_the_limit_is_reported(self) -> None:
        root = limited(self, "10")
        write(root, "AGENTS.md", "x" * 11)
        write(root, "web/AGENTS.md", "x" * 4)
        self.assertEqual(checks(root), ["AGENTS.md is 11 bytes," + OVER.format(10)])

    def test_an_override_is_read_in_place_of_the_file_beside_it(self) -> None:
        root = limited(self, "10")
        write(root, "AGENTS.md", "x" * 50)
        write(root, "AGENTS.override.md", "x" * 5)
        self.assertEqual(checks(root), [])
        write(root, "AGENTS.override.md", "x" * 12)
        self.assertEqual(checks(root), ["AGENTS.override.md is 12 bytes," + OVER.format(10)])

    def test_ignored_files_fixtures_and_dependencies_do_not_count(self) -> None:
        root = limited(self, "10")
        write(root, "AGENTS.md", "x" * 10)
        write(root, ".gitignore", "scratch/\n")
        for path in ("scratch/AGENTS.md", "node_modules/kit/AGENTS.md", ".fleet/AGENTS.md", "tests/fixtures/app/AGENTS.md"):
            write(root, path, "x" * 50)
        self.assertEqual(checks(root), [])

    def test_a_tree_outside_git_is_read_too(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        write(root, "pyproject.toml", "[tool.fleet]\nagents-md-max-bytes = 10\n")
        self.assertIn("AGENTS.md is ", checks(root)[0])


class Configuration(unittest.TestCase):
    def test_it_is_opt_in_so_a_long_file_never_fails_an_app_that_did_not_ask(self) -> None:
        for root in (empty_consumer(self), copy(self, WAYPOINT, repository=False), copy(self, RUNWAY, repository=False)):
            with self.subTest(root=root.name):
                write(root, "AGENTS.md", "x" * 90_000)
                self.assertNotIn("agents-md-size", ran(root))
                self.assertEqual(checks(root), [])

    def test_a_limit_with_nothing_to_measure_is_a_problem_not_a_pass(self) -> None:
        root = limited(self, "10")
        self.assertEqual(checks(root), ["AGENTS.md: [tool.fleet] agents-md-max-bytes is set, but there is no AGENTS.md to "
                                        "measure"])
        write(root, "web/AGENTS.md", "x")
        self.assertEqual(checks(root), [])

    def test_a_limit_that_is_not_a_positive_whole_number_is_a_config_error(self) -> None:
        for value in ('"32768"', "true", "0", "-1", "32.5", "[1]"):
            with self.subTest(value=value), self.assertRaises(config.ConfigError) as caught:
                checks(limited(self, value))
            self.assertEqual(str(caught.exception), "[tool.fleet] agents-md-max-bytes must be a positive whole number of bytes")

    def test_a_file_that_is_not_utf_8_is_measured_like_any_other(self) -> None:
        root = limited(self, "3")
        write(root, "AGENTS.md", "").write_bytes(b"\xff\xfe\xfd\xfc")
        commit(root, "docs: instructions")
        self.assertEqual(git(root, "status", "--porcelain"), "")
        self.assertEqual(checks(root), ["AGENTS.md is 4 bytes," + OVER.format(3)])


class Fleet(unittest.TestCase):
    def test_fleets_own_agents_md_fits_codexs_default(self) -> None:
        self.assertEqual(agents_md_size.check_sizes(ROOT, CODEX_DEFAULT), [])


if __name__ == "__main__":
    unittest.main()
