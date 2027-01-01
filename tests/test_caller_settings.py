import contextlib
import io
import re
import unittest
from pathlib import Path

from consumers import state, temporary, write

from fleet_tools import caller_settings, cli, config

ACCEPTED = {"own": "preview.yml", "runner-variable": "RUNS_ON", "generated": "docs/map.md", "second-review-paths": "!docs/**", "code-paths": "app/",
            "semgrep-paths": "run.py", "image-paths": "deploy/smoke.sh", "image-ignore-file": ".trivyignore.yaml"}
REFUSED = ("{}\n", "{}\r", "\n{}", "{}\n    steps:", "${{{{ github.token }}}}", "{}${{{{ secrets.X }}}}", '"{}"', "'{}", '{}"', "-{}", "- {}",
           "&{}", "*{}", "!{}", "{}é", "é{}", "{}\u2028", "{}\x7f", "{} # x", "{}: x", " {}", "{} ", "")


def toml(value: str) -> str:
    return '"' + "".join(char if char.isalnum() and char.isascii() else f"\\U{ord(char):08x}" for char in value) + '"'


def app(test: unittest.TestCase, settings: str) -> Path:
    root = temporary(test) / "app"
    write(root, "pyproject.toml", settings)
    write(root, ".fleet/version", "v5.0.0\n" + "a" * 40 + "\n")
    return root


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["workflows", *args])
    return code, out.getvalue(), err.getvalue()


def table_of(table: str, setting: str) -> str:
    core = f"[tool.fleet.{caller_settings.WORKFLOWS}]\n"
    return f"{'' if table == caller_settings.WORKFLOWS else core}[tool.fleet.{table}]\n{setting}\n"


def line(key: str, kind: caller_settings.Text, value: str) -> str:
    return f"{key} = {f'[{toml(value)}]' if kind.several else toml(value)}\n"


def required(table: str, but: str = "") -> str:
    return "".join(line(key, kind, ACCEPTED[key]) for key, kind in caller_settings.TABLES.get(table, {}).items() if kind.required and key != but)


def given(table: str, key: str, kind: caller_settings.Text, value: str) -> str:
    return table_of(table, required(table, but=key) + line(key, kind, value))


def strings() -> list[tuple[str, str, caller_settings.Text]]:
    return [(table, key, kind) for table, keys in caller_settings.TABLES.items() for key, kind in keys.items()]


