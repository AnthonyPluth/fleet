import contextlib
import io
import re
import unittest
from pathlib import Path

from consumers import state, temporary, write

from fleet_tools import caller_settings, cli, config

ACCEPTED = {"own": "preview.yml", "runner-variable": "RUNS_ON", "python": "3.14", "node-version-file": ".nvmrc", "paths": "frontend/",
            "make-target": "docs-build", "npm-lockfiles": "docs/package-lock.json", "browser": "chromium", "name": "runway", "dir": "screenshots/",
            "poetry-install-args": "--only main", "apt-packages": "libheif1"}
REFUSED = ("{}\n", "{}\r", "\n{}", "{}\n    steps:", "${{{{ github.token }}}}", "{}${{{{ secrets.X }}}}", '"{}"', "'{}", '{}"', "-{}", "- {}",
           "&{}", "*{}", "!{}", "{}é", "é{}", "{}\u2028", "{}\x7f", "{} # x", "{}: x", " {}", "{} ", "", "{}\\", "\\{}", "{}%%end%%", "{}\t")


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
            workflows=caller_settings.Workflows(own=(), runner_variable=None), ci=caller_settings.Ci(python=None, node_version_file=None),
            docs=None, image=None, screenshots=None, smoke=None))

    def refused_value(self, table: str, key: str, value: str) -> None:
        self.refused(given(table, key, caller_settings.TABLES[table][key], value), f"[tool.fleet.{table}] {key}: ")

    def smoke(self, key: str, value: str) -> caller_settings.Smoke:
        smoke = caller_settings.load(config.load(app(self, given("smoke", key, caller_settings.TABLES["smoke"][key], value)))).smoke
        assert smoke is not None
        return smoke

    def test_a_number_is_a_whole_one_in_its_range(self) -> None:
        for table, kinds in caller_settings.NUMBERS.items():
            for key, kind in kinds.items():
                for value in ("true", '"20"', "20.0", "[20]", str(kind.least - 1), str(kind.most + 1)):
                    self.refused(table_of(table, f"{required(table)}{key} = {value}"), f"[tool.fleet.{table}] {key} must be a whole number")
                for value in (str(kind.least), str(kind.most)):
                    conf = config.load(app(self, table_of(table, f"{required(table)}{key} = {value}")))
                    self.assertIn(f"{key.replace('-', '_')}={value}", str(caller_settings.load(conf)))

    def test_a_table_says_which_keys_it_needs(self) -> None:
        for table, kinds in caller_settings.TABLES.items():
            for key in (key for key, kind in kinds.items() if kind.required):
                for setting in ("", f"{key} = []\n"):
                    self.refused(table_of(table, required(table, but=key) + setting), f"[tool.fleet.{table}] needs {key}")
        self.refused(table_of("smoke", ""), "[tool.fleet.smoke] needs name and make-target and paths")

    def test_a_path_is_one_file_or_directory_from_the_root(self) -> None:
        for path in ("/x", "./x", "../x", "x/../y", "x/.", "x/..", "x//y", "x//", "/", ".", "..", "./", "frontend/*", "!docs/", "a b", "a[b]", "a?", "a+", "-x"):
            for table, key in (("docs", "paths"), ("smoke", "paths"), ("docs", "npm-lockfiles"), ("ci", "node-version-file"), ("screenshots", "dir")):
                self.refused_value(table, key, path)
        for table, key in (("docs", "npm-lockfiles"), ("ci", "node-version-file")):
            self.refused_value(table, key, "docs/")
        for path in ("Makefile", "frontend/", ".semgrep/", "a/.b/c-d_e.f", "..x/y..", "0"):
            self.assertEqual(self.smoke("paths", path).paths, (path,))

    def test_what_a_called_workflow_would_refuse_is_refused_here(self) -> None:
        for table, key, values in (("ci", "python", ("3", "2.7", "3.14-dev", "3.x", ">=3.14", "3.140")), ("docs", "browser", ("chrome", "all", "chromium firefox")),
                                   ("image", "name", ("Runway", "owner/runway", "runway:1", "runway-", "run..way")),
                                   ("smoke", "apt-packages", ("bash-", "libheif1 novnc", "Lib", "./x.deb", "x=1")),
                                   ("smoke", "poetry-install-args", ("main", "-v", "--only main; ls", "--only  main", "--only $X", "--")),
                                   ("smoke", "make-target", ("verify flows", "A=1", "a/b", "$(X)", "-n")),
                                   ("smoke", "name", ("Smoke|CI", "Smoke, CI", "Smoke.", "Smoke  test", "(Smoke)", "-Smoke"))):
            for value in values:
                self.refused_value(table, key, value)
        for value in ("--only main", "--with dev,docs --no-root", "--extras images"):
            self.assertEqual(self.smoke("poetry-install-args", value).poetry_install_args, value)

    def test_a_key_another_command_reads_is_left_to_it(self) -> None:
        for table, settings in (("ci", 'web-only = ["frontend/"]\nweb-affected-tests = true'), ("screenshots", 'names = "pages"\nverify = "x"\nflows = "y"')):
            caller_settings.load(config.load(app(self, table_of(table, required(table) + settings))))

    def test_every_table_refuses_a_key_it_doesnt_know(self) -> None:
        for table in caller_settings.TABLES:
            self.refused(table_of(table, "x = 1"), f"[tool.fleet.{table}]", "'x'", *caller_settings.keys(table))


if __name__ == "__main__":
    unittest.main()
