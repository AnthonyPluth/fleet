import base64
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import sync_fixture
from consumers import (
    FIXTURE_VERSION,
    FIXTURES,
    RUNWAY,
    STANDARD_LIBRARY_FIRST,
    WAYPOINT,
    commit,
    copy,
    git,
    shadow_the_standard_library,
    temporary,
    write,
)

from fleet_tools import (
    agents_md,
    cli,
    drift,
    identity,
    release,
    self_check,
    sync_workflow,
    vendor,
    workflow_pins,
)

ROOT = cli.ROOT
VERSION = FIXTURE_VERSION
BUILT = identity.commit(ROOT) or ""
WORKFLOWS = ROOT / ".github" / "workflows"
SYNC = WORKFLOWS / "sync.yml"
CHECKS = WORKFLOWS / "checks.yml"
SELF_TEST = WORKFLOWS / "self-test.yml"
DRIFTED = FIXTURES / "drifted"
PIN_FILE = ".github/workflows/merge-gate.yml"
SHA_PIN = re.compile(r"@([0-9a-f]{40})\s+# v\d+\.\d+\.\d+$")
CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Unreleased work.

## [1.2.0] - 2026-03-01

### Added

- A third thing.

## [1.1.0] - 2026-02-01

### Changed

- A second thing.

## [1.0.0] - 2026-01-01

### Added

- The first release.
"""
PUSH_STEP = "Push the branch and open or update the pull request"
CODEX_STEP = "Ask Codex to review the pull request"
TOKEN_ACTION = "actions/create-github-app-token@"
STUB_GH = """
import json
import os
import subprocess
import sys

