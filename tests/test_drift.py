import contextlib
import io
import os
import random
import re
import shutil
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from consumers import (
    FIXTURE_VERSION,
    FIXTURES,
    RUNWAY,
    WAYPOINT,
    commit,
    copy,
    git,
    tagged_fleet,
    temporary,
    write,
)

from fleet_tools import (
    agents_md,
    callers,
    cli,
    drift,
    identity,
    marketplace,
    sync,
    vendor,
)
from fleet_tools.release import FIXTURE_COMMIT

VERSION = FIXTURE_VERSION
PIN_FILE = ".github/workflows/merge-gate.yml"
TEMPLATES = ("pull_request_template.md", "ISSUE_TEMPLATE/agent-task.md", "ISSUE_TEMPLATE/config.yml")
APPS = tuple(FIXTURES / "callers" / name for name in ("runway", "waypoint", "darkroom"))
TASK = ".github/workflows/agent-task.yml"
MINING = ".github/workflows/mining-tasks.yml"
OLDER_CODE = """

RENDERED_NOW = render


def render(root: Path, conf: config.Config, pin: Pin) -> dict[Path, str]:
    return {path: text.replace("default-model: opus", "default-model: older") for path, text in RENDERED_NOW(root, conf, pin).items()}
"""


def run(root: Path, actions: bool = False, own: str | None = FIXTURE_COMMIT) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    env = {"GITHUB_ACTIONS": "true"} if actions else {}
    with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        if not actions:
            os.environ.pop("GITHUB_ACTIONS", None)
        code = cli.main(["drift", "--root", str(root), *(["--own-commit", own] if own else [])])
    return code, out.getvalue(), err.getvalue()


def problems_at_a_release(test: unittest.TestCase, root: Path) -> list[str]:
    with mock.patch.object(agents_md, "ROOT", tagged_fleet(test)):
        return drift.drift(root)[0]


def older(version: str) -> str:
    x, y, z = agents_md.version_key(version)
    if z:
        return f"v{x}.{y}.{z - 1}"
    return f"v{x}.{y - 1}.9" if y else f"v{x - 1}.9.9"


def pin(root: Path, version: str) -> None:
    path = root / PIN_FILE
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(f"# {VERSION}", f"# {version}"), encoding="utf-8")


