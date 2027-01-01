import contextlib
import io
import re
import unittest
from pathlib import Path

from consumers import state, temporary, write

from fleet_tools import caller_settings, cli, config

ACCEPTED = {"own": "preview.yml", "gate-required": "CI", "gate-ignored": "iOS phone-backend_2", "cancel-groups": "docker-image-refs/pull/{0}/merge",
            "runner-variable": "RUNS_ON"}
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


def given(table: str, key: str, kind: caller_settings.Text, value: str) -> str:
    return table_of(table, f"{key} = {f'[{toml(value)}]' if kind.several else toml(value)}")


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

    def test_a_workflows_name_is_plain_text(self) -> None:
        for key in ("gate-required", "gate-ignored"):
            for name in ("CI|.*", ".*", "CI.", "CI (fast)", "CI+", "a/b", "a:b", "null", "NULL", "12", "0x1F", "1e3", "2027-01-01", "-CI", "CI\tx"):
                self.refused(f"[tool.fleet.workflows]\n{key} = [{toml(name)}]\n", f"[tool.fleet.workflows] {key}")
            for name in ("CI", "iOS phone backend", "3D checks", "nullable", "on", "a-b_c"):
                conf = config.load(app(self, f"[tool.fleet.workflows]\n{key} = [{toml(name)}]\n"))
                workflows = caller_settings.load(conf).workflows
                self.assertEqual({"gate-required": workflows.gate_required, "gate-ignored": workflows.gate_ignored}[key], (name,))

    def test_a_group_has_the_pull_requests_number_once(self) -> None:
        for group in ("verify-", "docker-image-refs/heads/main", "{0}", "{0}-verify", "verify-{1}", "verify-{0}-{0}", "verify-{{0}}", "verify-{0", "a'-{0}",
                      "verify-{0}{1}"):
            self.refused(f"[tool.fleet.workflows]\ncancel-groups = [{toml(group)}]\n", "[tool.fleet.workflows] cancel-groups", "{0}")
        for group in ("verify-{0}", "security-refs/pull/{0}/merge", "Docker image-refs/pull/{0}/merge"):
            conf = config.load(app(self, f"[tool.fleet.workflows]\ncancel-groups = [{toml(group)}]\n"))
            self.assertEqual(caller_settings.load(conf).workflows.cancel_groups, (group,))

    def test_without_the_keys_nothing_is_set(self) -> None:
        conf = config.load(app(self, "[tool.fleet.workflows]\n"))
        self.assertEqual(caller_settings.load(conf), caller_settings.Settings(caller_settings.Workflows(
            own=(), gate_required=(), gate_ignored=(), cancel_groups=(), runner_variable=None)))

    def test_every_table_refuses_a_key_it_doesnt_know(self) -> None:
        for table in caller_settings.TABLES:
            self.refused(table_of(table, "x = 1"), f"[tool.fleet.{table}]", "'x'")


if __name__ == "__main__":
    unittest.main()
