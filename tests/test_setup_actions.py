import re
import subprocess
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fleet_tools import cli, self_check
from fleet_tools.checks.workflows import check_workflow

ACTIONS = cli.ROOT / ".github" / "actions"
WORKFLOWS = cli.ROOT / ".github" / "workflows"
PYTHON, NODE, APT = "setup-python-poetry", "setup-node-app", "apt-packages"
OWN = "$/.github/actions/"
INSTALL = "Install the system packages"
REJECTED = ("::error::apt-packages must be Debian package names separated by single spaces (lower case letters, digits, '.', "
            "'+' and '-', each starting with a letter or digit and not ending in '-', which apt-get reads as remove)\n")
FAKE_SUDO = '#!/bin/sh\nprintf "%s\\n" "--- $*" >> "$SUDO_LOG"\nfor arg in "$@"; do printf "[%s]\\n" "$arg" >> "$SUDO_LOG"; done\n'
FAKE_APT_CACHE = ('#!/bin/sh\n[ "$1" = pkgnames ] && [ "$2" = -- ] && [ "$#" = 3 ] || exit 2\n'
                  'for name in $KNOWN; do case "$name" in "$3"*) echo "$name";; esac; done\n'
                  'i=0; while [ "$i" -lt 4000 ]; do echo "$3-padding-name-that-is-long-enough-$i"; i=$((i + 1)); done\n')
KNOWN = ("libfaketime libimage-exiftool-perl libheif1 libheif-plugin-libde265 a-b g++ g++-13 libfoo+bar libstdc++6 "
         "python3 python3-clang-20 python3.12-venv python3.12-venv-extra x hello")
UNKNOWN = ("::error::apt-packages names a package apt doesn't know; each name must be exactly a package's, since apt-get "
           "reads an unknown name with '.' or '+' as a pattern\n")
Node = dict[str, Any]


def action_files() -> list[Path]:
    return sorted(ACTIONS.glob("*/action.yml"))


def source(name: str) -> str:
    return (ACTIONS / name / "action.yml").read_text(encoding="utf-8")


def parsed(path: Path) -> Node:
    tree = self_check.parse(path.read_text(encoding="utf-8"))
    assert isinstance(tree, dict)
    return tree


def action(name: str) -> Node:
    return parsed(ACTIONS / name / "action.yml")


def steps(name: str) -> list[Node]:
    found = action(name)["runs"]["steps"]
    assert isinstance(found, list)
    return found


def step(name: str, title: str) -> Node:
    hits = [each for each in steps(name) if each.get("name") == title]
    assert len(hits) == 1, (name, title, hits)
    return hits[0]


def scripts(name: str) -> list[str]:
    return re.findall(r"^      run: (.*?)(?=^    - |^    #|^\n|\Z)", source(name), re.MULTILINE | re.DOTALL)


def install_script() -> str:
    script = scripts(APT)[0]
    assert script.startswith("|\n"), script
    return "\n".join(line[8:] for line in script.splitlines()[1:])


def uses_of_own_actions() -> Iterator[tuple[str, str, Node]]:
    for path in [*sorted(WORKFLOWS.glob("*.yml")), *action_files()]:
        tree = parsed(path)
        for part in (*tree.get("jobs", {}).values(), tree.get("runs", {})):
            for each in part.get("steps", []):
                if str(each.get("uses", "")).startswith(OWN):
                    yield path.relative_to(cli.ROOT).as_posix(), each["uses"].removeprefix(OWN), each.get("with", {})


def install(packages: str, faketime: str = "true", recommends: str = "true") -> tuple[subprocess.CompletedProcess[str], str]:
    with tempfile.TemporaryDirectory() as root:
        bin_dir = Path(root) / "bin"
        bin_dir.mkdir()
        sudo = bin_dir / "sudo"
        sudo.write_text(FAKE_SUDO, encoding="utf-8")
        sudo.chmod(0o755)
        apt_cache = bin_dir / "apt-cache"
        apt_cache.write_text(FAKE_APT_CACHE, encoding="utf-8")
        apt_cache.chmod(0o755)
        log = Path(root) / "sudo.log"
        env = {"NEEDS_FAKETIME": faketime, "APT_PACKAGES": packages, "RECOMMENDS": recommends, "SUDO_LOG": str(log),
               "KNOWN": KNOWN, "PATH": f"{bin_dir}:/usr/bin:/bin"}
        result = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", install_script()], env=env, cwd=root,
                                capture_output=True, text=True, check=False)
        return result, log.read_text(encoding="utf-8") if log.exists() else ""