args = sys.argv[1:]
with open(os.environ["GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"args": args, "token": os.environ.get("GH_TOKEN")}) + chr(10))
method = args[args.index("-X") + 1] if "-X" in args else "GET"
path = next(arg for arg in args if "/" in arg).split("?")[0]
with open(os.environ["GH_ANSWERS"], encoding="utf-8") as recorded:
    answers = json.load(recorded)
if f"{method} {path}" not in answers:
    print(json.dumps({"message": "Not Found", "status": "404"}), end="")
    sys.exit("gh: Not Found (HTTP 404)")
answer = json.dumps(answers[f"{method} {path}"])
if "--jq" in args:
    subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=answer, text=True, check=True)
else:
    print(answer)
"""
Node = dict[str, Any]


def mapping(node: object) -> Node:
    assert isinstance(node, dict), node
    return node


def parsed(path: Path) -> Node:
    return mapping(self_check.parse(path.read_text(encoding="utf-8")))


def steps_of(workflow: Node, job: str) -> list[Node]:
    steps = mapping(workflow["jobs"])[job]["steps"]
    assert isinstance(steps, list)
    return [mapping(step) for step in steps]


def step_sources(text: str, job: str) -> dict[str, str]:
    found = re.search(rf"^  {re.escape(job)}:\n(.*?)(?=^  \S|\Z)", text, re.MULTILINE | re.DOTALL)
    assert found, job
    steps = found.group(1).split("    steps:\n", 1)[1]
    sources = {}
    for chunk in re.split(r"^      - ", steps, flags=re.MULTILINE):
        if all(line.strip().startswith("#") for line in chunk.splitlines() if line.strip()):
            continue
        name = re.search(r"^name: (.*)$", chunk, re.MULTILINE)
        if name is None:
            uses = re.search(r"^uses: (.*)$", chunk, re.MULTILINE)
            path = re.search(r"^ +path: (.*)$", chunk, re.MULTILINE)
            assert uses, chunk
            key = uses.group(1).strip() + (f" path: {path.group(1).strip()}" if path else "")
        else:
            key = name.group(1).strip()
        assert key not in sources, key
        sources[key] = chunk
    return sources


def run_bodies(text: str) -> list[str]:
    return [body for _, body in re.findall(r"^( +)run: \|\n((?:\1  .*\n|\n)+)", text, re.MULTILINE)]


def consumer(test: unittest.TestCase, pins: str, content: str) -> Path:
    return sync_fixture.build(temporary(test) / "app", pins, content)


def plan_cli(root: Path, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["sync-plan", "--root", str(root), *args])
    return code, out.getvalue(), err.getvalue()


class Planner(unittest.TestCase):
    def test_pins_a_minor_ahead_plan_a_sync_pull_request(self) -> None:
        found = sync_workflow.plan(consumer(self, "v1.1.0", "v1.0.0"))
        self.assertEqual((found.action, found.content, found.pin), ("sync", "v1.0.0", "v1.1.0"))
        self.assertEqual(found.files, (".github/workflows/merge-gate.yml", ".github/workflows/sync.yml"))
        self.assertEqual(found.title, "chore: fleet content v1.1.0")

    def test_pins_a_patch_ahead_plan_a_sync_too(self) -> None:
        self.assertEqual(sync_workflow.plan(consumer(self, "v1.0.3", "v1.0.0")).action, "sync")

    def test_pins_equal_to_the_content_plan_nothing(self) -> None:
        found = sync_workflow.plan(consumer(self, "v1.0.0", "v1.0.0"))
        self.assertEqual((found.action, found.title), ("none", ""))
        self.assertIn("agree at v1.0.0", found.reason)

    def test_pins_a_major_ahead_plan_the_migration_issue(self) -> None:
        found = sync_workflow.plan(consumer(self, "v2.0.0", "v1.0.0"))
        self.assertEqual(found.action, "migration")
        self.assertEqual(found.title, "fleet v2 needs a migration: see CHANGELOG")
        self.assertEqual(sync_workflow.plan(consumer(self, "v3.1.0", "v1.4.0")).title, "fleet v3 needs a migration: see CHANGELOG")

    def test_pins_that_disagree_fail_naming_the_files(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        path = root / ".github/workflows/sync.yml"
        path.write_text(path.read_text(encoding="utf-8").replace("# v1.1.0", "# v1.2.0"), encoding="utf-8")
        with self.assertRaises(sync_workflow.PlanError) as raised:
            sync_workflow.plan(root)
        self.assertEqual(str(raised.exception), "the fleet pins disagree: v1.1.0 in .github/workflows/merge-gate.yml; v1.2.0 in "
                                                ".github/workflows/sync.yml; bump them together (Dependabot's fleet group does)")
        code, out, err = plan_cli(root)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(".github/workflows/merge-gate.yml", err)
        self.assertIn(".github/workflows/sync.yml", err)

    def test_a_pin_without_a_version_comment_fails(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        path = root / PIN_FILE
        path.write_text(path.read_text(encoding="utf-8").replace("   # v1.1.0", ""), encoding="utf-8")
        with self.assertRaises(sync_workflow.PlanError) as raised:
            sync_workflow.plan(root)
        self.assertIn(f"{PIN_FILE}: the fleet pin @{BUILT} has no version", str(raised.exception))

    def test_the_plan_carries_the_pins_commit_and_pins_at_two_commits_fail(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        self.assertEqual(sync_workflow.plan(root).commit, BUILT)
        path = root / PIN_FILE
        path.write_text(path.read_text(encoding="utf-8").replace(BUILT, "f" * 40), encoding="utf-8")
        with self.assertRaises(sync_workflow.PlanError) as raised:
            sync_workflow.plan(root)
        self.assertEqual(str(raised.exception), f"the fleet pins at v1.1.0 name more than one commit: {BUILT} in "
                                                f".github/workflows/sync.yml; {'f' * 40} in {PIN_FILE}; bump them together "
                                                "(Dependabot's fleet group does)")

    def test_pins_that_name_no_commit_cannot_be_synced_to(self) -> None:
        for content in ("v1.0.0", "v1.1.0"):
            for every in (True, False):
                with self.subTest(content=content, every=every):
                    root = consumer(self, "v1.1.0", content)
                    paths = sorted((root / ".github/workflows").glob("*.yml")) if every else [root / PIN_FILE]
                    for path in paths:
                        path.write_text(path.read_text(encoding="utf-8").replace(f"@{BUILT}", "@main"),
                                        encoding="utf-8")
                    with self.assertRaises(sync_workflow.PlanError) as raised:
                        sync_workflow.plan(root)
                    self.assertIn(f"{PIN_FILE}: the fleet pin at v1.1.0 is @main, a ref that can move; pin it by full "
                                  "commit SHA", str(raised.exception))
        self.assertEqual(sync_workflow.plan(consumer(self, "v1.0.0", "v1.0.0")).commit, BUILT)

    def test_pins_moved_to_another_commit_at_the_same_version_sync(self) -> None:
        root = consumer(self, "v1.1.0", "v1.1.0")
        self.assertEqual(sync_workflow.plan(root).action, "none")
        other = "f" * 40
        for path in (root / ".github/workflows").glob("*.yml"):
            path.write_text(path.read_text(encoding="utf-8").replace(BUILT, other), encoding="utf-8")
        found = sync_workflow.plan(root)
        self.assertEqual((found.action, found.commit), ("sync", other))
        self.assertIn(f"commit {other}; .fleet/version names {BUILT}", found.reason)
        write(root, ".fleet/version", "v1.1.0\n")
        found = sync_workflow.plan(root)
        self.assertEqual(found.action, "sync")
        self.assertIn(".fleet/version names no commit", found.reason)
        root = consumer(self, "v1.0.0", "v1.0.0")
        write(root, ".fleet/version", "v1.0.0\n")
        self.assertEqual(sync_workflow.plan(root).action, "none")

    def test_a_version_file_with_a_malformed_commit_fails(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        write(root, ".fleet/version", "v1.0.0\nnot-a-commit\n")
        with self.assertRaises(sync_workflow.PlanError) as raised:
            sync_workflow.plan(root)
        self.assertEqual(str(raised.exception), ".fleet/version line 2 holds 'not-a-commit', not a commit (40 hex digits)")
        write(root, ".fleet/version", "v1.0.0\n")
        self.assertEqual(sync_workflow.plan(root).action, "sync")

    def test_a_commit_with_whitespace_around_it_is_read_as_the_shim_reads_it(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        for line in (f" {'a' * 40}", f"{'a' * 40} ", f"\t{'a' * 40}", f"{'a' * 40}\t"):
            with self.subTest(line=line):
                write(root, ".fleet/version", f"v1.0.0\n{line}\n")
                self.assertEqual(sync_workflow.content_version(root).commit, "a" * 40)
        for line in (f"{'a' * 40}\r", f"\r{'a' * 40}"):
            with self.subTest(line=line):
                write(root, ".fleet/version", f"v1.0.0\n{line}\n")
                with self.assertRaises(sync_workflow.PlanError) as raised:
                    sync_workflow.plan(root)
                self.assertTrue(str(raised.exception).startswith(f".fleet/version line 2 holds {line!r}: "))

    def test_content_newer_than_the_pins_fails(self) -> None:
        with self.assertRaises(sync_workflow.PlanError) as raised:
            sync_workflow.plan(consumer(self, "v1.0.0", "v1.1.0"))
        self.assertIn("fleet content v1.1.0 is newer than the workflow pin v1.0.0", str(raised.exception))

    def test_no_version_file_fails_asking_for_the_first_sync_by_hand(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        (root / ".fleet/version").unlink()
        with self.assertRaises(sync_workflow.PlanError) as raised:
            sync_workflow.plan(root)
        self.assertIn(".fleet/version doesn't exist: adopt fleet's content by hand first", str(raised.exception))
        write(root, ".fleet/version", "nonsense\n")
        with self.assertRaises(sync_workflow.PlanError):
            sync_workflow.plan(root)

    def test_no_fleet_pin_is_nothing_to_do(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        (root / PIN_FILE).unlink()
        found = sync_workflow.plan(root)
        self.assertEqual((found.action, found.pin), ("none", ""))
        self.assertIn("no fleet pin", found.reason)

    def test_the_fixture_consumers_are_in_step(self) -> None:
        for fixture in (WAYPOINT, RUNWAY):
            self.assertEqual(sync_workflow.plan(fixture).action, "none")

    def test_the_command_prints_the_plan_as_outputs(self) -> None:
        code, out, err = plan_cli(consumer(self, "v1.1.0", "v1.0.0"))
        self.assertEqual((code, err), (0, ""))
        lines = dict(line.split("=", 1) for line in out.splitlines())
        self.assertEqual(lines["action"], "sync")
        self.assertEqual(lines["pin"], "v1.1.0")
        self.assertEqual(lines["commit"], BUILT)
        self.assertEqual(lines["content"], "v1.0.0")
        self.assertEqual(lines["title"], "chore: fleet content v1.1.0")
        self.assertEqual(lines["branch"], "fleet/sync")
        self.assertEqual(lines["files"], ".github/workflows/merge-gate.yml, .github/workflows/sync.yml")
        for value in lines.values():
            self.assertNotIn("\n", value)

    def test_a_failure_is_an_annotation_on_github_actions(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        (root / ".fleet/version").unlink()
        with mock.patch.dict("os.environ", {"GITHUB_ACTIONS": "true"}):
            code, _, err = plan_cli(root)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("::error::fleet sync-plan: "))

    def test_no_root_exits_2(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(Path, "cwd", return_value=Path("/")):
            self.assertEqual(cli.main(["sync-plan"]), 2)


class Changelog(unittest.TestCase):
    def test_the_entries_between_two_versions_in_file_order(self) -> None:
        between = sync_workflow.changelog_between(CHANGELOG, "v1.0.0", "v1.2.0")
        self.assertEqual(between, "## [1.2.0] - 2026-03-01\n\n### Added\n\n- A third thing.\n\n## [1.1.0] - 2026-02-01\n\n"
                                  "### Changed\n\n- A second thing.\n")
        self.assertNotIn("Unreleased", between)
        self.assertNotIn("first release", between)

    def test_one_version_up(self) -> None:
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.1.0", "v1.2.0"), "## [1.2.0] - 2026-03-01\n\n### Added\n\n- A third thing.\n")

    def test_no_entry_between_says_so(self) -> None:
        self.assertEqual(sync_workflow.changelog_between("# Changelog\n\n## [Unreleased]\n\n- x\n", "v1.0.0", "v1.1.0"),
                         "The CHANGELOG at v1.1.0 has no entry between v1.0.0 and v1.1.0.\n")

    def test_fleets_own_changelog_parses(self) -> None:
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIsInstance(sync_workflow.changelog_between(text, "v0.0.0", "v99.0.0", sync_workflow.release_notes(ROOT)), str)


FIRST_RELEASE = (
    ("dry-run-never-carries-forward", "fix: the self-test's dry runs never carry a review verdict forward (#138)"),
    ("agent-review-narrow-claude-risky", "feat!: the second review no longer counts a skill's reference documents as always "
                                         "risky (#139)"),
    ("release-planner", "feat: fleet's release planner, notes from two tags and a title check (#141)"),
    ("release-on-merge", "feat: every merge to main is a release, and nothing in fleet's tree names its version (#142)"),
)


class AcrossTheFreeze(unittest.TestCase):
    LATER = ("## [1.3.0] - 2026-04-01\n\n### Added\n\n- A fourth thing.\n",
             "## [1.4.0] - 2026-05-01\n\n### Changed\n\n- **Breaking:** A fifth thing.\n")

    def test_the_releases_after_the_freeze_come_from_their_notes_newest_first(self) -> None:
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.1.0", "v1.4.0", self.LATER),
                         "## [1.4.0] - 2026-05-01\n\n### Changed\n\n- **Breaking:** A fifth thing.\n\n"
                         "## [1.3.0] - 2026-04-01\n\n### Added\n\n- A fourth thing.\n\n"
                         "## [1.2.0] - 2026-03-01\n\n### Added\n\n- A third thing.\n")
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.0.0", "v1.3.0", self.LATER).split("\n", 1)[0],
                         "## [1.3.0] - 2026-04-01")
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.3.0", "v1.4.0", self.LATER), self.LATER[1])
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.4.0", "v1.4.1", self.LATER),
                         "The CHANGELOG at v1.4.1 has no entry between v1.4.0 and v1.4.1.\n")

    def fleet_across_the_last_fold(self) -> Path:
        fleet = temporary(self) / "fleet-pin"
        write(fleet, "CHANGELOG.md", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        git(fleet, "init", "-q", "-b", "main")
        commit(fleet, "chore: release v3.1.0")
        git(fleet, "tag", "v3.1.0")
        notes = ROOT / release.RELEASE_NOTES
        write(fleet, "changelog.d/released/4.1.0.md", (notes / "4.1.0.md").read_text(encoding="utf-8"))
        write(fleet, "changelog.d/trivy-ignore-purl-rules.md", "---\nkind: fixed\n---\nLate, folded into 5.0.0 (#133).\n")
        commit(fleet, "chore: release v4.1.0 (#135)")
        git(fleet, "tag", "v4.1.0")
        (fleet / "changelog.d/trivy-ignore-purl-rules.md").unlink()
        write(fleet, "changelog.d/released/5.0.0.md", (notes / "5.0.0.md").read_text(encoding="utf-8"))
        commit(fleet, "chore: release v5.0.0 (#137)")
        git(fleet, "tag", "v5.0.0")
        for name, title in FIRST_RELEASE:
            write(fleet, f"changelog.d/{name}.md", (ROOT / release.FRAGMENTS / f"{name}.md").read_text(encoding="utf-8"))
            commit(fleet, title)
        git(fleet, "tag", "v6.0.0")
        write(fleet, "changelog.d/a-later-fix.md", "---\nkind: fixed\n---\nA later fix (#200).\n")
        commit(fleet, "fix: a later fix (#200)")
        git(fleet, "tag", "v6.0.1")
        return fleet

    def body_across(self, fleet: Path, pins: str, content: str) -> str:
        git(fleet, "checkout", "-q", pins)
        out = temporary(self) / "body.md"
        code, _, err = plan_cli(consumer(self, pins, content), "--changelog", str(fleet / "CHANGELOG.md"), "--body", str(out))
        self.assertEqual((code, err), (0, ""))
        return out.read_text(encoding="utf-8").split(f"## CHANGELOG {content} → {pins}\n\n", 1)[1]

    def test_a_sync_across_the_last_fold_lists_the_fragments_then_the_folded_notes(self) -> None:
        fleet = self.fleet_across_the_last_fold()
        first = [release.parse_fragment(Path(f"changelog.d/{name}.md"),
                                        (ROOT / release.FRAGMENTS / f"{name}.md").read_text(encoding="utf-8"))
                 for name, _ in FIRST_RELEASE]
        block = "\n".join(["## Releases after v5.0.0, up to v6.0.0", *release.grouped(first)]) + "\n"
        self.assertEqual(self.body_across(fleet, "v6.0.0", "v5.0.0"), block)
        self.assertIn("- **Breaking:** `agent-review.yml`'s second review no longer counts", block)
        from_4_1 = self.body_across(fleet, "v6.0.0", "v4.1.0")
        self.assertTrue(from_4_1.startswith(block + "\n## [5.0.0] - 2026-11-16\n"), from_4_1[:300])
        self.assertNotIn("## [4.1.0]", from_4_1)
        self.assertNotIn("Late, folded into 5.0.0", from_4_1)
        from_3_1 = self.body_across(fleet, "v6.0.0", "v3.1.0")
        headings = ["## Releases after v5.0.0, up to v6.0.0", "## [5.0.0] - 2026-11-16", "## [4.1.0] - 2026-11-16",
                    f"## [{release.FROZEN}] - 2026-11-14", "## [3.3.0] - 2026-11-13", "## [3.2.0] - 2026-11-09"]
        self.assertTrue(from_3_1.startswith(block))
        self.assertEqual([from_3_1.index(f"{heading}\n") for heading in headings],
                         sorted(from_3_1.index(f"{heading}\n") for heading in headings))
        self.assertNotIn("## [3.1.0]", from_3_1)
        self.assertEqual(self.body_across(fleet, "v6.0.1", "v6.0.0"),
                         "## Releases after v6.0.0, up to v6.0.1\n\n### Fixed\n\n- A later fix (#200).\n")

    def test_the_fragments_two_tags_differ_by_come_first_after_the_newest_notes(self) -> None:
        added = sync_workflow.Unfolded((release.Fragment(Path("changelog.d/b-input.md"), "added", "A new input (#2)."),
                                        release.Fragment(Path("changelog.d/a-gone.md"), "breaking", "An input is gone (#1).")))
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.1.0", "v2.1.0", self.LATER, added),
                         "## Releases after v1.4.0, up to v2.1.0\n\n### Added\n\n- A new input (#2).\n\n### Changed\n\n"
                         "- **Breaking:** An input is gone (#1).\n\n"
                         "## [1.4.0] - 2026-05-01\n\n### Changed\n\n- **Breaking:** A fifth thing.\n\n"
                         "## [1.3.0] - 2026-04-01\n\n### Added\n\n- A fourth thing.\n\n"
                         "## [1.2.0] - 2026-03-01\n\n### Added\n\n- A third thing.\n")
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v2.0.0", "v2.1.0", self.LATER, added).split("\n", 1)[0],
                         "## Releases after v2.0.0, up to v2.1.0")
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v1.3.0", "v1.4.0", self.LATER, added).split("\n", 1)[0],
                         "## v1.4.0, beyond its notes")

    def test_fragments_that_couldnt_be_read_are_said_so(self) -> None:
        missing = sync_workflow.Unfolded((), "`git diff` failed: bad revision")
        self.assertEqual(sync_workflow.changelog_between(CHANGELOG, "v2.0.0", "v2.1.0", self.LATER, missing),
                         "fleet's changelog fragments between v2.0.0 and v2.1.0 couldn't be read (`git diff` failed: bad "
                         f"revision); fleet's releases list them: {sync_workflow.RELEASES}\n")

    def tagged_pin(self) -> Path:
        fleet = temporary(self) / "fleet-pin"
        write(fleet, "CHANGELOG.md", CHANGELOG)
        git(fleet, "init", "-q", "-b", "main")
        for notes in self.LATER:
            write(fleet, f"changelog.d/released/{notes[4:9]}.md", notes)
            commit(fleet, f"chore: release v{notes[4:9]}")
            git(fleet, "tag", f"v{notes[4:9]}")
        write(fleet, "changelog.d/in-two.md", "---\nkind: added\n---\nIn 2.0.0 (#1).\n")
        commit(fleet, "feat!: two (#1)")
        git(fleet, "tag", "v2.0.0")
        write(fleet, "changelog.d/gone.md", "---\nkind: breaking\n---\nAn input is gone (#2).\n")
        commit(fleet, "feat!: three (#2)")
        git(fleet, "tag", "v3.0.0")
        write(fleet, "changelog.d/message.md", "---\nkind: fixed\n---\nA message (#3).\n")
        write(fleet, "changelog.d/released/1.4.0.md", self.LATER[1].replace("A fifth thing", "A fifth thing, reworded"))
        commit(fleet, "fix: a message (#3)")
        git(fleet, "tag", "v3.0.1")
        return fleet

    def test_the_command_lists_the_fragments_the_pins_tag_adds_to_the_contents(self) -> None:
        fleet = self.tagged_pin()
        out = temporary(self) / "body.md"
        code, _, err = plan_cli(consumer(self, "v3.0.1", "v2.0.0"), "--changelog", str(fleet / "CHANGELOG.md"), "--body", str(out))
        self.assertEqual((code, err), (0, ""))
        text = out.read_text(encoding="utf-8")
        between = text.split("## CHANGELOG v2.0.0 → v3.0.1\n\n", 1)[1]
        self.assertEqual(between, "## Releases after v2.0.0, up to v3.0.1\n\n### Changed\n\n- **Breaking:** An input is gone "
                                  "(#2).\n\n### Fixed\n\n- A message (#3).\n")
        code, _, err = plan_cli(consumer(self, "v3.0.1", "v1.3.0"), "--changelog", str(fleet / "CHANGELOG.md"), "--body", str(out))
        self.assertEqual((code, err), (0, ""))
        between = out.read_text(encoding="utf-8").split("## CHANGELOG v1.3.0 → v3.0.1\n\n", 1)[1]
        self.assertTrue(between.startswith("## Releases after v1.4.0, up to v3.0.1\n\n### Added\n\n- In 2.0.0 (#1).\n\n"
                                           "### Changed\n\n- **Breaking:** An input is gone (#2).\n"), between)
        self.assertIn("\n## [1.4.0] - 2026-05-01\n\n### Changed\n\n- **Breaking:** A fifth thing, reworded.\n", between)

    def test_without_the_contents_tag_the_body_says_the_fragments_couldnt_be_read(self) -> None:
        fleet = self.tagged_pin()
        git(fleet, "tag", "-d", "v2.0.0")
        out = temporary(self) / "body.md"
        code, _, err = plan_cli(consumer(self, "v3.0.1", "v2.0.0"), "--changelog", str(fleet / "CHANGELOG.md"), "--body", str(out))
        self.assertEqual((code, err), (0, ""))
        between = out.read_text(encoding="utf-8").split("## CHANGELOG v2.0.0 → v3.0.1\n\n", 1)[1]
        self.assertTrue(between.startswith("fleet's changelog fragments between v2.0.0 and v3.0.1 couldn't be read (`git diff "
                                           "--diff-filter=A"), between)
        self.assertIn(f"fleet's releases list them: {sync_workflow.RELEASES}\n", between)

    def test_the_command_reads_the_release_notes_beside_the_changelog(self) -> None:
        root = consumer(self, "v1.4.0", "v1.0.0")
        fleet = temporary(self) / "fleet-pin"
        changelog = write(fleet, "CHANGELOG.md", CHANGELOG)
        for notes in self.LATER:
            write(fleet, f"changelog.d/released/{notes[4:9]}.md", notes)
        write(fleet, "changelog.d/pending.md", "---\nkind: added\n---\nNot released yet.\n")
        out = root.parent / "body.md"
        code, _, err = plan_cli(root, "--changelog", str(changelog), "--body", str(out))
        self.assertEqual((code, err), (0, ""))
        text = out.read_text(encoding="utf-8")
        self.assertLess(text.index("- **Breaking:** A fifth thing."), text.index("- A fourth thing."))
        self.assertLess(text.index("- A fourth thing."), text.index("- A second thing."))
        self.assertNotIn("Not released yet.", text)


class Bodies(unittest.TestCase):
    def test_the_pull_request_body_names_the_versions_the_files_and_the_entries(self) -> None:
        found = sync_workflow.plan(consumer(self, "v1.2.0", "v1.0.0"))
        body = sync_workflow.body(found, CHANGELOG)
        for phrase in ("from v1.0.0 to v1.2.0", "`.github/workflows/merge-gate.yml`, `.github/workflows/sync.yml`",
                       "nothing under `.github/workflows/` changes", "fleet-bot", "`fleet/sync`",
                       "the `AGENTS.md` and `CLAUDE.md` blocks between the fleet markers",
                       "the pull request and issue templates (`.github/pull_request_template.md`, `.github/ISSUE_TEMPLATE/agent-task.md` "
                       "and `.github/ISSUE_TEMPLATE/config.yml`; the app's own are replaced)",
                       "## CHANGELOG v1.0.0 → v1.2.0", "- A third thing.", "- A second thing."):
            self.assertIn(phrase, body)
        self.assertNotIn("first release", body)

    def test_the_issue_body_says_why_and_how(self) -> None:
        found = sync_workflow.plan(consumer(self, "v2.0.0", "v1.0.0"))
        body = sync_workflow.body(found, "## [2.0.0] - 2026-06-01\n\n### Changed\n\n- Breaking.\n")
        for phrase in ("another major version", "doesn't cross a major",
                       "commit `AGENTS.md`, `CLAUDE.md`, `.fleet/version` and the vendored files together",
                       f'`uvx --from "git+https://github.com/AnthonyPluth/fleet@{BUILT}" fleet sync --to v2.0.0`',
                       "## CHANGELOG v1.0.0 → v2.0.0", "- Breaking."):
            self.assertIn(phrase, body)

    def test_the_pull_request_body_names_the_pins_commit(self) -> None:
        found = sync_workflow.plan(consumer(self, "v1.1.0", "v1.0.0"))
        self.assertIn(f"the pins' commit `{BUILT}`, which `tools/fleet` runs fleet at", sync_workflow.body(found, CHANGELOG))

    def test_nothing_to_do_has_no_body(self) -> None:
        self.assertEqual(sync_workflow.body(sync_workflow.plan(consumer(self, "v1.0.0", "v1.0.0")), CHANGELOG), "")

    def test_the_command_writes_the_body(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        changelog = write(root.parent, "CHANGELOG.md", CHANGELOG)
        out = root.parent / "body.md"
        code, _, err = plan_cli(root, "--changelog", str(changelog), "--body", str(out))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("- A second thing.", out.read_text(encoding="utf-8"))
        self.assertEqual(plan_cli(root, "--body", str(out))[0], 2)


class SyncWritesNoWorkflow(unittest.TestCase):
    def changed_by_a_sync(self, pins: str, content: str) -> tuple[Path, list[str]]:
        root = consumer(self, pins, content)
        before = {path.name: path.read_bytes() for path in (root / workflow_pins.WORKFLOWS).iterdir()}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["sync", "--to", pins, "--root", str(root)]), 0, out.getvalue() + err.getvalue())
        git(root, "add", "-A")
        changed = sorted(git(root, "diff", "--cached", "--name-only").split())
        after = {path.name: path.read_bytes() for path in (root / workflow_pins.WORKFLOWS).iterdir()}
        self.assertEqual(after, before)
        return root, changed

    def test_the_sync_commit_is_exactly_the_blocks_the_vendored_files_and_the_version(self) -> None:
        _, changed = self.changed_by_a_sync("v1.1.0", "v1.0.0")
        self.assertEqual(changed, sync_fixture.expected())
        self.assertFalse(any(path.startswith(".github/workflows/") for path in changed))
        self.assertIn(".github/pull_request_template.md", changed)
        self.assertIn("AGENTS.md", changed)
        self.assertIn("CLAUDE.md", changed)
        self.assertIn(".fleet/version", changed)

    def test_the_sync_never_writes_under_github_workflows(self) -> None:
        for pins, content in (("v1.1.0", "v1.0.0"), ("v1.0.1", "v1.0.0"), ("v2.3.0", "v2.0.0")):
            with self.subTest(pins=pins):
                root, changed = self.changed_by_a_sync(pins, content)
                self.assertEqual([path for path in changed if path.startswith(".github/workflows/")], [])
                self.assertEqual(git(root, "status", "--porcelain", "--", ".github/workflows"), "")

    def test_nothing_a_sync_writes_is_a_workflow(self) -> None:
        shipped = vendor.shipped_at(VERSION, own=True)
        assert shipped
        written = {target.as_posix() for target in [*shipped, *vendor.FILES.values(), *map(Path, agents_md.FILES), agents_md.VERSION_FILE]}
        self.assertEqual({target for target in written if target.startswith(".github/workflows/")}, set())
        self.assertEqual({target for target in written if target.startswith(".github/")},
                         {".github/pull_request_template.md", ".github/ISSUE_TEMPLATE/agent-task.md", ".github/ISSUE_TEMPLATE/config.yml"})
        self.assertIsNone(vendor.target_of(Path(".github/workflows/sync.yml")))
        for pattern in vendor.RESERVED:
            self.assertFalse(pattern.startswith(".github"), pattern)


class Fixture(unittest.TestCase):
    def test_the_built_consumer_has_the_pins_and_the_content_asked_for(self) -> None:
        root = consumer(self, "v1.1.0", "v1.0.0")
        workflows = sorted(path.name for path in (root / ".github/workflows").glob("*.yml"))
        self.assertEqual(workflows, ["ci.yml", "merge-gate.yml", "sync.yml"])
        pinned, problems = workflow_pins.pins(root)
        self.assertEqual((problems, pinned), ([], {"v1.1.0": [".github/workflows/merge-gate.yml", ".github/workflows/sync.yml"]}))
        self.assertEqual((root / ".fleet/version").read_text(encoding="utf-8"), f"v1.0.0\n{BUILT}\n")
        blocks = [block for file in agents_md.FILES for block in agents_md.blocks((root / file).read_text(encoding="utf-8"), file=file)]
        self.assertEqual({block.version for block in blocks}, {"v1.0.0"})
        self.assertEqual([block.name for block in blocks], list(agents_md.ORDER))
        for target, vendored in (vendor.shipped_at(VERSION, own=True) or {}).items():
            with self.subTest(target=target):
                self.assertIn("vendored from fleet v1.0.0 ", (root / target).read_text(encoding="utf-8"))
                self.assertEqual((root / target).stat().st_mode & 0o100 != 0, vendored.executable)
        self.assertEqual(git(root, "status", "--porcelain"), "")

    def test_the_spec_is_checked(self) -> None:
        self.assertEqual(sync_fixture.parse_spec("pins=v1.1.0 content=v1.0.0"), {"pins": "v1.1.0", "content": "v1.0.0"})
        for spec in ("pins=v1.1.0", "pins=1.1.0 content=v1.0.0", "pins=v1.1.0 content=v1.0.0 extra=x", "pins=$(x) content=v1.0.0"):
            with self.subTest(spec=spec), self.assertRaises(SystemExit):
                sync_fixture.parse_spec(spec)

    def test_expected_lists_what_a_sync_owns(self) -> None:
        expected = sync_fixture.expected()
        self.assertEqual(expected, sorted(expected))
        self.assertIn("AGENTS.md", expected)
        self.assertIn(".fleet/version", expected)
        self.assertIn("tools/fleet", expected)
        self.assertTrue(any(path.startswith(".claude/skills/fleet-") for path in expected))
        self.assertIn(".github/ISSUE_TEMPLATE/agent-task.md", expected)
        self.assertFalse(any(path.startswith(".github/workflows/") for path in expected))

    def test_the_drifted_fixture_drifts_and_passes_the_checks(self) -> None:
        problems, _ = drift.drift(DRIFTED, release.FIXTURE_COMMIT)
        self.assertEqual([problem for problem in problems if problem.startswith("AGENTS.md")],
                         [f"AGENTS.md: the mistakes block differs from fleet's at {VERSION}; edit it in fleet "
                          "(agents-md/sections/mistakes.md), not here, or run `fleet sync`"],
                         "regenerate tests/fixtures/drifted at the fixtures' version: fleet's blocks with one line added inside mistakes")
        self.assertEqual((DRIFTED / ".fleet/version").read_text(encoding="utf-8"), f"{VERSION}\n{release.FIXTURE_COMMIT}\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["checks", "--root", str(DRIFTED)]), 0)
        self.assertFalse((DRIFTED / ".github").exists())


class SyncWorkflow(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SYNC.read_text(encoding="utf-8")
        self.workflow = parsed(SYNC)
        self.steps = step_sources(self.text, "sync")

    def token_step(self) -> str:
        names = [name for name in self.steps if name.startswith(TOKEN_ACTION)]
        self.assertEqual(len(names), 1, names)
        self.assertRegex(names[0], rf"\A{re.escape(TOKEN_ACTION)}[0-9a-f]{{40}}   # v\d+\.\d+\.\d+\Z")
        return names[0]

    def test_the_inputs_the_secret_and_the_outputs(self) -> None:
        call = mapping(mapping(self.workflow["on"])["workflow_call"])
        inputs = mapping(call["inputs"])
        self.assertEqual(sorted(inputs), ["app-id", "dry-run", "fixture", "fleet-ref"])
        self.assertEqual(mapping(inputs["dry-run"])["default"], "false")
        self.assertEqual(mapping(inputs["app-id"])["default"], "")
        secrets = mapping(call["secrets"])
        self.assertEqual(list(secrets), ["FLEET_BOT_PRIVATE_KEY", "CODEX_TRIGGER_TOKEN"])
        for name in secrets:
            self.assertEqual(mapping(secrets[name])["required"], "false", name)
        self.assertEqual(sorted(call["outputs"]), ["action", "body", "changed", "title"])
        self.assertNotIn("env", self.workflow)
        self.assertEqual(self.workflow["permissions"], "{}")

    def test_the_job_holds_the_least_permissions_and_runs_hosted(self) -> None:
        job = mapping(mapping(self.workflow["jobs"])["sync"])
        self.assertEqual(job["permissions"], {"contents": "read", "issues": "write"})
        self.assertEqual(job["runs-on"], "ubuntu-latest")
        self.assertIn("# hosted:", self.text.split("runs-on: ubuntu-latest", 1)[1].split("\n", 1)[0])
        self.assertEqual(mapping(job["concurrency"])["group"], "fleet-sync-${{ github.repository }}-${{ inputs.fixture }}")
        self.assertEqual(mapping(job["concurrency"])["cancel-in-progress"], "false")

    def test_the_concurrency_group_is_per_repository_not_per_ref(self) -> None:
        group = str(mapping(mapping(mapping(self.workflow["jobs"])["sync"])["concurrency"])["group"])
        self.assertNotIn("github.ref", group)
        self.assertIn("github.repository", group)
        self.assertIn("inputs.fixture", group)

    def test_every_checkout_keeps_no_credentials_and_is_pinned(self) -> None:
        for step in steps_of(self.workflow, "sync"):
            uses = step.get("uses")
            if isinstance(uses, str):
                self.assertRegex(uses, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$", uses)
            if isinstance(uses, str) and uses.startswith("actions/checkout@"):
                self.assertEqual(mapping(step["with"])["persist-credentials"], "false")

    def test_every_action_pin_carries_its_version(self) -> None:
        for line in self.text.splitlines():
            if line.strip().startswith(("uses: ", "- uses: ")):
                self.assertRegex(line, SHA_PIN, line)

    def test_the_private_key_is_read_by_the_token_step_alone(self) -> None:
        holders = [name for name, source in self.steps.items() if "secrets.FLEET_BOT_PRIVATE_KEY" in source]
        self.assertEqual(sorted(holders), ["The App is configured", self.token_step()])
        guard = self.steps["The App is configured"]
        self.assertIn("HAS_KEY: ${{ secrets.FLEET_BOT_PRIVATE_KEY != '' }}", guard)
        self.assertNotIn("${{ secrets.FLEET_BOT_PRIVATE_KEY }}", guard)

    def test_the_token_is_narrowed_and_used_by_the_push_step_alone(self) -> None:
        token = self.steps[self.token_step()]
        self.assertIn("permission-contents: write", token)
        self.assertIn("permission-pull-requests: write", token)
        self.assertEqual(sorted(re.findall(r"permission-[\w-]+", token)), ["permission-contents", "permission-pull-requests"])
        self.assertNotIn("skip-token-revoke", token)
        self.assertNotIn("owner:", token)
        users = [name for name, source in self.steps.items() if "steps.token.outputs" in source]
        self.assertEqual(users, ["Push the branch and open or update the pull request"])
        push = self.steps["Push the branch and open or update the pull request"]
        self.assertIn("GH_TOKEN: ${{ steps.token.outputs.token }}", push)

    def test_only_the_codex_token_reaches_the_codex_step(self) -> None:
        steps = {str(step.get("name") or step.get("uses")): step for step in steps_of(self.workflow, "sync")}
        codex = steps.pop(CODEX_STEP)
        self.assertEqual(codex["env"], {"CODEX_TRIGGER_TOKEN": "${{ secrets.CODEX_TRIGGER_TOKEN }}", "REPO": "${{ github.repository }}",
                                        "NUMBER": "${{ steps.push.outputs.number }}"})
        self.assertEqual(codex["if"], "steps.push.outputs.moved == 'true'")
        self.assertEqual(steps[PUSH_STEP]["id"], "push")
        for foreign in ("steps.token", "github.token", "secrets.GITHUB_TOKEN", "FLEET_BOT"):
            self.assertNotIn(foreign, json.dumps(codex))
        for name, step in steps.items():
            self.assertNotIn("CODEX_TRIGGER_TOKEN", json.dumps(step), name)

    def test_the_push_step_runs_only_for_a_real_sync_and_nothing_of_the_consumers(self) -> None:
        push = self.steps["Push the branch and open or update the pull request"]
        self.assertIn("if: steps.plan.outputs.action == 'sync' && !inputs.dry-run && inputs.fixture == ''", push)
        script = push.split("run: |\n", 1)[1]
        self.assertNotIn("${{", script)
        self.assertNotIn("merge", script)
        self.assertNotIn("python3 -E -s -m fleet_tools", script)
        self.assertNotIn("make ", script)
        self.assertIn('git push --force --quiet "https://github.com/$REPO" "HEAD:refs/heads/$BRANCH"', script)
        self.assertIn("GIT_CONFIG_KEY_0=http.https://github.com/.extraheader", script)
        self.assertNotIn("x-access-token:$GH_TOKEN@", script)
        self.assertIn('[[ "$existing" =~ ^[0-9]+$ ]]', script)
        self.assertIn('[[ "$bot_id" =~ ^[0-9]+$ ]]', script)
        self.assertIn("--input", script)
        for step in ("Open the migration issue unless one is open", "Push the branch and open or update the pull request", self.token_step(), "The App is configured"):
            self.assertIn("inputs.fixture == ''", self.steps[step], step)
            self.assertIn("!inputs.dry-run", self.steps[step], step)

    def test_the_sync_step_refuses_a_change_under_github_workflows(self) -> None:
        script = self.steps["Sync the content"].split("run: |\n", 1)[1]
        self.assertIn('git diff --cached --name-only -- .github/workflows', script)
        self.assertIn("The sync changed files under .github/workflows/", script)
        self.assertIn(f'(cd .fleet-pin && python3 {STANDARD_LIBRARY_FIRST} sync --to "$PIN" --root "$GITHUB_WORKSPACE/app")', script)
        self.assertNotIn("-m fleet_tools.cli sync ", script)

    def test_no_expression_reaches_a_shell(self) -> None:
        for body in run_bodies(self.text):
            self.assertNotIn("${{", body)
        self.assertNotIn("secrets.", "\n".join(run_bodies(self.text)))

    def test_the_planner_runs_from_fleets_checkout_and_the_sync_from_a_clone_at_the_pin(self) -> None:
        plan = self.steps["Plan"].split("run: |\n", 1)[1]
        self.assertIn("cd .fleet || exit 1", plan)
        self.assertIn('fleet_tools.cli sync-plan --root "$GITHUB_WORKSPACE/app" | tee -a "$GITHUB_OUTPUT"', plan)
        fleet_checkouts = [source for source in self.steps.values() if "repository: AnthonyPluth/fleet" in source]
        self.assertEqual(len(fleet_checkouts), 1)
        self.assertIn("ref: ${{ inputs.fleet-ref || job.workflow_sha }}", fleet_checkouts[0])
        pin = self.steps["fleet at the pins' version"]
        self.assertIn("if: steps.plan.outputs.action != 'none'", pin)
        self.assertIn("COMMIT: ${{ steps.plan.outputs.commit }}", pin)
        script = pin.split("run: |\n", 1)[1]
        self.assertIn('[[ "$PIN" =~ ^v[0-9]+\\.[0-9]+\\.[0-9]+$ ]]', script)
        self.assertIn('[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]]', script)
        self.assertIn('git clone --quiet --depth 1 --branch "$PIN" -- https://github.com/AnthonyPluth/fleet .fleet-pin', script)
        self.assertIn('head=$(git -C .fleet-pin rev-parse HEAD)', script)
        self.assertIn('if [ "$head" != "$COMMIT" ]; then', script)
        self.assertIn("cp -a .fleet .fleet-pin", script)
        self.assertIn("CONTENT: ${{ steps.plan.outputs.content }}", pin)
        self.assertIn('[[ "$CONTENT" =~ ^v[0-9]+\\.[0-9]+\\.[0-9]+$ ]]', script)
        self.assertIn('git -C .fleet-pin fetch --quiet --depth 1 origin "refs/tags/$CONTENT:refs/tags/$CONTENT"', script)
        self.assertNotIn("GH_TOKEN", pin)
        self.assertNotIn("secrets.", pin)

    def test_the_callers_default_branch_is_checked_out_before_fleet_and_the_fixture_replaces_it(self) -> None:
        names = list(self.steps)
        self.assertTrue(names[0].startswith("actions/checkout@") and names[0].endswith(" path: app"), names[0])
        self.assertEqual(names[1], "Check fleet's commit")
        self.assertTrue(names[2].startswith("actions/checkout@") and names[2].endswith(" path: .fleet"), names[2])
        app = self.steps[names[0]]
        self.assertIn("if: inputs.fixture == ''", app)
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", app)
        self.assertNotIn("repository:", app)
        self.assertIn("if: inputs.fixture != ''", self.steps["Build the fixture consumer (self-test)"])
        self.assertLess(names.index(names[2]), names.index("Build the fixture consumer (self-test)"))
        self.assertLess(names.index("Build the fixture consumer (self-test)"), names.index("Plan"))


def script_of(chunk: str) -> str:
    if "run: |\n" in chunk:
        lines = []
        for line in chunk.split("run: |\n", 1)[1].splitlines():
            if line.strip() and not line.startswith("          "):
                break
            lines.append(line[10:])
        return "\n".join(lines)
    found = re.search(r"^ *run: (.+)$", chunk, re.MULTILINE)
    assert found, chunk
    return found.group(1)


def sparse_paths(chunk: str) -> list[str]:
    block = chunk.split("sparse-checkout: |\n", 1)[1]
    paths = []
    for line in block.splitlines():
        if not line.startswith("            "):
            break
        paths.append(line.strip())
    return paths


class VendoredSources(unittest.TestCase):
    def test_each_checkout_that_reads_the_plugin_reads_every_vendored_source(self) -> None:
        found = set()
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for chunk in re.split(r"^      - ", path.read_text(encoding="utf-8"), flags=re.MULTILINE):
                if "repository: AnthonyPluth/fleet\n" not in chunk or "sparse-checkout: |\n" not in chunk:
                    continue
                paths = {Path(each) for each in sparse_paths(chunk)}
                if Path("plugins") not in paths:
                    continue
                found.add(path.name)
                for source in vendor.working_tree(ROOT):
                    with self.subTest(workflow=path.name, source=source):
                        self.assertTrue(paths & {source, *source.parents}, "fleet drift and fleet sync skip a source that isn't there")
        self.assertEqual(found, {"checks.yml", "sync.yml"})


class FixtureMode(unittest.TestCase):
    NEEDED = ("fleet_tools", "agents-md", "plugins", "shim", "templates", "CHANGELOG.md", "changelog.d", "tests/consumers.py",
              "tests/sync_fixture.py", "tests/fixtures/consumer-waypoint")

    def setUp(self) -> None:
        self.steps = step_sources(SYNC.read_text(encoding="utf-8"), "sync")
        self.fleet_checkout = next(source for source in self.steps.values() if "repository: AnthonyPluth/fleet" in source)

    def test_the_sparse_checkout_holds_what_the_planner_the_fixture_copy_and_the_body_need(self) -> None:
        paths = sparse_paths(self.fleet_checkout)
        self.assertLessEqual(set(self.NEEDED), set(paths))
        for path in paths:
            self.assertTrue((ROOT / path).exists(), path)
        body = script_of(self.steps["Write the pull request's or the issue's body"])
        self.assertIn('--changelog "$GITHUB_WORKSPACE/.fleet-pin/CHANGELOG.md"', body)

    def sparse_fleet(self, workspace: Path) -> str:
        fleet = workspace / ".fleet"
        for path in sparse_paths(self.fleet_checkout):
            source, target = ROOT / path, fleet / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(source, target)
        git(fleet, "init", "-q", "-b", "main")
        return commit(fleet, "chore: fleet at the workflow's own commit")

    def test_the_sparse_checkout_holds_nothing_that_stamps_a_version(self) -> None:
        self.assertNotIn("VERSION", sparse_paths(self.fleet_checkout))
        self.assertNotIn("VERSION", self.steps["fleet at the pins' version"])

    def run_step(self, name: str, workspace: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", script_of(self.steps[name])], cwd=workspace, env=env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, f"{name}\n{done.stdout}{done.stderr}")
        return done

    def outputs(self, env: dict[str, str]) -> dict[str, str]:
        return dict(line.split("=", 1) for line in Path(env["GITHUB_OUTPUT"]).read_text(encoding="utf-8").splitlines() if "=" in line)

    def test_the_fixture_mode_steps_run_from_the_sparse_checkout_alone(self) -> None:
        for spec, action in (("pins=v1.1.0 content=v1.0.0", "sync"), ("pins=v2.0.0 content=v1.0.0", "migration"),
                             ("pins=v1.0.0 content=v1.0.0", "none")):
            with self.subTest(spec=spec):
                workspace = temporary(self)
                own = self.sparse_fleet(workspace)
                (workspace / "temp").mkdir()
                env = {"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "HOME": str(workspace), "GITHUB_WORKSPACE": str(workspace),
                       "RUNNER_TEMP": str(workspace / "temp"), "GITHUB_OUTPUT": str(workspace / "temp" / "output"), "SPEC": spec, "FIXTURE": spec}
                Path(env["GITHUB_OUTPUT"]).touch()
                self.run_step("Build the fixture consumer (self-test)", workspace, env)
                self.run_step("Plan", workspace, env)
                found = self.outputs(env)
                self.assertEqual(found["action"], action)
                if action == "none":
                    continue
                env["PIN"] = found["pin"]
                env["COMMIT"] = found["commit"]
                self.assertEqual(found["commit"], own)
                done = self.run_step("fleet at the pins' version", workspace, env)
                self.assertIn(f"fleet {found['pin']} at {own} in .fleet-pin", done.stdout)
                self.assertFalse((workspace / ".fleet-pin/VERSION").exists())
                self.run_step("Write the pull request's or the issue's body", workspace, env)
                body = (workspace / "temp/body.md").read_text(encoding="utf-8")
                self.assertIn(f"## CHANGELOG v1.0.0 → {found['pin']}", body)
                self.assertEqual(found["title"], sync_workflow.plan(workspace / "app").title)
                if action == "sync":
                    shadow_the_standard_library(workspace / ".fleet-pin", workspace / "shadowed")
                    self.run_step("Sync the content", workspace, env)
                    self.assertFalse((workspace / "shadowed").exists())
                    changed = base64.b64decode(self.outputs(env)["changed"]).decode().split()
                    self.assertEqual(sorted(changed), sync_fixture.expected())
                    self.assertEqual((workspace / "app/.fleet/version").read_text(encoding="utf-8"), f"v1.1.0\n{own}\n")

    def test_a_real_sync_refuses_a_tag_off_the_pins_commit(self) -> None:
        workspace = temporary(self)
        fleet = workspace / "upstream"
        write(fleet, "README.md", "fleet at v1.0.0\n")
        git(fleet, "init", "-q", "-b", "main")
        commit(fleet, "chore: fleet at the content's tag")
        git(fleet, "tag", "v1.0.0")
        write(fleet, "README.md", "fleet at v1.1.0\n")
        commit(fleet, "chore: fleet at the tag")
        git(fleet, "tag", "v1.1.0")
        script = script_of(self.steps["fleet at the pins' version"]).replace("https://github.com/AnthonyPluth/fleet", str(fleet))
        env = {"PATH": "/usr/bin:/bin", "HOME": str(workspace), "PIN": "v1.1.0", "FIXTURE": "", "COMMIT": release.FIXTURE_COMMIT,
               "CONTENT": "v1.0.0"}
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=workspace, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"The tag v1.1.0 is at {git(fleet, 'rev-parse', 'HEAD').strip()}, but the workflow pins name {release.FIXTURE_COMMIT}",
                      done.stdout)
        shutil.rmtree(workspace / ".fleet-pin")
        env["COMMIT"] = git(fleet, "rev-parse", "HEAD").strip()
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=workspace, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"fleet v1.1.0 at {env['COMMIT']} in .fleet-pin", done.stdout)
        self.assertEqual(git(workspace / ".fleet-pin", "rev-parse", "refs/tags/v1.0.0^{commit}"), git(fleet, "rev-parse", "v1.0.0"))
        for content, code, needle in (("v0.9.0", 0, "::warning::Couldn't fetch fleet's tag v0.9.0, so the body can't list the "
                                                    "changelog fragments since it"),
                                      ("main", 1, "::error::The planned content version 'main' isn't a version")):
            with self.subTest(content=content):
                shutil.rmtree(workspace / ".fleet-pin", ignore_errors=True)
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=workspace, env={**env, "CONTENT": content},
                                      capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                self.assertIn(needle, done.stdout)


class CodexRequest(unittest.TestCase):
    BRANCH = "refs/heads/fleet/sync"

    def setUp(self) -> None:
        self.steps = step_sources(SYNC.read_text(encoding="utf-8"), "sync")
        self.root = temporary(self)
        self.remote = self.root / "remotes/o/r"
        seed = self.root / "seed"
        write(seed, "AGENTS.md", "content at v1.0.0\n")
        git(seed, "init", "-q", "-b", "main")
        commit(seed, "chore: the app")
        git(self.root, "clone", "-q", "--bare", str(seed), str(self.remote))
        write(self.root, "bin/gh", f"#!{sys.executable}{STUB_GH}").chmod(0o755)
        write(self.root, "gitconfig", f'[url "file://{self.root}/remotes/"]\n\tinsteadOf = https://github.com/\n')
        write(self.root, "temp/body.md", "The body.\n")

    def run_step(self, name: str, env: dict[str, str], answers: Node) -> subprocess.CompletedProcess[str]:
        write(self.root, "answers.json", json.dumps(answers))
        for path in ("gh.log", "output"):
            write(self.root, path, "")
        return subprocess.run(["bash", "-eo", "pipefail", "-c", script_of(self.steps[name])], cwd=self.root, capture_output=True, text=True, check=False,
                              env={"PATH": f"{self.root / 'bin'}:/usr/bin:/bin", "HOME": str(self.root), "GH_LOG": str(self.root / "gh.log"),
                                   "GH_ANSWERS": str(self.root / "answers.json"), "GITHUB_OUTPUT": str(self.root / "output"),
                                   "RUNNER_TEMP": str(self.root / "temp"), "GIT_CONFIG_GLOBAL": str(self.root / "gitconfig"), "REPO": "o/r", **env})

    def calls(self) -> list[Node]:
        return [json.loads(line) for line in (self.root / "gh.log").read_text(encoding="utf-8").splitlines()]

    def written(self) -> list[str]:
        return [f"{call['args'][2]} {call['args'][3]}" for call in self.calls() if call["args"][1] == "-X"]

    def ask(self, answers: Node, **env: str) -> subprocess.CompletedProcess[str]:
        return self.run_step(CODEX_STEP, {"NUMBER": "7", "GITHUB_TOKEN": "workflow-token", **env}, answers)

    def head(self) -> str:
        return git(self.remote, "rev-parse", self.BRANCH).strip()

    def answers(self, pull: bool = True) -> Node:
        opened = {"number": 7, "html_url": "https://github.com/o/r/pull/7"}
        found: Node = {"GET users/bot%5Bbot%5D": {"id": 1}, "GET repos/o/r/pulls": [opened] if pull else [], "POST repos/o/r/pulls": opened,
                       "PATCH repos/o/r/pulls/7": opened}
        if git(self.remote, "for-each-ref", self.BRANCH):
            tree, *parents = git(self.remote, "show", "-s", "--format=%T %P", self.BRANCH).split()
            found["GET repos/o/r/git/ref/heads/fleet/sync"] = {"object": {"sha": self.head()}}
            found[f"GET repos/o/r/git/commits/{self.head()}"] = {"tree": {"sha": tree}, "parents": [{"sha": parent} for parent in parents]}
        return found

    def push(self, answers: Node, content: str = "content at v1.1.0\n", run: str = "1") -> subprocess.CompletedProcess[str]:
        shutil.rmtree(self.root / "app", ignore_errors=True)
        git(self.root, "clone", "-q", "--depth", "1", f"file://{self.remote}", "app")
        write(self.root / "app", "AGENTS.md", content)
        git(self.root / "app", "add", "-A")
        return self.run_step(PUSH_STEP, {"GH_TOKEN": "app-token", "APP_SLUG": "bot", "OWNER": "o", "BASE": "main", "BRANCH": "fleet/sync",
                                         "TITLE": "chore: fleet content v1.1.0", "PIN": "v1.1.0", "RUN_URL": f"https://github.com/o/r/actions/runs/{run}"},
                             answers)

    def pushed(self, answers: Node, moved: bool, **inputs: str) -> subprocess.CompletedProcess[str]:
        before = self.head() if git(self.remote, "for-each-ref", self.BRANCH) else ""
        done = self.push(answers, **inputs)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((self.root / "output").read_text(encoding="utf-8").splitlines(), ["number=7", f"moved={str(moved).lower()}"])
        self.assertEqual(self.head() != before, moved)
        return done

    def test_a_moved_head_is_asked_for_once(self) -> None:
        for env in ({}, {"GH_TOKEN": "app-token"}):
            with self.subTest(env=env):
                done = self.ask({"POST repos/o/r/issues/7/comments": {}}, CODEX_TRIGGER_TOKEN="codex-token", **env)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(self.calls(), [{"args": ["api", "-X", "POST", "repos/o/r/issues/7/comments", "-f", "body=@codex review"],
                                                 "token": "codex-token"}])
                self.assertNotIn("::", done.stdout)
                self.assertNotIn("codex-token", done.stdout + done.stderr)

    def test_without_the_secret_it_says_so_and_posts_nothing(self) -> None:
        done = self.ask({}, CODEX_TRIGGER_TOKEN="", GH_TOKEN="app-token")
        self.assertEqual((done.returncode, self.calls()), (0, []), done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("::notice::"), done.stdout)
        self.assertIn("CODEX_TRIGGER_TOKEN", done.stdout)
        self.assertIn("#7", done.stdout)

    def test_a_refused_comment_is_a_warning(self) -> None:
        done = self.ask({}, CODEX_TRIGGER_TOKEN="codex-token")
        self.assertEqual((done.returncode, len(self.calls())), (0, 1), done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("::warning::"), done.stdout)
        self.assertIn("CODEX_TRIGGER_TOKEN", done.stdout)
        self.assertIn("HTTP 404", done.stderr)

    def test_the_first_push_opens_the_pull_request(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        self.assertEqual(self.written(), ["POST repos/o/r/pulls"])
        self.assertEqual({call["token"] for call in self.calls()}, {"app-token"})

    def test_the_same_content_is_not_pushed_again(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        done = self.pushed(self.answers(), moved=False, run="2")
        self.assertEqual(self.written(), ["PATCH repos/o/r/pulls/7"])
        self.assertIn("not pushed again", done.stdout)
        self.assertNotIn("::warning::", done.stdout)
        self.pushed(self.answers(pull=False), moved=True, run="3")

    def test_a_new_base_or_a_new_tree_is_pushed(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        self.pushed(self.answers(), moved=True, content="content at v1.2.0\n")
        self.assertEqual(self.written(), ["PATCH repos/o/r/pulls/7"])
        self.pushed(self.answers(), moved=False, content="content at v1.2.0\n")
        seed = self.root / "seed"
        commit(seed, "feat: an empty commit, so the base moves and the tree doesn't")
        git(seed, "push", "-q", str(self.remote), "main")
        self.pushed(self.answers(), moved=True, content="content at v1.2.0\n")
        self.assertEqual(git(self.remote, "rev-parse", f"{self.BRANCH}^"), git(self.remote, "rev-parse", "main"))

    def test_a_branch_someone_else_moved_is_rebuilt(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        ours, base = self.head(), git(self.remote, "rev-parse", "main").strip()
        for parents in ((ours,), (base, ours), (ours, base)):
            with self.subTest(parents=parents):
                flags = [flag for parent in parents for flag in ("-p", parent)]
                theirs = git(self.remote, "commit-tree", f"{ours}^{{tree}}", *flags, "-m", "chore: theirs").strip()
                git(self.remote, "update-ref", self.BRANCH, theirs)
                self.pushed(self.answers(), moved=True)

    def test_a_head_that_cannot_be_read_is_pushed_with_a_warning(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        for unread in ("GET repos/o/r/git/ref/heads/fleet/sync", "GET repos/o/r/git/commits/"):
            with self.subTest(unread=unread):
                done = self.pushed({path: answer for path, answer in self.answers().items() if not path.startswith(unread)}, moved=True, run=unread)
                self.assertIn("::warning::Couldn't read fleet/sync's head commit", done.stdout)

    def test_a_refused_update_leaves_the_branch_for_the_next_run_to_move_and_ask(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        before = self.head()
        done = self.push({path: answer for path, answer in self.answers().items() if not path.startswith("PATCH ")}, content="content at v1.2.0\n")
        self.assertEqual((done.returncode, self.head(), (self.root / "output").read_text(encoding="utf-8")), (1, before, ""))
        self.pushed(self.answers(), moved=True, content="content at v1.2.0\n")

    def test_a_refused_push_leaves_the_new_title_and_the_next_run_pushes_and_asks(self) -> None:
        self.pushed(self.answers(pull=False), moved=True)
        before = self.head()
        hook = write(self.remote, "hooks/pre-receive", "#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        done = self.push(self.answers(), content="content at v1.2.0\n")
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("pre-receive hook declined", done.stderr)
        self.assertEqual(self.written(), ["PATCH repos/o/r/pulls/7"])
        self.assertEqual((self.head(), (self.root / "output").read_text(encoding="utf-8")), (before, ""))
        hook.unlink()
        self.pushed(self.answers(), moved=True, content="content at v1.2.0\n")
        self.ask({"POST repos/o/r/issues/7/comments": {}}, CODEX_TRIGGER_TOKEN="codex-token")
        self.assertEqual(self.written(), ["POST repos/o/r/issues/7/comments"])

    def test_the_dry_run_prints_the_comment_and_reads_no_token(self) -> None:
        for action, asks in (("sync", True), ("migration", False)):
            with self.subTest(action=action):
                done = self.run_step("Dry run", {"ACTION": action, "TITLE": "a title"}, {})
                self.assertEqual((done.returncode, self.calls()), (0, []), done.stdout + done.stderr)
                self.assertEqual("(dry run) would comment on the pull request: @codex review\n" in done.stdout, asks, done.stdout)
        self.assertNotIn("TOKEN", self.steps["Dry run"])


class ChecksWorkflow(unittest.TestCase):
    def setUp(self) -> None:
        self.text = CHECKS.read_text(encoding="utf-8")
        self.workflow = parsed(CHECKS)
        self.steps = step_sources(self.text, "checks")

    def test_the_inputs_and_the_permissions(self) -> None:
        call = mapping(mapping(self.workflow["on"])["workflow_call"])
        inputs = mapping(call["inputs"])
        self.assertEqual(sorted(inputs), ["expect-drift", "fixture-commit", "fleet-ref", "runs-on", "working-directory"])
        self.assertEqual(mapping(inputs["runs-on"])["default"], '"ubuntu-latest"')
        self.assertEqual(mapping(inputs["working-directory"])["default"], ".")
        self.assertEqual(mapping(inputs["expect-drift"])["default"], "false")
        self.assertEqual(mapping(inputs["fixture-commit"])["default"], "")
        self.assertNotIn("secrets", call)
        job = mapping(mapping(self.workflow["jobs"])["checks"])
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertEqual(job["runs-on"], "${{ fromJSON(inputs.runs-on) }}")
        self.assertNotIn("env", self.workflow)
        self.assertEqual(self.workflow["permissions"], "{}")

    def test_the_consumer_is_checked_out_into_app_with_history_before_fleet_at_the_pinned_ref(self) -> None:
        steps = steps_of(self.workflow, "checks")
        first = mapping(steps[0]["with"])
        self.assertEqual((first["path"], first["fetch-depth"], first["persist-credentials"]), ("app", "0", "false"))
        self.assertNotIn("repository", first)
        self.assertNotIn("ref", first)
        fleet = next(step for step in steps if "repository" in mapping(step.get("with", {})))
        inputs = mapping(fleet["with"])
        self.assertEqual(inputs["ref"], "${{ inputs.fleet-ref || job.workflow_sha }}")
        self.assertEqual((inputs["path"], inputs["fetch-depth"], inputs["fetch-tags"], inputs["persist-credentials"]), (".fleet", "0", "true", "false"))
        self.assertLess(steps.index(fleet), [step_name(step) for step in steps].index("fleet checks"))
        self.assertEqual([step_name(step) for step in steps if not str(step.get("uses", "")).startswith("actions/checkout@")],
                         ["Check fleet's commit", "fleet checks", "fleet drift"])
        for step in steps:
            if isinstance(step.get("uses"), str):
                self.assertRegex(str(step["uses"]), r"@[0-9a-f]{40}$")
        self.assertNotIn(".fleet/version", self.text.split("    steps:\n", 1)[1])

    def test_the_tools_run_against_the_consumer_in_app(self) -> None:
        for name in ("fleet checks", "fleet drift"):
            script = self.steps[name].split("run: |\n", 1)[1]
            self.assertIn('root=$(cd "app/$DIR" && pwd)', script)
            self.assertIn("cd .fleet || exit 1", script)

    def workspace(self, working_directory: str) -> tuple[Path, dict[str, str]]:
        root = temporary(self)
        app = root / "app"
        if working_directory == ".":
            copy_to = app
        else:
            copy_to = app / working_directory
            copy_to.parent.mkdir(parents=True)
        shutil.copytree(WAYPOINT, copy_to)
        git(app, "init", "-q", "-b", "main")
        commit(app, "chore: the consumer")
        (root / ".fleet").symlink_to(ROOT, target_is_directory=True)
        env = {"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "GITHUB_WORKSPACE": str(root), "DIR": working_directory,
               "EVENT": "push", "BASE": "", "HEAD": "", "EXPECT_DRIFT": "false", "HOME": str(root),
               "FIXTURE_COMMIT": release.FIXTURE_COMMIT}
        return root, env

    def run_step(self, name: str, root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", "-eo", "pipefail", "-c", script_of(self.steps[name])], cwd=root, env=env, capture_output=True,
                              text=True, check=False)

    def test_the_steps_pass_on_a_consumer_whose_fleet_version_is_at_its_root(self) -> None:
        for working_directory in (".", "apps/one"):
            with self.subTest(working_directory=working_directory):
                root, env = self.workspace(working_directory)
                version = root / "app" / working_directory / ".fleet/version"
                self.assertTrue(version.is_file())
                for name in ("fleet checks", "fleet drift"):
                    done = self.run_step(name, root, env)
                    self.assertEqual(done.returncode, 0, name + "\n" + done.stdout + done.stderr)
                self.assertIn("Fleet checks passed", self.run_step("fleet checks", root, env).stdout)
                self.assertIn("fleet drift: no drift", self.run_step("fleet drift", root, env).stdout)
                self.assertTrue(version.is_file())

    def test_expect_drift_passes_only_when_drift_fails(self) -> None:
        root, env = self.workspace(".")
        env["EXPECT_DRIFT"] = "true"
        self.assertEqual(self.run_step("fleet drift", root, env).returncode, 1)
        (root / "app/.fleet/version").unlink()
        done = self.run_step("fleet drift", root, env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("as it should", done.stdout)
        env["EXPECT_DRIFT"] = "false"
        self.assertEqual(self.run_step("fleet drift", root, env).returncode, 1)

    def test_the_commit_range_comes_from_the_event_and_is_checked(self) -> None:
        checks = self.steps["fleet checks"]
        self.assertIn("BASE: ${{ github.event.pull_request.base.sha }}", checks)
        self.assertIn("HEAD: ${{ github.event.pull_request.head.sha }}", checks)
        script = checks.split("run: |\n", 1)[1]
        self.assertIn('[[ "$BASE" =~ ^[0-9a-f]{40}$ && "$HEAD" =~ ^[0-9a-f]{40}$ ]]', script)
        self.assertIn('args=(--commits "$BASE..$HEAD" --pr-event "$GITHUB_EVENT_PATH")', script)
        self.assertIn('fleet_tools.cli checks --root "$root" "${args[@]}"', script)
        self.assertNotIn("github.event.pull_request.body", checks)

    def test_the_fixture_commit_reaches_drift_only_when_given(self) -> None:
        drift_step = self.steps["fleet drift"]
        self.assertIn("FIXTURE_COMMIT: ${{ inputs.fixture-commit }}", drift_step)
        self.assertIn('args=(--own-commit "$FIXTURE_COMMIT")', drift_step)
        self.assertNotIn("FIXTURE_COMMIT", self.steps["fleet checks"])
        root, env = self.workspace(".")
        env["FIXTURE_COMMIT"] = "not-a-commit"
        done = self.run_step("fleet drift", root, env)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("--own-commit 'not-a-commit' isn't a commit", done.stderr)

    def test_without_a_fixture_commit_drift_takes_the_fleet_checkouts_commit_as_an_app_does(self) -> None:
        self.assertIn('if [ -n "$FIXTURE_COMMIT" ]; then', self.steps["fleet drift"])
        root, env = self.workspace(".")
        shutil.rmtree(root / "app")
        sync_fixture.build(root / "app", VERSION, VERSION)
        self.assertEqual(drift.read_version_file(root / "app")[0], agents_md.Content(VERSION, BUILT))
        for unset in (True, False):
            with self.subTest(unset=unset):
                if unset:
                    env.pop("FIXTURE_COMMIT", None)
                else:
                    env["FIXTURE_COMMIT"] = ""
                done = self.run_step("fleet drift", root, env)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("fleet drift: no drift: 4 AGENTS.md blocks, 1 CLAUDE.md block, ", done.stdout)
                self.assertIn(f".fleet/version at {VERSION} (commit {BUILT})", done.stdout)

    def test_expect_drift_inverts_the_drift_step_only(self) -> None:
        script = self.steps["fleet drift"].split("run: |\n", 1)[1]
        self.assertIn('if [ "$EXPECT_DRIFT" = true ]; then', script)
        self.assertIn("fleet drift passed on the drifted fixture", script)
        self.assertNotIn("EXPECT_DRIFT", self.steps["fleet checks"])

    def test_no_expression_reaches_a_shell(self) -> None:
        for body in run_bodies(self.text):
            self.assertNotIn("${{", body)


def step_name(step: Node) -> str:
    return str(step.get("name") or step.get("uses") or "")


class SelfTest(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = mapping(parsed(SELF_TEST)["jobs"])

    def test_the_checks_run_on_a_clean_and_a_drifted_fixture(self) -> None:
        clean, drifted = mapping(self.jobs["checks-clean"]), mapping(self.jobs["checks-drifted"])
        self.assertEqual(clean["uses"], "./.github/workflows/checks.yml")
        self.assertEqual(mapping(clean["with"])["working-directory"], "tests/fixtures/consumer-waypoint")
        self.assertNotIn("expect-drift", mapping(clean["with"]))
        self.assertEqual(mapping(drifted["with"])["working-directory"], "tests/fixtures/drifted")
        self.assertEqual(mapping(drifted["with"])["expect-drift"], "true")
        for job in (clean, drifted):
            self.assertEqual(job["permissions"], {"contents": "read"})
        for name in ("checks-clean", "checks-own-commit", "checks-drifted"):
            self.assertEqual(mapping(mapping(self.jobs[name])["with"])["fixture-commit"], release.FIXTURE_COMMIT, name)

    def test_the_sync_cases_differ_by_fixture_and_a_verdict_job_checks_them(self) -> None:
        cases = {name: mapping(job) for name, job in self.jobs.items() if name.startswith("sync-") and name != "sync-verdicts"}
        self.assertEqual(sorted(cases), ["sync-equal", "sync-major", "sync-minor"])
        fixtures = {name: mapping(job["with"])["fixture"] for name, job in cases.items()}
        self.assertEqual(fixtures, {"sync-minor": "pins=v1.1.0 content=v1.0.0", "sync-equal": "pins=v1.0.0 content=v1.0.0",
                                    "sync-major": "pins=v2.0.0 content=v1.0.0"})
        for job in cases.values():
            self.assertEqual(job["uses"], "./.github/workflows/sync.yml")
            self.assertNotIn("app-id", mapping(job["with"]))
            self.assertNotIn("secrets", job)
        verdicts = mapping(self.jobs["sync-verdicts"])
        self.assertEqual(verdicts["needs"], "[sync-minor, sync-equal, sync-major]")
        source = step_sources(SELF_TEST.read_text(encoding="utf-8"), "sync-verdicts")["Each case reached the plan it should"]
        for phrase in ("tests/sync_fixture.py --expected", "chore: fleet content v1.1.0", "fleet v2 needs a migration: see CHANGELOG",
                       "^\\.github/workflows/", "another major version"):
            self.assertIn(phrase, source)


if __name__ == "__main__":
    unittest.main()