class Refused(unittest.TestCase):
    def refused(self, settings: str, *named: str) -> None:
        root = app(self, settings)
        before = state(root)
        for check in ((), ("--check",)):
            with self.subTest(settings=settings, check=check):
                code, out, err = run("--root", str(root), *check)
                self.assertEqual((code, out), (2, ""), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                for name in named:
                    self.assertIn(name, err)
                self.assertEqual(state(root), before)

    def test_every_key_has_an_accepted_value_here(self) -> None:
        self.assertEqual(sorted({key for _, key, _ in strings()}), sorted(ACCEPTED))
        for table, key, kind in strings():
            conf = config.load(app(self, given(table, key, kind, ACCEPTED[key])))
            self.assertIn(ACCEPTED[key], str(caller_settings.load(conf)))

    def test_no_value_reaches_yaml_as_anything_but_itself(self) -> None:
        for table, key, kind in strings():
            for shape in REFUSED:
                self.refused(given(table, key, kind, shape.format(ACCEPTED[key])), f"[tool.fleet.{table}] {key}: ")

    def test_no_pattern_can_let_an_expression_a_line_break_or_other_characters_through(self) -> None:
        anything = caller_settings.Text(re.compile(r".*", re.DOTALL), "anything")
        for value in ("${{ github.token }}", "a\nb", "a\n", "a\rb", "a\x00b", "é", "a\u2028b", "a\tb"):
            with self.subTest(value=value), self.assertRaisesRegex(config.ConfigError, r"^\[tool\.fleet\.x\] y: "):
                anything.check("x", "y", value)
        self.assertEqual(anything.check("x", "y", "a b"), "a b")

    def test_an_unknown_key_or_type_is_refused(self) -> None:
        self.refused('[tool.fleet.workflows]\nown = "preview.yml"\n', "[tool.fleet.workflows] own", "a list")
        self.refused("[tool.fleet.workflows]\nown = [1]\n", "[tool.fleet.workflows] own", "a list")
        self.refused("[tool.fleet.workflows]\nownn = []\n", "[tool.fleet.workflows]", "'ownn'", "own")
        self.refused('[tool.fleet.workflows]\n"a\\nb" = []\n', "[tool.fleet.workflows]", r"'a\nb'")
        self.refused('[tool.fleet.workflows]\nrunner-variable = ["RUNS_ON"]\n', "[tool.fleet.workflows] runner-variable", "a string")
        self.refused("[tool.fleet.workflows]\nrunner-variable = true\n", "[tool.fleet.workflows] runner-variable", "a string")
        self.refused("[tool.fleet]\nworkflows = true\n", "[tool.fleet.workflows]")

    def test_an_own_file_is_a_file_name_and_never_a_path(self) -> None:
        for name in ("../preview.yml", "/preview.yml", "a/preview.yml", "a\\b.yml", "preview", "preview.yml.bak", "preview.YML", ".yml", "..yml", "*.yml"):
            self.refused(f"[tool.fleet.workflows]\nown = [{toml(name)}]\n", "[tool.fleet.workflows] own")
        for name in ("preview.yml", "image-checks.yaml", "ios_phone.2.yml"):
            conf = config.load(app(self, f"[tool.fleet.workflows]\nown = [{toml(name)}]\n"))
            self.assertEqual(caller_settings.load(conf).workflows.own, (name,))

    def test_a_runner_variable_is_one_name(self) -> None:
        for name in ("RUNS-ON", "vars.RUNS_ON", "RUNS_ON || 'x'", "1RUNS", "A B", "A'B"):
            self.refused(f"[tool.fleet.workflows]\nrunner-variable = {toml(name)}\n", "[tool.fleet.workflows] runner-variable")

    def test_without_the_keys_nothing_is_set(self) -> None:
        conf = config.load(app(self, "[tool.fleet.workflows]\n"))
        self.assertEqual(caller_settings.load(conf), caller_settings.Settings(
            workflows=caller_settings.Workflows(own=(), runner_variable=None),
            review=caller_settings.Review(generated=(), second_review_paths=()), security=None))

    def test_every_table_refuses_a_key_it_doesnt_know(self) -> None:
        for table in caller_settings.TABLES:
            self.refused(table_of(table, "x = 1"), f"[tool.fleet.{table}]", "'x'", *caller_settings.keys(table))

    def test_a_table_says_which_keys_it_needs(self) -> None:
        for table, kinds in caller_settings.TABLES.items():
            for key in (key for key, kind in kinds.items() if kind.required):
                for setting in ("", f"{key} = []\n"):
                    self.refused(table_of(table, required(table, but=key) + setting), f"[tool.fleet.{table}] needs {key}")
        self.refused(table_of("security", ""), "[tool.fleet.security] needs code-paths and semgrep-paths")

    def test_a_switch_is_true_or_false_and_nothing_else(self) -> None:
        for table, switches in caller_settings.SWITCHES.items():
            for key in switches:
                for value in ('"true"', '"${{ true }}"', "1", "[]", "[true]", "{}"):
                    self.refused(table_of(table, f"{required(table)}{key} = {value}"), f"[tool.fleet.{table}] {key} must be true or false")
                for given_value, read in (("true", "True"), ("false", "False")):
                    conf = config.load(app(self, table_of(table, f"{required(table)}{key} = {given_value}")))
                    self.assertIn(f"{key.replace('-', '_')}={read}", str(caller_settings.load(conf)))

    def test_a_path_is_a_file_or_a_directory_from_the_root(self) -> None:
        for path in ("frontend/", "Makefile", ".semgrep/", "ios/Runway/StoreEngine/", "deploy/a-b_c.1/x.sh", "...", "a/..b"):
            conf = config.load(app(self, table_of("security", f'code-paths = [{toml(path)}]\nsemgrep-paths = [{toml(path)}]\n')))
            security = caller_settings.load(conf).security
            assert security is not None
            self.assertEqual((security.code_paths, security.semgrep_paths), ((path,), (path,)))
        for path in ("frontend/*", "/x", ".", "..", "./", "../x", "a/../b", "a/./b", "a//b", "a//", "/", "a/..", "a b", "a|b", "a$", "(a", "-a/b"):
            self.refused(table_of("security", f'code-paths = ["app/", {toml(path)}]\nsemgrep-paths = ["app/"]\n'), "[tool.fleet.security] code-paths: ")

    def test_a_glob_is_checked(self) -> None:
        globs = ("darkroom/server/mcp_*.py", ".semgrep/**", "!docs/**", "Dockerfile*", "**/x?.py", "SECURITY.md")
        conf = config.load(app(self, table_of("review", f"second-review-paths = [{', '.join(map(toml, globs))}]")))
        self.assertEqual(caller_settings.load(conf).review.second_review_paths, globs)
        for glob in ("a b", "a\nb", "app/", "!app/", "/app/**", "../app/**", "app/./x", "!!app", "a!b", "!", "[ab].py", "{a,b}.py", "# a", "-a", "!-a"):
            self.refused(table_of("review", f"second-review-paths = [{toml(glob)}]"), "[tool.fleet.review] second-review-paths: ")

    def test_a_generated_file_is_named_and_never_a_glob(self) -> None:
        for path in ("docs/*.json", "docs/**", "docs/", "!docs/openapi.json", "/docs/openapi.json"):
            self.refused(table_of("review", f"generated = [{toml(path)}]"), "[tool.fleet.review] generated: ", "one file's path")


if __name__ == "__main__":
    unittest.main()