def calls(log: str) -> list[list[str]]:
    found: list[list[str]] = []
    for line in log.splitlines():
        if line.startswith("--- "):
            found.append([])
        else:
            found[-1].append(line[1:-1])
    return found


class ActionTest(unittest.TestCase):
    def test_the_inputs_and_their_defaults(self) -> None:
        for name, defaults in (
                (PYTHON, {"python-version": None, "poetry-version": "2.5.1", "directory": ".", "cache-name": "all", "install-args": ""}),
                (NODE, {"directory": None, "node-version-file": ".nvmrc", "node-version": "", "install": "true", "cache": "true",
                        "browser": ""}),
                (APT, {"packages": "", "faketime": "false", "recommends": "true"})):
            with self.subTest(action=name):
                inputs = action(name)["inputs"]
                self.assertEqual({key: spec.get("default") for key, spec in inputs.items()}, defaults)
                self.assertEqual([key for key, spec in inputs.items() if spec.get("required") == "true"],
                                 [key for key, default in defaults.items() if default is None])
                self.assertTrue(all(spec.get("description") for spec in inputs.values()))

    def test_the_cache_keys_are_the_ones_verify_had(self) -> None:
        poetry = step(PYTHON, "Cache Poetry")["with"]
        self.assertEqual(poetry["key"], "poetry-${{ inputs.poetry-version }}-${{ runner.os }}-py${{ steps.python.outputs.python-version }}")
        self.assertIn("        path: |\n          ~/.local/pipx/venvs/poetry\n          ~/.local/bin/poetry\n", source(PYTHON))
        venv = step(PYTHON, "Cache the virtualenv")["with"]
        self.assertEqual(venv["key"], "venv-${{ runner.os }}-py${{ steps.python.outputs.python-version }}-${{ inputs.cache-name }}-"
                                      "${{ hashFiles(format('{0}/poetry.lock', inputs.directory)) }}")
        self.assertEqual(venv["path"], "${{ inputs.directory }}/.venv")

    def test_no_input_reaches_a_script_through_an_expression(self) -> None:
        for path in action_files():
            name = path.parent.name
            with self.subTest(action=name):
                found = scripts(name)
                self.assertEqual(len(found), sum("run" in each for each in steps(name)))
                for script in found:
                    self.assertNotIn("${{", script)
                    self.assertNotIn("eval", script)

    def test_every_script_runs_in_bash(self) -> None:
        for path in action_files():
            for each in steps(path.parent.name):
                if "run" in each:
                    self.assertEqual(each.get("shell"), "bash", (path.parent.name, each.get("name")))

    def test_every_nested_action_is_pinned(self) -> None:
        self.assertLessEqual({PYTHON, NODE, APT}, {path.parent.name for path in action_files()})
        for path in action_files():
            with self.subTest(action=path.parent.name):
                self.assertEqual(check_workflow(path.name, path.read_text(encoding="utf-8"), workflow=False), [])

    def test_every_use_names_an_action_there_is_with_inputs_it_has(self) -> None:
        found = list(uses_of_own_actions())
        self.assertLessEqual({PYTHON, NODE, APT}, {name for _, name, _ in found})
        for user, name, given in found:
            with self.subTest(user=user, action=name):
                inputs = action(name)["inputs"]
                self.assertLessEqual(set(given), set(inputs))
                self.assertLessEqual({key for key, spec in inputs.items() if spec.get("required") == "true"}, set(given))


class NodeTest(unittest.TestCase):
    def test_a_version_wins_over_the_file(self) -> None:
        setup = steps(NODE)[0]["with"]
        self.assertEqual(setup["node-version"], "${{ inputs.node-version }}")
        self.assertEqual(setup["node-version-file"], "${{ inputs.node-version == '' && inputs.node-version-file || '' }}")

    def test_without_the_cache_nothing_is_read_from_one(self) -> None:
        setup = steps(NODE)[0]["with"]
        self.assertEqual(setup["cache"], "${{ inputs.cache == 'true' && 'npm' || '' }}")
        self.assertEqual(setup["package-manager-cache"], "false")
        cached = [each for each in steps(NODE) if str(each.get("uses", "")).startswith("actions/cache")]
        self.assertEqual([each["if"] for each in cached], ["inputs.cache == 'true' && inputs.browser != ''"])

    def test_the_browser_is_cached_apart_by_runner_browser_and_lockfile(self) -> None:
        cached = step(NODE, "Cache the browser")["with"]
        self.assertEqual(cached["path"], "~/.cache/ms-playwright")
        self.assertEqual(cached["key"], "playwright-${{ inputs.browser }}-${{ runner.os }}-${{ runner.arch }}-"
                                        "${{ hashFiles(format('{0}/package-lock.json', inputs.directory)) }}")

    def test_the_browser_install_runs_whether_or_not_the_cache_had_it(self) -> None:
        browser = step(NODE, "Install the browser")
        self.assertEqual(browser["if"], "inputs.browser != ''")
        self.assertEqual(browser["run"], 'npx playwright install --with-deps "$BROWSER"')
        names = [each.get("name") for each in steps(NODE)]
        self.assertLess(names.index("Cache the browser"), names.index("Install the browser"))


