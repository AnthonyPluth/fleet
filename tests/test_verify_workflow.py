import re
import unittest
from pathlib import Path
from typing import Any

from fleet_tools import cli, self_check

VERIFY = cli.ROOT / ".github" / "workflows" / "verify.yml"
SELF_TEST = cli.ROOT / ".github" / "workflows" / "self-test.yml"
FIXTURE_MAKEFILE = cli.ROOT / "tests" / "fixtures" / "verify" / "Makefile"
ADOPTING = cli.ROOT / "docs" / "adopting.md"
CHANGELOG = cli.ROOT / "CHANGELOG.md"
Node = dict[str, Any]


def parsed(path: Path) -> Node:
    workflow = self_check.parse(path.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict)
    return workflow


def inputs() -> Node:
    found = parsed(VERIFY)["on"]["workflow_call"]["inputs"]
    assert isinstance(found, dict)
    return found


def steps() -> list[Node]:
    found = parsed(VERIFY)["jobs"]["verify"]["steps"]
    assert isinstance(found, list)
    return found


class InputTest(unittest.TestCase):
    def test_apt_packages_is_optional_and_empty_by_default(self) -> None:
        spec = inputs()["apt-packages"]
        self.assertEqual(spec["type"], "string")
        self.assertEqual(spec["default"], "")
        self.assertNotIn("required", spec)

    def test_the_other_defaults_are_unchanged(self) -> None:
        defaults = {name: spec.get("default") for name, spec in inputs().items() if name != "make-target"}
        self.assertEqual(defaults, {
            "working-directory": ".", "needs-faketime": "true", "apt-packages": "", "timeout-minutes": "15",
            "runs-on": '"ubuntu-latest"', "python-version": "3.14", "poetry-version": "2.5.1", "poetry-install-args": "",
            "node-dir": "frontend", "node-version-file": ".nvmrc", "browser": "chromium", "fleet-ref": ""})
        self.assertEqual(inputs()["make-target"]["required"], "true")

    def test_no_input_reaches_any_script_through_an_expression(self) -> None:
        scripts = re.findall(r"^        run: (.*?)(?=^      - |^\n|\Z)", VERIFY.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
        self.assertEqual(scripts, ['make "$TARGET"\n'])

    def test_its_setup_is_fleets_own_actions(self) -> None:
        checkout, *setup, target = steps()
        self.assertTrue(checkout["uses"].startswith("actions/checkout@"))
        self.assertEqual([(each["uses"], each["if"], each["with"]) for each in setup], [
            ("$/.github/actions/setup-python-poetry", "inputs.python-version != ''",
             {"python-version": "${{ inputs.python-version }}", "poetry-version": "${{ inputs.poetry-version }}",
              "directory": "${{ inputs.working-directory }}", "cache-name": "verify",
              "install-args": "${{ inputs.poetry-install-args }}"}),
            ("$/.github/actions/setup-node-app", "inputs.node-dir != ''",
             {"directory": "${{ inputs.node-dir }}", "node-version-file": "${{ inputs.node-version-file }}",
              "browser": "${{ inputs.browser }}"}),
            ("$/.github/actions/apt-packages", "inputs.needs-faketime || inputs.apt-packages != ''",
             {"packages": "${{ inputs.apt-packages }}", "faketime": "${{ inputs.needs-faketime }}"})])
        self.assertFalse(any("run" in each for each in (checkout, *setup)))
        self.assertEqual(target, {"name": "make ${{ inputs.make-target }}", "working-directory": "${{ inputs.working-directory }}",
                                  "env": {"TARGET": "${{ inputs.make-target }}"}, "run": 'make "$TARGET"'})


class SelfTestTest(unittest.TestCase):
    def test_the_self_test_installs_two_packages_and_its_target_checks_them(self) -> None:
        job = parsed(SELF_TEST)["jobs"]["verify"]
        self.assertEqual(job["uses"], "./.github/workflows/verify.yml")
        self.assertEqual(job["with"]["fleet-ref"], "${{ github.sha }}")
        packages = job["with"]["apt-packages"].split(" ")
        self.assertEqual(len(packages), 2)
        self.assertIn(f"dpkg -s libfaketime {' '.join(packages)}", FIXTURE_MAKEFILE.read_text(encoding="utf-8"))


class DocsTest(unittest.TestCase):
    def section(self) -> str:
        text = ADOPTING.read_text(encoding="utf-8")
        return text.split("## Verify (control smoke, verify flows)\n")[1].split("\n## ")[0]

    def test_every_input_is_in_the_table(self) -> None:
        rows = re.findall(r"^\| `([a-z-]+)` \|", self.section(), re.MULTILINE)
        self.assertEqual(rows, list(inputs()))
        self.assertRegex(self.section(), r"\| `apt-packages` \| none \| .*Debian package names")

    def test_darkrooms_caller_passes_its_packages(self) -> None:
        section = self.section()
        self.assertIn("apt-packages: libimage-exiftool-perl libheif1", section)
        self.assertIn("node-version-file: frontend/.nvmrc", section)

    def test_the_changelog_lists_it_under_added(self) -> None:
        text = CHANGELOG.read_text(encoding="utf-8")
        marker = "- The verify workflow takes other Debian packages"
        section = next(section for section in text.split("\n## [")[1:] if marker in section)
        added = section.split("\n### Added\n")[1].split("\n### ")[0]
        entries = [line for line in added.splitlines() if line.startswith(marker)]
        self.assertEqual(len(entries), 1)
        self.assertIn("`apt-packages`", entries[0])
        self.assertEqual(text.count(marker), 1)

if __name__ == "__main__":
    unittest.main()