class Clean(unittest.TestCase):
    def test_each_fixture_consumer_has_no_drift(self) -> None:
        for fixture in (WAYPOINT, RUNWAY):
            with self.subTest(fixture=fixture.name):
                code, out, err = run(copy(self, fixture, repository=False))
                self.assertEqual((code, err), (0, ""))
                vendored = len(vendor.shipped_at(VERSION, own=True) or {})
                self.assertEqual(out, f"fleet drift: no drift: 4 AGENTS.md blocks, 1 CLAUDE.md block, {vendored} vendored files and "
                                      f".fleet/version at {VERSION} (commit {FIXTURE_COMMIT}); "
                                      f"fleet workflow pins: {VERSION}.\n")

    def test_content_from_before_the_commit_line_needs_none(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, ".fleet/version", f"{VERSION}\n")
        problems = problems_at_a_release(self, root)
        self.assertTrue(agents_md.needs_commit(VERSION))
        self.assertEqual(problems, [f".fleet/version names no commit for {VERSION} on its line 2, which tools/fleet runs "
                                    f"fleet at; run `fleet sync --to {VERSION}` from fleet at {VERSION}, which writes it"])
        write(root, ".fleet/version", "v1.0.0\n")
        with mock.patch.object(agents_md, "ROOT", tagged_fleet(self, "v1.0.0")):
            problems, _ = drift.drift(root)
        self.assertFalse(any("names no commit" in problem for problem in problems), problems)
        self.assertFalse(agents_md.needs_commit("v1.0.0"))
        self.assertTrue(agents_md.needs_commit("v1.0.1"))
        self.assertTrue(agents_md.needs_commit("v1.1.0"))

    def test_only_content_after_v1_0_0_needs_a_commit_whatever_this_version(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        for content, needs in (("v1.0.0", False), ("v1.1.0", True), ("v2.0.0", True)):
            with self.subTest(content=content):
                write(root, ".fleet/version", f"{content}\n")
                problems, _ = drift.drift(root, FIXTURE_COMMIT)
                missing = f".fleet/version names no commit for {content} on its line 2"
                self.assertEqual(any(problem.startswith(missing) for problem in problems), needs, problems)

    def test_the_apps_own_text_in_claude_md_passes(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        path = root / "CLAUDE.md"
        path.write_text("Before.\n\n" + path.read_text(encoding="utf-8") + "\n- **Haiku**: the app's own line.\n", encoding="utf-8")
        self.assertEqual(run(root)[0], 0, run(root)[2])

    def test_any_edit_outside_the_blocks_passes(self) -> None:
        rng = random.Random(4)
        for case in range(40):
            root = copy(self, rng.choice((WAYPOINT, RUNWAY)), repository=False)
            path = root / "AGENTS.md"
            text = path.read_text(encoding="utf-8")
            spans = [(block.start, block.end) for block in agents_md.blocks(text)]
            lines = [offset for offset, _ in agents_md.lines_with_offsets(text)] + [len(text)]
            free = [offset for offset in lines if not any(start < offset <= end for start, end in spans)]
            at = rng.choice(free)
            path.write_text(text[:at] + rng.choice(("An app line.\n", "\n", "## New heading\n", "- x\n")) + text[at:],
                            encoding="utf-8")
            with self.subTest(case=case):
                self.assertEqual(run(root)[0], 0, run(root)[2])

    def test_content_may_trail_the_pins_within_the_major(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        x, y, _ = agents_md.version_key(VERSION)
        pin(root, f"v{x}.{y + 1}.0")
        self.assertEqual(run(root)[0], 0)

    def test_no_fleet_pins_is_no_pin_check(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        (root / PIN_FILE).unlink()
        code, out, _ = run(root)
        self.assertEqual(code, 0)
        self.assertIn("fleet workflow pins: none.", out)


class Drifted(unittest.TestCase):
    def problems(self, root: Path) -> list[str]:
        return drift.drift(root, FIXTURE_COMMIT)[0]

    def test_a_one_character_edit_inside_a_block_fails(self) -> None:
        rng = random.Random(7)
        for case in range(20):
            root = copy(self, rng.choice((WAYPOINT, RUNWAY)), repository=False)
            path = root / "AGENTS.md"
            text = path.read_text(encoding="utf-8")
            block = rng.choice(agents_md.blocks(text))
            at = rng.randrange(block.body_start, block.body_end)
            changed = text[:at] + ("x" if text[at] != "x" else "y") + text[at + 1:]
            path.write_text(changed, encoding="utf-8")
            with self.subTest(case=case):
                code, _, err = run(root)
                self.assertEqual(code, 1)
                self.assertIn(f"AGENTS.md: the {block.name} block differs from fleet's at {VERSION}", err)

    def test_an_added_line_inside_a_block_fails(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        path = root / "AGENTS.md"
        path.write_text(path.read_text(encoding="utf-8").replace("<!-- fleet:end mistakes -->",
                                                                 "- **Mine**.\n<!-- fleet:end mistakes -->"),
                        encoding="utf-8")
        self.assertEqual(self.problems(root), [f"AGENTS.md: the mistakes block differs from fleet's at {VERSION}; edit it "
                                               "in fleet (agents-md/sections/mistakes.md), not here, or run `fleet sync`"])

    def test_a_marker_version_that_differs_from_the_version_file_fails(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        write(root, ".fleet/version", f"{older(VERSION)}\n{FIXTURE_COMMIT}\n")
        problems = self.problems(root)
        self.assertIn(f"fleet content is at more than one version: .fleet/version {older(VERSION)}, AGENTS.md "
                      f"starting-work {VERSION}, working-in-a-container {VERSION}, mistakes {VERSION}, git-and-prs "
                      f"{VERSION}, CLAUDE.md model-routing {VERSION}; run `fleet sync` at one version", problems)

    def test_an_edited_or_missing_model_policy_fails(self) -> None:
        differs = (f"CLAUDE.md: the model-routing block differs from fleet's at {VERSION}; edit it in fleet "
                   "(agents-md/sections/model-routing.md), not here, or run `fleet sync`")
        missing = f"CLAUDE.md: no model-routing block (fleet sync --to {VERSION} inserts it)"
        text = (WAYPOINT / "CLAUDE.md").read_text(encoding="utf-8")
        for case, changed, problem in (("edited", text.replace("Opus is the default.", "Sonnet is the default."), differs),
                                       ("no block", "# Claude Code notes\n", missing), ("no file", None, missing)):
            with self.subTest(case=case):
                root = copy(self, WAYPOINT, repository=False)
                if changed is None:
                    (root / "CLAUDE.md").unlink()
                else:
                    write(root, "CLAUDE.md", changed)
                self.assertEqual(self.problems(root), [problem])

    def test_an_edited_or_missing_template_fails(self) -> None:
        for name in TEMPLATES:
            with self.subTest(template=name):
                root = copy(self, WAYPOINT, repository=False)
                path = root / ".github" / name
                write(root, f".github/{name}", path.read_text(encoding="utf-8") + "\n")
                self.assertEqual(self.problems(root), [f".github/{name} differs from fleet's at {VERSION}; edit it in fleet "
                                                       f"(templates/github/{name}), not here, or run `fleet sync`"])
                path.unlink()
                self.assertEqual(self.problems(root), [f".github/{name} doesn't exist (fleet sync --to {VERSION} vendors it)"])

    def test_a_block_in_the_wrong_file_fails(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        policy = agents_md.render(agents_md.sections()["model-routing"], VERSION)
        write(root, "AGENTS.md", (root / "AGENTS.md").read_text(encoding="utf-8") + f"\n{policy}\n")
        self.assertEqual(self.problems(root), [f"AGENTS.md: fleet {VERSION} has no model-routing block for this file"])

    def test_a_marker_version_that_differs_in_claude_md_alone_fails(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        path = root / "CLAUDE.md"
        path.write_text(path.read_text(encoding="utf-8").replace(f"model-routing {VERSION}", "model-routing v0.0.1"), encoding="utf-8")
        self.assertIn(f"fleet content is at more than one version: .fleet/version {VERSION}, CLAUDE.md model-routing v0.0.1; run "
                      "`fleet sync` at one version", self.problems(root))

    def test_a_broken_marker_in_claude_md_is_reported_with_what_agents_md_has_wrong(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, "AGENTS.md", (root / "AGENTS.md").read_text(encoding="utf-8").replace("<!-- fleet:end mistakes -->", "x\n<!-- fleet:end mistakes -->"))
        write(root, "CLAUDE.md", "<!-- fleet:begin model-routing -->\n")
        problems = self.problems(root)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(problems[0].startswith("AGENTS.md: the mistakes block differs"), problems)
        self.assertEqual(problems[1], "CLAUDE.md: a malformed fleet marker: `<!-- fleet:begin model-routing -->`")

    def test_markers_at_two_versions_fail(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        path = root / "AGENTS.md"
        path.write_text(path.read_text(encoding="utf-8").replace(f"mistakes {VERSION} -->", "mistakes v0.0.1 -->"),
                        encoding="utf-8")
        problems = self.problems(root)
        self.assertTrue(any("more than one version" in problem and "mistakes v0.0.1" in problem for problem in problems))
        self.assertIn(f"AGENTS.md: can't read fleet's mistakes block at v0.0.1 from {identity.describe()}; run fleet "
                      "drift from fleet at v0.0.1", problems)

    def test_content_ahead_of_the_workflow_pins_fails(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        pin(root, older(VERSION))
        self.assertEqual(self.problems(root), [f"fleet content {VERSION} is newer than the workflow pin {older(VERSION)} "
                                               f"in {PIN_FILE}"])

    def test_pins_in_another_major_fail(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        x, _, _ = agents_md.version_key(VERSION)
        pin(root, f"v{x + 1}.0.0")
        self.assertEqual(self.problems(root), [f"fleet content {VERSION} is another major version than the workflow pin "
                                               f"v{x + 1}.0.0 in {PIN_FILE}"])

    def test_a_pin_without_a_version_comment_fails(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        path = root / PIN_FILE
        path.write_text(path.read_text(encoding="utf-8").replace(f"   # {VERSION}", ""), encoding="utf-8")
        self.assertEqual(self.problems(root), [f"{PIN_FILE}: the fleet pin @0123456789abcdef0123456789abcdef01234567 has "
                                               "no version in a comment (`# vX.Y.Z`)"])

    def test_a_commit_that_differs_from_the_pins_fails(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, ".fleet/version", f"{VERSION}\n{'f' * 40}\n")
        self.assertEqual(problems_at_a_release(self, root), [
            f".fleet/version says fleet {VERSION} is commit {'f' * 40}, but the workflow pins at {VERSION} in {PIN_FILE} name "
            f"{FIXTURE_COMMIT}; run `fleet sync --to {VERSION}`, which takes the pins' commit"])

    def test_a_commit_is_compared_only_with_pins_at_the_contents_version(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        x, y, _ = agents_md.version_key(VERSION)
        pin(root, f"v{x}.{y + 1}.0")
        write(root, ".fleet/version", f"{VERSION}\n{'f' * 40}\n")
        self.assertEqual(problems_at_a_release(self, root), [])

    def test_a_pin_at_the_contents_version_by_a_movable_ref_fails(self) -> None:
        for ref in ("main", VERSION):
            with self.subTest(ref=ref):
                root = copy(self, WAYPOINT, repository=False)
                write(root, ".github/workflows/other.yml", f"jobs:\n  x:\n    uses: AnthonyPluth/fleet/.github/workflows/checks.yml@{ref}   # {VERSION}\n")
                self.assertEqual(self.problems(root), [
                    f".github/workflows/other.yml: the fleet pin at {VERSION} is @{ref}, a ref that can move; pin it by full commit "
                    "SHA (`@<sha>   # vX.Y.Z`)"])
                path = root / PIN_FILE
                path.write_text(path.read_text(encoding="utf-8").replace(FIXTURE_COMMIT, ref), encoding="utf-8")
                self.assertEqual(len(self.problems(root)), 2)

    def test_pins_at_one_version_naming_two_commits_fail(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, ".github/workflows/other.yml", f"jobs:\n  x:\n    uses: AnthonyPluth/fleet/.github/workflows/checks.yml@{'f' * 40}   # {VERSION}\n")
        self.assertEqual(self.problems(root), [
            f"the fleet pins at {VERSION} name more than one commit: {FIXTURE_COMMIT} in {PIN_FILE}; {'f' * 40} in "
            ".github/workflows/other.yml; bump them together (Dependabot's fleet group does)"])

    def test_a_malformed_version_file_fails_naming_the_line(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        for text, problem in ((f"{VERSION}\nabc\n", ".fleet/version line 2 holds 'abc', not a commit (40 hex digits)"),
                              ("latest\n", ".fleet/version holds 'latest', not a version (vX.Y.Z)"),
                              (f"{VERSION}\n{FIXTURE_COMMIT}\nmore\n", ".fleet/version has 3 lines; it holds the version (line 1) "
                                                                        "and the commit it is at (line 2)")):
            with self.subTest(text=text):
                write(root, ".fleet/version", text)
                problems = problems_at_a_release(self, root)
                self.assertIn(f"{problem}; run `fleet sync`", problems)
                self.assertEqual(len(problems), 1, problems)

    def test_spaces_and_tabs_around_the_commit_pass_as_the_shim_reads_them(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        for label, line in (("a leading space", f" {FIXTURE_COMMIT}"), ("a trailing space", f"{FIXTURE_COMMIT} "),
                            ("a leading tab", f"\t{FIXTURE_COMMIT}"), ("a trailing tab", f"{FIXTURE_COMMIT}\t")):
            with self.subTest(label):
                write(root, ".fleet/version", f"{VERSION}\n{line}\n")
                self.assertEqual(self.problems(root), [])

    def test_whitespace_the_shim_keeps_fails_naming_the_line(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        for label, line in (("a trailing carriage return", f"{FIXTURE_COMMIT}\r"), ("a leading carriage return", f"\r{FIXTURE_COMMIT}"),
                            ("a trailing form feed", f"{FIXTURE_COMMIT}\f"), ("a carriage return after a space", f"{FIXTURE_COMMIT} \r")):
            with self.subTest(label):
                write(root, ".fleet/version", f"{VERSION}\n{line}\n")
                problems = problems_at_a_release(self, root)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(problems[0].startswith(f".fleet/version line 2 holds {line!r}: "), problems)
                self.assertTrue(problems[0].endswith("; run `fleet sync`"), problems)

    def test_a_missing_block_version_file_or_agents_md_fails(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        path = root / "AGENTS.md"
        text = path.read_text(encoding="utf-8")
        block = next(each for each in agents_md.blocks(text) if each.name == "git-and-prs")
        path.write_text(text[:block.start] + text[block.end:], encoding="utf-8")
        (root / ".fleet/version").unlink()
        self.assertEqual(problems_at_a_release(self, root), [f"AGENTS.md: no git-and-prs block (fleet sync --to {VERSION} inserts it)",
                                                             ".fleet/version doesn't exist (fleet sync writes it)"])
        path.unlink()
        self.assertIn("AGENTS.md doesn't exist (fleet sync writes its blocks)", self.problems(root))

    def test_a_broken_marker_is_reported(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        path = root / "AGENTS.md"
        path.write_text(path.read_text(encoding="utf-8").replace("<!-- fleet:end mistakes -->\n", ""), encoding="utf-8")
        self.assertEqual(run(root)[0], 1)

    def test_problems_are_annotations_on_github_actions(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        pin(root, older(VERSION))
        code, _, err = run(root, actions=True)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("::error::fleet content "))

    def test_no_root_exits_2(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(Path, "cwd", return_value=Path("/")):
            self.assertEqual(cli.main(["drift"]), 2)

    def test_an_own_commit_that_isnt_a_commit_exits_2(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        for given in ("abc", FIXTURE_COMMIT.upper(), FIXTURE_COMMIT + "0"):
            with self.subTest(given=given):
                code, out, err = run(root, own=given)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(f"fleet drift: --own-commit {given[:40]!r} isn't a commit (40 hex digits)", err)


class OtherVersions(unittest.TestCase):
    def fleet(self) -> Path:
        root = temporary(self) / "fleet"
        for name, section in agents_md.sections().items():
            front = f"---\nheading: {section.heading}\nfile: {section.file}\n---\n"
            write(root, f"agents-md/sections/{name}.md", front + section.body.replace("Layout", "Old layout"))
        git(root, "init", "-q", "-b", "main")
        commit(root, "chore: an older fleet")
        git(root, "tag", "v0.0.5")
        return root

    def consumer(self, fleet: Path, sections: dict[str, agents_md.Section], at: str) -> Path:
        root = copy(self, WAYPOINT, repository=False)
        for file in agents_md.FILES:
            path = root / file
            shipped = agents_md.in_file(sections, file)
            path.write_text(agents_md.sync(path.read_text(encoding="utf-8"), shipped, "v0.0.5", file)[0], encoding="utf-8")
        write(root, ".fleet/version", f"v0.0.5\n{at}\n")
        pin(root, "v0.0.5")
        workflow = root / PIN_FILE
        workflow.write_text(workflow.read_text(encoding="utf-8").replace(FIXTURE_COMMIT, at), encoding="utf-8")
        marketplace.sync(root, "v0.0.5")
        return root

    def test_blocks_at_an_older_tag_are_read_from_fleets_history(self) -> None:
        fleet = self.fleet()
        old = agents_md.sections_at("v0.0.5", False, fleet)
        assert old is not None
        root = self.consumer(fleet, old, FIXTURE_COMMIT)
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertEqual(drift.drift(root)[0], [])
            path = root / "AGENTS.md"
            path.write_text(path.read_text(encoding="utf-8").replace("**Old layout**", "**Layout**"), encoding="utf-8")
            self.assertEqual(drift.drift(root)[0], ["AGENTS.md: the mistakes block differs from fleet's at v0.0.5; edit "
                                                    "it in fleet (agents-md/sections/mistakes.md), not here, or run "
                                                    "`fleet sync`"])

    def test_content_from_before_the_policy_needs_no_claude_md(self) -> None:
        fleet = self.fleet()
        root = self.consumer(fleet, agents_md.sections(fleet), FIXTURE_COMMIT)
        (root / "CLAUDE.md").unlink()
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertEqual(drift.drift(root)[0], ["CLAUDE.md: no model-routing block (fleet sync --to v0.0.5 inserts it)"])
            git(fleet, "rm", "-q", "agents-md/sections/model-routing.md")
            for section in sorted((fleet / agents_md.SECTIONS).glob("*.md")):
                section.write_text(section.read_text(encoding="utf-8").replace("file: AGENTS.md\n", ""), encoding="utf-8")
            commit(fleet, "chore: a fleet from before the policy")
            git(fleet, "tag", "-f", "v0.0.5")
            for text in (None, "# Claude Code notes\n\n## Model routing\n\nThe app's own words.\n"):
                with self.subTest(text=text):
                    if text:
                        write(root, "CLAUDE.md", text)
                    problems, summary = drift.drift(root)
                    self.assertEqual(problems, [])
                    self.assertTrue(summary.startswith("4 AGENTS.md blocks, 0 vendored files and .fleet/version at v0.0.5 "), summary)

    def test_content_from_before_the_templates_leaves_the_apps_own_alone(self) -> None:
        fleet = self.fleet()
        root = self.consumer(fleet, agents_md.sections(fleet), FIXTURE_COMMIT)
        for name in TEMPLATES:
            write(root, f".github/{name}", "The app's own.\n")
        shutil.copytree(agents_md.ROOT / "templates", fleet / "templates")
        commit(fleet, "feat: a newer fleet with the templates")
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertEqual(len(vendor.shipped_at("v0.0.5", True) or {}), len(TEMPLATES))
            self.assertEqual(drift.drift(root)[0], [])

    def test_content_at_this_fleets_commit_is_read_from_its_files_and_at_another_from_the_tag(self) -> None:
        fleet = self.fleet()
        head = git(fleet, "rev-parse", "HEAD").strip()
        path = fleet / "agents-md/sections/mistakes.md"
        path.write_text(path.read_text(encoding="utf-8").replace("Old layout", "Newer layout"), encoding="utf-8")
        self.assertIn("Newer layout", (agents_md.sections_at("v0.0.5", True, fleet) or {})["mistakes"].body)
        self.assertIn("Old layout", (agents_md.sections_at("v0.0.5", False, fleet) or {})["mistakes"].body)
        root = self.consumer(fleet, agents_md.sections(fleet), head)
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertEqual(identity.commit(fleet), head)
            self.assertEqual(drift.drift(root)[0], [])
            other = "f" * 40
            for relative in (".fleet/version", PIN_FILE):
                target = root / relative
                target.write_text(target.read_text(encoding="utf-8").replace(head, other), encoding="utf-8")
            self.assertEqual(drift.drift(root)[0], ["AGENTS.md: the mistakes block differs from fleet's at v0.0.5; edit "
                                                    "it in fleet (agents-md/sections/mistakes.md), not here, or run "
                                                    "`fleet sync`"])
            self.assertEqual(drift.drift(root, other)[0], [])

    def test_the_version_alone_no_longer_makes_content_this_fleets(self) -> None:
        fleet = self.fleet()
        path = fleet / "agents-md/sections/mistakes.md"
        path.write_text(path.read_text(encoding="utf-8").replace("Old layout", "Newer layout"), encoding="utf-8")
        root = self.consumer(fleet, agents_md.sections(fleet), FIXTURE_COMMIT)
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertIn("AGENTS.md: the mistakes block differs from fleet's at v0.0.5; edit it in fleet "
                          "(agents-md/sections/mistakes.md), not here, or run `fleet sync`", drift.drift(root)[0])
            self.assertEqual(drift.drift(root, FIXTURE_COMMIT)[0], [])

    def test_an_installed_fleet_reads_content_at_its_own_commit_from_its_files(self) -> None:
        site = temporary(self) / "site-packages"
        for directory in ("agents-md", "plugins", "shim", "templates"):
            shutil.copytree(agents_md.ROOT / directory, site / directory, ignore=shutil.ignore_patterns("__pycache__"))
        root = copy(self, WAYPOINT, repository=False)
        with mock.patch.object(agents_md, "ROOT", site), mock.patch.object(identity, "installed_commit", return_value=FIXTURE_COMMIT):
            self.assertEqual(drift.drift(root)[0], [])
        with mock.patch.object(agents_md, "ROOT", site), mock.patch.object(identity, "installed_commit", return_value="f" * 40):
            problems = drift.drift(root)[0]
        self.assertIn(f"AGENTS.md: can't read fleet's mistakes block at {VERSION} from fleet at commit {'f' * 40}; run "
                      f"fleet drift from fleet at {VERSION}", problems)
        self.assertIn(f"can't read fleet's vendored files at {VERSION} from fleet at commit {'f' * 40}; run fleet drift "
                      f"from fleet at {VERSION}", problems)

    def test_an_unknown_tag_cannot_be_compared(self) -> None:
        fleet = self.fleet()
        self.assertIsNone(agents_md.sections_at("v9.9.9", False, fleet))
        self.assertIsNone(agents_md.sections_at("v9.9.9", False, temporary(self)))


def older_fleet(test: unittest.TestCase, change: Callable[[Path], object] = lambda tools: None) -> Path:
    root = temporary(test) / "fleet"
    ignored = shutil.ignore_patterns("__pycache__")
    for directory in ("agents-md", "plugins", "shim", "templates", "fleet_tools"):
        shutil.copytree(agents_md.ROOT / directory, root / directory, ignore=ignored)
    change(root / "fleet_tools")
    git(root, "init", "-q", "-b", "main")
    commit(root, "chore: fleet at a release")
    git(root, "tag", VERSION)
    shutil.rmtree(root / "fleet_tools")
    shutil.copytree(agents_md.ROOT / "fleet_tools", root / "fleet_tools", ignore=ignored)
    commit(root, "feat: a newer fleet")
    return root


def differ(tools: Path) -> None:
    template = tools / "workflow_templates" / "mining-tasks.yml"
    template.write_text(template.read_text(encoding="utf-8") + "# an older template\n", encoding="utf-8")
    code = tools / "callers.py"
    code.write_text(code.read_text(encoding="utf-8") + OLDER_CODE, encoding="utf-8")


def without_the_command(tools: Path) -> None:
    code = tools / "cli.py"
    text, found = re.subn(r'(?m)^register\("workflows", .*\n', "", code.read_text(encoding="utf-8"))
    assert found == 1
    code.write_text(text, encoding="utf-8")


def edit(root: Path, name: str, old: str, new: str) -> None:
    text = (root / name).read_text(encoding="utf-8")
    assert old in text, f"{name} has no {old!r}"
    write(root, name, text.replace(old, new))


def generated(root: Path) -> list[Path]:
    return [path for path in callers.workflow_files(root) if callers.is_generated(path)]


class Workflows(unittest.TestCase):
    def app(self, fixture: Path = APPS[0]) -> Path:
        root = copy(self, fixture, repository=False)
        sync.sync(root, VERSION, commit=FIXTURE_COMMIT)
        return root

    def bump(self, root: Path) -> None:
        x, y, _ = agents_md.version_key(VERSION)
        for path in callers.workflow_files(root):
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace(f"{FIXTURE_COMMIT}   # {VERSION}", f"{'b' * 40}   # v{x}.{y + 1}.0"), encoding="utf-8")

    def test_an_app_with_generated_workflows_has_no_drift_and_counts_them(self) -> None:
        for fixture in APPS:
            with self.subTest(app=fixture.name):
                root = self.app(fixture)
                code, out, err = run(root)
                self.assertEqual((code, err), (0, ""))
                count = len(generated(root))
                self.assertGreater(count, 1)
                self.assertIn(f" vendored files, {count} generated workflows and .fleet/version at {VERSION} (commit {FIXTURE_COMMIT}); ", out)

    def test_a_pin_bump_passes_while_the_content_trails(self) -> None:
        fleet = older_fleet(self)
        for fixture in APPS:
            with self.subTest(app=fixture.name):
                root = self.app(fixture)
                self.bump(root)
                self.assertNotIn(FIXTURE_COMMIT, "".join(path.read_text(encoding="utf-8") for path in callers.workflow_files(root)))
                with mock.patch.object(agents_md, "ROOT", fleet):
                    problems, summary = drift.drift(root)
                self.assertEqual(problems, [])
                self.assertIn(f" {len(generated(root))} generated workflows ", summary)

    def test_an_edit_fails_even_in_a_bump(self) -> None:
        root = self.app()
        self.bump(root)
        edit(root, TASK, "issues: write", "issues: read")
        edit(root, ".github/workflows/preview.yml", "jobs:", "# the app's own\njobs:")
        with mock.patch.object(agents_md, "ROOT", older_fleet(self)):
            (problem,) = drift.drift(root)[0]
        self.assertTrue(problem.startswith(f"{TASK}: differs from "), problem)

    def test_older_content_is_checked_by_its_own_fleet(self) -> None:
        fleet, root = older_fleet(self, differ), self.app()
        named = [f"{name}: differs from " for name in (TASK, MINING)]
        with mock.patch.object(agents_md, "ROOT", fleet):
            problems = drift.drift(root)[0]
            self.assertEqual([problem[:len(name)] for problem, name in zip(problems, named, strict=True)], named)
            edit(root, TASK, "default-model: opus", "default-model: older")
            write(root, MINING, (root / MINING).read_text(encoding="utf-8") + "# an older template\n")
            self.assertEqual(drift.drift(root)[0], [])
            problems = drift.drift(root, FIXTURE_COMMIT)[0]
            self.assertEqual([problem[:len(name)] for problem, name in zip(problems, named, strict=True)], named)

    def test_a_tag_without_the_command_says_what_to_do(self) -> None:
        root = self.app()
        with mock.patch.object(agents_md, "ROOT", older_fleet(self, without_the_command)):
            self.assertEqual(drift.drift(root)[0], [f"fleet {VERSION} has no fleet workflows: sync the content to a newer fleet first"])

    def test_a_fleet_that_cant_read_the_tag_says_so(self) -> None:
        root = self.app()
        fleet = older_fleet(self)
        git(fleet, "tag", "-d", VERSION)
        git(fleet, "branch", VERSION)
        site = temporary(self) / "site-packages"
        shutil.copytree(fleet, site, ignore=shutil.ignore_patterns(".git"))
        for where in (fleet, site):
            with self.subTest(fleet=where.name), mock.patch.object(agents_md, "ROOT", where):
                self.assertIn(f"can't read fleet's workflow templates at {VERSION} from {identity.describe(where)}; run fleet drift from "
                              f"fleet at {VERSION}", drift.drift(root)[0])

    def test_a_changed_setting_fails_until_it_is_rendered(self) -> None:
        for own in (True, False):
            with self.subTest(own=own), mock.patch.object(agents_md, "ROOT", older_fleet(self)):
                root = self.app()
                taken = FIXTURE_COMMIT if own else None
                settings = (root / "pyproject.toml").read_text(encoding="utf-8")
                edit(root, "pyproject.toml", "own = [", 'own = ["agent-task.yml", ')
                (problem,) = drift.drift(root, taken)[0]
                self.assertTrue(problem.startswith(f"{TASK}: is in [tool.fleet.workflows] `own` and starts with the generated note"), problem)
                edit(root, TASK, f"{callers.NOTE}\n", "")
                edit(root, TASK, "default-model: opus", "default-model: sonnet")
                self.assertEqual(drift.drift(root, taken)[0], [])
                write(root, "pyproject.toml", settings)
                (problem,) = drift.drift(root, taken)[0]
                self.assertTrue(problem.startswith(f"{TASK}: differs from "), problem)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["workflows", "--root", str(root)]), 0)
                self.assertEqual(drift.drift(root, taken)[0], [])

    def test_a_workflow_nobody_declared_fails(self) -> None:
        root = self.app()
        write(root, ".github/workflows/more.yml", "name: More\non:\n  push:\njobs: {}\n")
        words = ".github/workflows/more.yml: neither generated nor in [tool.fleet.workflows] `own`; add it there, or delete it"
        with mock.patch.object(agents_md, "ROOT", older_fleet(self)):
            self.assertEqual(drift.drift(root)[0], [words])
            self.assertEqual(drift.drift(root, FIXTURE_COMMIT)[0], [words])

    def test_a_bad_setting_is_one_problem_beside_the_others(self) -> None:
        root = self.app()
        edit(root, "pyproject.toml", "own = [", "ownn = [")
        (root / "tools/fleet").unlink()
        unknown = "[tool.fleet.workflows] has unknown key(s) 'ownn'; it takes "
        with mock.patch.object(agents_md, "ROOT", older_fleet(self)):
            for taken, ending in ((FIXTURE_COMMIT, ""), (None, f" (read by fleet {VERSION}, the content's)")):
                with self.subTest(own=taken is not None):
                    missing, problem = drift.drift(root, taken)[0]
                    self.assertTrue(missing.startswith("tools/fleet doesn't exist"), missing)
                    self.assertTrue(problem.startswith(unknown) and problem.endswith(ending), problem)

    def test_what_stops_the_rendering_is_reported_as_it_is(self) -> None:
        with mock.patch.object(callers, "check", side_effect=callers.CallersError(["one problem", "another"])):
            self.assertEqual(drift.drift(self.app(), FIXTURE_COMMIT)[0], ["one problem", "another"])

    def test_an_older_fleets_problems_are_annotated_once_on_github(self) -> None:
        root = self.app()
        (root / TASK).unlink()
        with mock.patch.object(agents_md, "ROOT", older_fleet(self)):
            code, out, err = run(root, actions=True, own=None)
        self.assertEqual((code, out), (1, ""))
        self.assertRegex(err, rf"\A::error::{re.escape(TASK)}: isn't there[^\n]*\n\Z")

    def test_an_app_without_the_table_is_checked_as_before(self) -> None:
        never = mock.Mock(side_effect=AssertionError("an app without the table reached the generated workflows"))
        broken = '[tool.fleet]\nskills = "x"\n[[["\n'
        fleet = tagged_fleet(self)
        for fixture in (WAYPOINT, RUNWAY):
            for settings in ("the fixture's", None, broken, "[tool]\nfleet = 1\n", "[tool.fleet.ci]\nunknown = 1\n"):
                with self.subTest(app=fixture.name, settings=settings), \
                        mock.patch.multiple(callers, check=never, check_at=never, is_generated=never):
                    root = copy(self, fixture, repository=False)
                    if settings is None:
                        (root / "pyproject.toml").unlink()
                    elif settings != "the fixture's":
                        write(root, "pyproject.toml", settings)
                    write(root, TASK, f"{callers.NOTE}\nname: Agent task\n")
                    vendored = len(vendor.shipped_at(VERSION, own=True) or {})
                    at = f"{VERSION} (commit {FIXTURE_COMMIT}); fleet workflow pins: {VERSION}"
                    last = f"4 AGENTS.md blocks, 1 CLAUDE.md block, {vendored} vendored files and .fleet/version at {at}"
                    self.assertEqual(run(root), (0, f"fleet drift: no drift: {last}.\n", ""))
                    if settings in ("the fixture's", broken):
                        with mock.patch.object(agents_md, "ROOT", fleet):
                            self.assertEqual(drift.drift(root), ([], last))
                    (root / "tools/fleet").unlink()
                    self.assertEqual(run(root), (1, "", f"tools/fleet doesn't exist (fleet sync --to {VERSION} vendors it)\n"))

    def test_the_last_line_counts_none_one_or_more(self) -> None:
        for count, words in ((0, " vendored files and .fleet/version"), (1, " vendored files, 1 generated workflow and .fleet/version"),
                             (2, " vendored files, 2 generated workflows and .fleet/version")):
            with self.subTest(count=count):
                root = self.app()
                for path in generated(root)[count:]:
                    path.write_text(f"name: Own {path.stem}\non:\n  push:\njobs: {{}}\n", encoding="utf-8")
                own = ", ".join(f'"{path.name}"' for path in callers.workflow_files(root) if not callers.is_generated(path))
                write(root, "pyproject.toml", f"[tool.fleet.workflows]\nown = [{own}]\n")
                code, out, err = run(root)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(words, out)

    def test_settings_that_cant_be_read_fail_an_app_that_has_the_table(self) -> None:
        root = self.app()
        write(root, "pyproject.toml", (root / "pyproject.toml").read_text(encoding="utf-8") + '[[["\n')
        (problem,) = drift.drift(root, FIXTURE_COMMIT)[0]
        self.assertIn("pyproject.toml isn't valid TOML", problem)


if __name__ == "__main__":
    unittest.main()