class InstallTest(unittest.TestCase):
    def test_the_value_reaches_the_script_only_through_the_environment(self) -> None:
        only = step(APT, INSTALL)
        self.assertEqual(len(steps(APT)), 1)
        self.assertEqual(only["env"], {"NEEDS_FAKETIME": "${{ inputs.faketime }}", "APT_PACKAGES": "${{ inputs.packages }}",
                                       "RECOMMENDS": "${{ inputs.recommends }}"})
        self.assertEqual(only["if"], "inputs.faketime == 'true' || inputs.packages != ''")
        self.assertEqual(install_script().count("sudo apt-get update"), 1)
        self.assertEqual(install_script().count("sudo apt-get install"), 1)

    def test_the_default_installs_libfaketime_exactly_as_before(self) -> None:
        result, log = install("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls(log), [["apt-get", "update", "-q"], ["apt-get", "install", "-yq", "libfaketime"]])

    def test_the_packages_join_libfaketime_in_the_same_install_as_separate_arguments(self) -> None:
        result, log = install("libimage-exiftool-perl libheif1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls(log), [["apt-get", "update", "-q"],
                                      ["apt-get", "install", "-yq", "libfaketime", "libimage-exiftool-perl", "libheif1"]])

    def test_without_faketime_only_the_packages_are_installed(self) -> None:
        result, log = install("libstdc++6 python3.12-venv", faketime="false")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls(log)[1], ["apt-get", "install", "-yq", "libstdc++6", "python3.12-venv"])

    def test_without_recommends_apt_installs_only_what_is_named(self) -> None:
        result, log = install("libheif1 hello", faketime="false", recommends="false")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls(log), [["apt-get", "update", "-q"],
                                      ["apt-get", "install", "-yq", "--no-install-recommends", "libheif1", "hello"]])

    def test_names_with_inner_hyphens_dots_and_plus_signs_are_accepted(self) -> None:
        result, log = install("a-b g++ libfoo+bar libstdc++6 python3.12-venv x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls(log)[1], ["apt-get", "install", "-yq", "libfaketime", "a-b", "g++", "libfoo+bar", "libstdc++6",
                                         "python3.12-venv", "x"])

    def test_a_real_name_listed_before_more_than_a_pipe_buffer_of_others_is_accepted(self) -> None:
        listed = subprocess.run(["sh", "-c", FAKE_APT_CACHE, "apt-cache", "pkgnames", "--", "hello"], env={"KNOWN": KNOWN},
                                capture_output=True, text=True, check=True).stdout
        self.assertTrue(listed.startswith("hello\n"))
        self.assertGreater(len(listed), 128 * 1024)
        result, log = install("hello libheif1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls(log)[1], ["apt-get", "install", "-yq", "libfaketime", "hello", "libheif1"])

    def test_a_name_that_is_not_exactly_a_package_fails_after_the_update_and_before_the_install(self) -> None:
        for value in ("python3.", "libheif1 python3.", "g+", "python3.12", "libheif", "libstdc++", "nosuch", "hello x.y"):
            with self.subTest(value=value):
                result, log = install(value)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls(log), [["apt-get", "update", "-q"]])
                self.assertEqual(result.stdout, UNKNOWN)

    def test_a_value_that_is_not_package_names_fails_before_apt_get_and_is_not_echoed(self) -> None:
        for value in ("exiftool; touch pwned", "$(touch pwned)", "`touch pwned`", "a|b", "a && b", "a>b", "a\nb", "a\tb",
                      "-o APT::Get::AllowUnauthenticated=true", "--allow-unauthenticated", "a  b", " a", "a ", "Exiftool",
                      "../x", "a/b", "a*", "a?", "a'b", 'a"b', "a\\b", "a:amd64", "a=1.0", "::error::x", "a${IFS}b",
                      "hello-", "bash-", "a-b-", "libheif1 bash-", "-", "a -"):
            with self.subTest(value=value):
                result, log = install(value)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(log, "")
                self.assertEqual(result.stdout, REJECTED)


if __name__ == "__main__":
    unittest.main()
