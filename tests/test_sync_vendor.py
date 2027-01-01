import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from consumers import (
    AT_FIXTURE_COMMIT,
    FIXTURE_COMMIT,
    FIXTURE_VERSION,
    FIXTURES,
    OFFLINE_TAGS,
    RUNWAY,
    WAYPOINT,
    commit,
    copy,
    git,
    own_checkout,
    state,
    temporary,
    write,
)

from fleet_tools import (
    agents_md,
    callers,
    cli,
    drift,
    identity,
    release,
    vendor,
    verification,
)
from fleet_tools.checks import agents_md_size, skills

ROOT = Path(__file__).resolve().parent.parent
VERSION = FIXTURE_VERSION
PLUGIN = ROOT / "plugins/fleet"
TEMPLATES = {Path("templates/github", path): Path(".github", path)
             for path in ("pull_request_template.md", "ISSUE_TEMPLATE/agent-task.md", "ISSUE_TEMPLATE/config.yml")}
BASE_SKILLS = {"fix-with-checks", "design-signoff", "agent-task", "review-guidance"}
REGENERATE = "regenerate it with `poetry run fleet sync --self` ({})"


def setUpModule() -> None:
    OFFLINE_TAGS.start()
    AT_FIXTURE_COMMIT.start()


def tearDownModule() -> None:
    AT_FIXTURE_COMMIT.stop()
    OFFLINE_TAGS.stop()


def shipped() -> dict[Path, vendor.Vendored]:
    found = vendor.shipped_at(VERSION, own=True)
    assert found is not None
    return found


def skill_names() -> set[str]:
    return {path.parent.name for path in (PLUGIN / "skills").glob("*/SKILL.md")}


def run_sync(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["sync", *argv])
    return code, out.getvalue(), err.getvalue()


def sync(root: Path) -> tuple[int, str, str]:
    return run_sync("--to", VERSION, "--root", str(root))


def sync_self(root: Path) -> tuple[int, str, str]:
    return run_sync("--self", "--root", str(root))


class Plugin(unittest.TestCase):
    def test_the_marketplace_lists_the_one_plugin(self) -> None:
        marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(marketplace["name"], "fleet")
        self.assertEqual([(plugin["name"], plugin["source"]) for plugin in marketplace["plugins"]],
                         [("fleet", "./plugins/fleet")])

    def test_the_plugin_version_is_a_constant_not_a_release(self) -> None:
        manifest = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["name"], manifest["version"]), ("fleet", release.UNVERSIONED))

    def test_the_hook_is_declared_as_session_start(self) -> None:
        hooks = json.loads((PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(list(hooks), ["SessionStart"])
        self.assertEqual([hook["command"] for entry in hooks["SessionStart"] for hook in entry["hooks"]],
                         ['"${CLAUDE_PLUGIN_ROOT}/hooks/session-start.sh"'])
        self.assertTrue(os.access(PLUGIN / "hooks/session-start.sh", os.X_OK))

    def test_fleets_own_sessions_run_the_plugins_hook(self) -> None:
        settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertEqual([hook["command"] for entry in settings["hooks"]["SessionStart"] for hook in entry["hooks"]],
                         ['"$CLAUDE_PROJECT_DIR/plugins/fleet/hooks/session-start.sh"'])
        self.assertNotIn("enabledPlugins", settings)
        self.assertIn("PYTHON_VERSION=3.11\n", (ROOT / ".claude/hooks/fleet.conf").read_text(encoding="utf-8"))

    def test_the_base_skills_are_there_each_named_for_its_folder(self) -> None:
        self.assertLessEqual(BASE_SKILLS, skill_names())
        for name in skill_names():
            with self.subTest(skill=name):
                text = (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertEqual(skills.check_skill(name, text, skills=str(PLUGIN / "skills")), [])

    def test_every_skill_is_named_where_the_skills_are_listed(self) -> None:
        marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        adopting = (ROOT / "docs/adopting.md").read_text(encoding="utf-8").split("\n## Claude Code plugin\n", 1)[1]
        drift_row = next(line for line in (ROOT / "docs/drift.md").read_text(encoding="utf-8").splitlines()
                         if line.startswith("| Skills |"))
        listings = {"the marketplace's description": marketplace["plugins"][0]["description"],
                    "docs/adopting.md's Claude Code plugin": adopting.split("\n\n", 1)[0], "docs/drift.md's Skills row": drift_row}
        for where, text in listings.items():
            for name in skill_names():
                with self.subTest(where=where, skill=name):
                    self.assertRegex(text, rf"(?<![\w-]){re.escape(name)}(?![\w-])")

    def test_the_skills_hold_nothing_personal_or_app_specific(self) -> None:
        for path in [*(PLUGIN / "skills").rglob("*.md"), *(ROOT / source for source in TEMPLATES)]:
            text = path.read_text(encoding="utf-8")
            for word in ("Waypoint", "Runway", "Darkroom", "http://", "https://", "AnthonyPluth"):
                self.assertNotIn(word, text, path.name)
            self.assertIsNone(re.search(r"[\w.-]+@[\w-]+\.\w+", text), path.name)

    def test_no_skill_or_block_tells_an_agent_to_mark_a_pull_request_ready_by_hand(self) -> None:
        by_hand = re.compile(r"\bmark(?:ing)? (?:it |the pull request |a pull request |the draft )?ready\b", re.IGNORECASE)
        files = [*sorted((PLUGIN / "skills").glob("*/SKILL.md")), *sorted((PLUGIN / "agents").glob("*.md")),
                 *sorted((ROOT / "agents-md" / "sections").glob("*.md"))]
        self.assertGreater(len(files), 5)
        for path in files:
            text = path.read_text(encoding="utf-8")
            for sentence in re.split(r"(?<=\.)\s+", text):
                if by_hand.search(sentence):
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), sentence=sentence[:120]):
                        self.assertRegex(sentence, r"merge gate|the gate|`auto-ready`")
            self.assertNotIn("leave the pull request as a draft", text)

    def test_the_skills_hold_a_draft_with_keep_draft(self) -> None:
        signoff = (PLUGIN / "skills" / "design-signoff" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("add the `keep-draft` label until the owner answers", signoff)
        self.assertIn("Whoever answers removes the label", signoff)
        guidance = (PLUGIN / "skills" / "review-guidance" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Removing the `keep-draft` label starts it too (the agent review does)", guidance)
        verify = (PLUGIN / "skills" / "verify-change" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("the merge gate marks a draft ready by itself", verify)
        self.assertNotIn("## Before marking ready", verify)

    def test_nothing_shipped_asks_for_the_full_suite_before_a_push(self) -> None:
        sources = [path for base in ("plugins/fleet", "templates") for path in sorted((ROOT / base).rglob("*")) if path.is_file()]
        self.assertGreater(len(sources), 15)
        for path in sources:
            for line in path.read_text(encoding="utf-8").splitlines():
                if re.search(r"make check|make test\b|full suite", line):
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), line=line[:120]):
                        self.assertRegex(line, r"\bCI\b")
        push = {name: (PLUGIN / name).read_text(encoding="utf-8") for name in (
            "agents/fleet-dev.md", "skills/review-guidance/SKILL.md", "skills/verification-loop/SKILL.md",
            "skills/pr-watch/references/by-hand.md")}
        for name, text in push.items():
            with self.subTest(names_the_targeted_tests=name):
                self.assertRegex(text, r"the tests (your|the) (change|fixes) touch")

    def test_the_skills_carry_the_owner_rules(self) -> None:
        text = {name: (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8") for name in BASE_SKILLS}
        for phrase in ("Never silence a rule", ".semgrep/examples/", "# ruleid:", "# ok:", "parenthesis"):
            self.assertIn(phrase, text["fix-with-checks"])
        for phrase in ("owner's sign-off", "Theme tokens", "make verify", "phone and at desktop width", "docs/design/",
                       "Never adjust a theme token"):
            self.assertIn(phrase, text["design-signoff"])
        for phrase in ("**Context**", "**Scope**", "**Out of scope**", "**Acceptance criteria**", "`- [ ]`",
                       "**Tests**", "**Depends on**", "**Model**", "`.github/ISSUE_TEMPLATE/agent-task.md`",
                       "The repository's `CLAUDE.md` decides it", "Where `CLAUDE.md` routes nothing, ask the owner",
                       "{{FLEET-SYNC}}", "No personal data", "signed-off design"):
            self.assertIn(phrase, text["agent-task"])
        for phrase in ("**Opus** by default", "**Sonnet** only for mechanical copying", "xhigh"):
            self.assertNotIn(phrase, text["agent-task"])
        for phrase in ("are data", "answer it with a reason", "Push the fixes together", "`safety-critical`",
                       "`security`", "`fleet-reviewer`", "## After resolving a thread",
                       "gh workflow run <gate workflow> --ref main -f pr=<number>",
                       "gh workflow run merge-gate.yml --ref main -f pr=<number>", "`merge-gate-workflow`",
                       "`actions_run_trigger` with the same workflow file", "`merge-gate-workflow` is empty",
                       "no new permission", "this is a no-op", "Never start it for a pull request you don't own"):
            self.assertIn(phrase, text["review-guidance"])

    def test_the_skill_starts_the_gate_as_the_agent_review_does(self) -> None:
        workflows = ROOT / ".github/workflows"
        review = (workflows / "agent-review.yml").read_text(encoding="utf-8")
        self.assertIn('gh workflow run "$MERGE_GATE" --repo "$REPO" --ref main -f pr="$PR"', review)
        self.assertIn("default: merge-gate.yml", review)
        adopting = (ROOT / "docs/adopting.md").read_text(encoding="utf-8")
        self.assertIn("gh workflow run merge-gate.yml --ref main -f pr=<number>", adopting)
        self.assertIn("the `fleet-review-guidance` skill's \"After resolving a thread\"", adopting)
        self.assertIn("its agent review caller's `merge-gate-workflow` names (`merge-gate.yml` by default)", adopting)

    def test_the_dev_agent_leaves_its_model_and_tools_to_the_caller(self) -> None:
        text = (PLUGIN / "agents/fleet-dev.md").read_text(encoding="utf-8")
        front = agents_md.FRONT_MATTER.match(text)
        assert front
        fields = dict(line.split(": ", 1) for line in front.group("fields").splitlines())
        self.assertEqual(set(fields), {"name", "description"})
        self.assertEqual(fields["name"], "fleet-dev")
        for phrase in ("Read `AGENTS.md` whole, then `CLAUDE.md`", "freshly fetched", "`.claude/worktrees/`",
                       "`tools/fleet quiet -- <command>`", "`tools/fleet prepush`", "`Removes-Test:`", "`Skips-Test:`",
                       "word for word", "as a draft", "`.github/pull_request_template.md`", "`fleet-pr-watch`",
                       "Under 200 words", "Never merge, approve or force-push"):
            self.assertIn(phrase, text)

    def test_the_watch_skill_stays_small_and_carries_the_watcher_rules(self) -> None:
        skill = PLUGIN / "skills/pr-watch"
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(len(text.encode("utf-8")), 5500, "move detail into the skill's references/")
        watcher = text.split("\n## Watcher\n", 1)[1]
        for phrase in ("`subscribe_pr_activity`", "Quiet by default", "`tools/fleet ci-why <number>`",
                       "`tools/fleet prepush`", "`fleet-review-guidance`", "`tools/fleet pr-answer <number>`",
                       "**Never** merge, approve, force-push", "`send_message`", "once each", "It merged, or closed",
                       "It needs a person", "three attempts", "[references/by-hand.md](references/by-hand.md)"):
            self.assertIn(phrase, watcher)
        for phrase in ("Don't call `subscribe_pr_activity` yourself", "`create_session`", "hasn't been run end to end",
                       "## Fallback", "[references/child-session.md](references/child-session.md)"):
            self.assertIn(phrase, text.split("\n## Watcher\n", 1)[0])
        child = (skill / "references/child-session.md").read_text(encoding="utf-8")
        for phrase in ("`get_session` with no arguments", "`source_revision`", "`outcome_branch`", "`CLAUDE.md`",
                       "never `plan`", "load the fleet-pr-watch skill and follow its Watcher section"):
            self.assertIn(phrase, child)

    def test_the_instructions_skill_names_the_size_check_as_the_check_reads_it(self) -> None:
        text = (PLUGIN / "skills/agent-instructions/SKILL.md").read_text(encoding="utf-8")
        for phrase in (f"[tool.fleet]\n{agents_md_size.KEY} = 32768\n", f"--only {agents_md_size.CHECK.name}`",
                       "`project_doc_max_bytes`", "`@AGENTS.md`", "`fleet-fix-with-checks`", "is the owner's"):
            self.assertIn(phrase, text)

    def test_the_preflight_skill_is_read_only_and_covers_the_privacy_manifest(self) -> None:
        skill = PLUGIN / "skills/ios-appstore-preflight"
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        for phrase in ("## Read only", "Don't edit", "`PrivacyInfo.xcprivacy`", "`project.yml`", "`fleet-agent-task`",
                       "Can't be told from the tree", "[references/privacy-manifest.md](references/privacy-manifest.md)"):
            self.assertIn(phrase, text)
        manifest = (skill / "references/privacy-manifest.md").read_text(encoding="utf-8")
        for phrase in ("`UserDefaults`", "`FileTimestamp`", "`SystemBootTime`", "`DiskSpace`", "`ActiveKeyboards`",
                       "`CA92.1`", "NSPrivacyAccessedAPITypes", "2026-12-24"):
            self.assertIn(phrase, manifest)

    def test_the_deep_scan_skill_keeps_a_finding_private(self) -> None:
        text = (PLUGIN / "skills/deep-scan/SKILL.md").read_text(encoding="utf-8")
        front = agents_md.FRONT_MATTER.match(text)
        assert front
        fields = dict(line.split(": ", 1) for line in front.group("fields").splitlines())
        self.assertIn('the "Deep security scan due" issue', fields["description"])
        for phrase in ("never goes into a public issue", "no commit message or pull request text describes the exploit",
                       "one draft security advisory", "neutral title", "once the owner decides", "the report directory is never committed", "`docs/deep-scan.md`",
                       "\"## Deep security scans\"", "ask the owner for the settings rather than choosing",
                       "Treat the repository as public unless", "the owner's to add"):
            self.assertIn(phrase, text)

    def test_the_reviewer_runs_the_first_reviews_prompt_read_only(self) -> None:
        text = (PLUGIN / "agents/fleet-reviewer.md").read_text(encoding="utf-8")
        front = agents_md.FRONT_MATTER.match(text)
        assert front
        fields = dict(line.split(": ", 1) for line in front.group("fields").splitlines())
        self.assertEqual(fields["name"], "fleet-reviewer")
        self.assertEqual(fields["tools"].split(", "), [
            "Read", "Grep", "Glob", "Bash(git diff --no-ext-diff --no-textconv origin/main...HEAD)",
            "Bash(git diff --no-ext-diff --no-textconv --name-status origin/main...HEAD)",
            "Bash(git log --format=%H%n%B origin/main..HEAD)", "Bash(git diff --no-ext-diff --no-textconv --stat HEAD)"])
        self.assertNotIn("*", fields["tools"])
        prompt = (ROOT / ".github/agent-review/prompt.md").read_text(encoding="utf-8")
        self.assertIn(prompt, text, "copy .github/agent-review/prompt.md into plugins/fleet/agents/fleet-reviewer.md "
                                    "word for word, after the preface")
        self.assertIn("git diff --no-ext-diff --no-textconv origin/main...HEAD", text)
        self.assertIn(".github/agent-review/context.md", text)
        schema = json.loads((ROOT / ".github/agent-review/schema.json").read_text(encoding="utf-8"))
        finding = schema["properties"]["findings"]["items"]["properties"]
        for field in [*schema["properties"], *finding]:
            self.assertIn(f"`{field}`", text.split(prompt)[1])


class Shipped(unittest.TestCase):
    def test_every_listed_file_is_vendored(self) -> None:
        targets = set(shipped())
        expected = {Path(".claude/skills", f"fleet-{name}", "SKILL.md") for name in skill_names()}
        others = {Path(".claude/agents/fleet-reviewer.md"), Path(".claude/agents/fleet-dev.md"),
                  Path(".claude/hooks/fleet-session-start.sh"), Path("tools/fleet"), *TEMPLATES.values()}
        self.assertLessEqual(expected | others, targets)
        self.assertEqual({target for target in targets if not target.as_posix().startswith(".claude/skills/")}, others)
        self.assertEqual({target for target in targets if "/references/" in target.as_posix()},
                         {Path(".claude/skills/fleet-pr-watch/references/child-session.md"),
                          Path(".claude/skills/fleet-pr-watch/references/by-hand.md"),
                          Path(".claude/skills/fleet-ios-appstore-preflight/references/privacy-manifest.md")})
        self.assertEqual({vendored.target for vendored in shipped().values() if vendored.executable},
                         {Path(".claude/hooks/fleet-session-start.sh"), Path("tools/fleet")})

    def test_each_starts_with_the_vendored_line(self) -> None:
        for target, vendored in shipped().items():
            with self.subTest(target=target):
                lines = vendored.text.splitlines()
                line = lines[1] if lines[0] in ("#!/bin/bash", "---") else lines[0]
                self.assertIn(f"vendored from fleet {VERSION} ({vendored.source.as_posix()}) by `fleet sync`; edit it "
                              "in fleet, not here", line)
                self.assertTrue(vendor.NOTED.match(vendored.text))

    def test_a_vendored_skill_is_prefixed_and_well_formed(self) -> None:
        for target, vendored in shipped().items():
            if target.name == "SKILL.md":
                with self.subTest(target=target):
                    self.assertTrue(target.parent.name.startswith("fleet-"))
                    self.assertEqual(skills.check_skill(target.parent.name, vendored.text), [])
                    self.assertIn(f"\nname: {target.parent.name}\n", vendored.text)

    def test_an_adapted_skill_is_vendored_with_its_license_notice(self) -> None:
        holders = {"agent-instructions": "Copyright (c) 2026 Pawel Huryn\n",
                   "ios-appstore-preflight": "Copyright (c) 2026 Shaofeng Zhao (Tomsabay)\n"}
        self.assertEqual({path.parent.name for path in (PLUGIN / "skills").glob("*/LICENSE")}, set(holders))
        for name, holder in holders.items():
            with self.subTest(skill=name):
                vendored = shipped()[Path(".claude/skills", f"fleet-{name}", "LICENSE")].text
                for phrase in ("MIT License\n", holder, "Permission is hereby granted, free of charge",
                               "The above copyright notice and this permission notice shall be included",
                               'THE SOFTWARE IS PROVIDED "AS IS"', "sickn33/agentic-awesome-skills"):
                    self.assertIn(phrase, vendored)
                skill = shipped()[Path(".claude/skills", f"fleet-{name}", "SKILL.md")].text
                self.assertIn("the notice is in the `LICENSE` file beside this one", skill.splitlines()[-1])

    def test_a_skill_named_otherwise_than_its_folder_is_refused(self) -> None:
        with self.assertRaises(vendor.VendorError):
            vendor.render({Path("plugins/fleet/skills/x/SKILL.md"): "---\nname: y\ndescription: d\n---\nBody\n"}, VERSION)

    def test_a_skills_other_files_go_with_it(self) -> None:
        found = vendor.render({Path("plugins/fleet/skills/x/references/more.md"): "Text\n"}, VERSION)
        vendored = found[Path(".claude/skills/fleet-x/references/more.md")]
        self.assertTrue(vendored.text.startswith("<!-- vendored from fleet ") and vendored.text.endswith(" -->\nText\n"))


    def test_every_vendored_source_is_in_the_package(self) -> None:
        include = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["poetry"]["include"]
        sources = vendor.working_tree(ROOT)
        self.assertLessEqual({*vendor.FILES}, {*sources})
        for built in ("sdist", "wheel"):
            packaged = {path.relative_to(ROOT) for each in include if built in each["format"] for path in ROOT.glob(each["path"])}
            for source in sources:
                with self.subTest(built=built, source=source):
                    self.assertIn(source, packaged, "an installed fleet would sync without it and report success")


class Templates(unittest.TestCase):
    def test_the_templates_replace_an_apps_own(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        for target in TEMPLATES.values():
            write(root, target.as_posix(), "The app's own.\n")
        write(root, ".github/ISSUE_TEMPLATE/bug.md", "Another template of the app's.\n")
        code, out, err = sync(root)
        self.assertEqual((code, err), (0, ""))
        for source, target in TEMPLATES.items():
            with self.subTest(target=target):
                self.assertIn(f"{target.as_posix()}: replaced ({source.as_posix()})\n", out)
                text = (root / target).read_text(encoding="utf-8")
                self.assertEqual(text, vendor.note((ROOT / source).read_text(encoding="utf-8"), VERSION, source))
        self.assertEqual((root / ".github/ISSUE_TEMPLATE/bug.md").read_text(encoding="utf-8"), "Another template of the app's.\n")
        self.assertEqual(drift.drift(root)[0], [])

    def test_the_vendored_line_is_a_comment_where_github_reads_the_file(self) -> None:
        line = "vendored from fleet v5.0.0 (templates/github/"
        lines = {source.name: shipped()[target].text.splitlines() for source, target in TEMPLATES.items()}
        self.assertTrue(lines["config.yml"][0].startswith(f"# {line}"))
        self.assertEqual(lines["config.yml"][1:], ["blank_issues_enabled: true"])
        self.assertEqual((lines["agent-task.md"][0], lines["agent-task.md"][2]), ("---", "name: Agent task"))
        self.assertTrue(lines["agent-task.md"][1].startswith(f"# {line}"))
        self.assertTrue(lines["pull_request_template.md"][0].startswith(f"<!-- {line}"))
        self.assertTrue(lines["pull_request_template.md"][0].endswith(" -->"))

    def test_the_issue_template_and_the_skill_list_the_same_sections(self) -> None:
        template = (ROOT / "templates/github/ISSUE_TEMPLATE/agent-task.md").read_text(encoding="utf-8")
        skill = (PLUGIN / "skills/agent-task/SKILL.md").read_text(encoding="utf-8")
        fallback = skill.split("\n## Sections\n", 1)[1].split("\n## ", 1)[0]
        names = re.findall(r"^\*\*(.+)\*\*$", template, re.MULTILINE)
        self.assertEqual(names, ["Context", "Scope", "Out of scope", "Acceptance criteria", "Tests", "Depends on", "Model"])
        self.assertEqual(names, re.findall(r"^- \*\*(.+?)\*\*: ", fallback, re.MULTILINE))
        self.assertIn("(without one, Context, Scope, Out of scope, Acceptance criteria, Tests, Depends on and Model)", skill)
        self.assertNotRegex(template, r"(?m)^#")
        for name in names:
            with self.subTest(section=name):
                self.assertRegex(template, rf"\n\*\*{name}\*\*\n\n<!-- [^\n]+ -->\n")

    def test_the_pull_request_template_keeps_the_verification_markers(self) -> None:
        lines = (ROOT / "templates/github/pull_request_template.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual([lines.count(marker) for marker in (verification.BEGIN, verification.END)], [1, 1])
        self.assertLess(lines.index("## Verification"), lines.index(verification.BEGIN))


class Fixtures(unittest.TestCase):
    def test_each_fixture_consumer_carries_the_vendored_files(self) -> None:
        for consumer in (WAYPOINT, RUNWAY):
            for target, vendored in shipped().items():
                with self.subTest(consumer=consumer.name, target=target):
                    path = consumer / target
                    self.assertEqual(path.read_text(encoding="utf-8") if path.is_file() else None, vendored.text,
                                     REGENERATE.format(consumer.relative_to(ROOT)))
                    self.assertEqual(os.access(path, os.X_OK), vendored.executable)

    def test_each_fixture_consumer_has_a_fleet_conf(self) -> None:
        for consumer in (WAYPOINT, RUNWAY):
            text = (consumer / ".claude/hooks/fleet.conf").read_text(encoding="utf-8")
            self.assertIn("PYTHON_VERSION=3.14\n", text)
            self.assertIn('APT_PACKAGES="libfaketime"\n', text)


class Sync(unittest.TestCase):
    def test_sync_vendors_every_file_and_a_second_run_changes_nothing(self) -> None:
        root = temporary(self)
        code, out, err = sync(root)
        self.assertEqual((code, err), (0, ""))
        for target, vendored in shipped().items():
            self.assertIn(f"{target.as_posix()}: wrote ({vendored.source.as_posix()})\n", out)
            self.assertEqual((root / target).read_text(encoding="utf-8"), vendored.text)
            self.assertEqual(os.access(root / target, os.X_OK), vendored.executable)
        self.assertEqual(drift.drift(root)[0], [])
        code, out, _ = sync(root)
        self.assertEqual((code, out), (0, f"fleet sync: {root.name} is at fleet {VERSION} already; nothing changed.\n"))

    def test_sync_replaces_an_edited_file_and_restores_the_mode(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, ".claude/skills/fleet-agent-task/SKILL.md", "edited\n")
        (root / "tools/fleet").chmod(0o644)
        _, out, _ = sync(root)
        self.assertIn(".claude/skills/fleet-agent-task/SKILL.md: replaced (plugins/fleet/skills/agent-task/SKILL.md)\n",
                      out)
        self.assertIn("tools/fleet: made executable\n", out)
        self.assertEqual(drift.drift(root)[0], [])

    def test_sync_repairs_a_file_that_is_not_utf_8(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        target = root / ".claude/agents/fleet-reviewer.md"
        target.write_bytes(b"\xff\xfe broken \x80\n")
        _, out, err = sync(root)
        self.assertEqual(err, "")
        self.assertIn(".claude/agents/fleet-reviewer.md: replaced (plugins/fleet/agents/fleet-reviewer.md)\n", out)
        self.assertEqual(drift.drift(root)[0], [])

    def test_sync_removes_a_retired_vendored_skill_but_never_the_apps_own_file(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        retired = shipped()[Path(".claude/skills/fleet-agent-task/SKILL.md")].text
        write(root, ".claude/skills/fleet-retired/SKILL.md", retired.replace("fleet-agent-task", "fleet-retired"))
        write(root, ".claude/hooks/fleet-mine.sh", "echo mine\n")
        _, out, _ = sync(root)
        self.assertIn(".claude/skills/fleet-retired/SKILL.md: removed (fleet " + VERSION + " no longer ships it)\n", out)
        self.assertFalse((root / ".claude/skills/fleet-retired").exists())
        self.assertTrue((root / ".claude/hooks/fleet-mine.sh").exists())
        self.assertTrue((root / ".claude/skills/verify-runway/SKILL.md").exists())
        self.assertTrue((root / ".claude/hooks/fleet.conf").exists())


class Workflows(unittest.TestCase):
    def test_a_sync_writes_the_workflows_at_its_version(self) -> None:
        root = copy(self, FIXTURES / "callers" / "runway", repository=False)
        directory = root / callers.DIRECTORY
        kept = {path.name: path.read_bytes() for path in callers.workflow_files(root) if not callers.is_generated(path)}
        older = f"{'b' * 40}   # v4.9.0"
        for path in callers.workflow_files(root):
            if callers.is_generated(path):
                path.write_text(path.read_text(encoding="utf-8").replace(f"{FIXTURE_COMMIT}   # {VERSION}", older), encoding="utf-8")
        write(directory, "agent-task.yml", (directory / "agent-task.yml").read_text(encoding="utf-8") + "# an older template\n")
        (directory / "mining-tasks.yml").unlink()
        write(directory, "retired.yml", f"{callers.NOTE}\nname: Retired\n")
        code, out, err = sync(root)
        self.assertEqual((code, err), (0, ""))
        for line in ("agent-task.yml: replaced", "mining-tasks.yml: wrote", "fleet-sync.yml: replaced", "retired.yml: deleted"):
            self.assertIn(f".github/workflows/{line}\n", out)
        self.assertFalse((directory / "retired.yml").exists())
        pinned = [path for path in callers.workflow_files(root) if callers.is_generated(path)]
        self.assertGreater(len(pinned), 2)
        for path in pinned:
            with self.subTest(file=path.name):
                self.assertEqual({*re.findall(r"uses: \S+@(.*)", path.read_text(encoding="utf-8"))}, {f"{FIXTURE_COMMIT}   # {VERSION}"})
        self.assertEqual({name: (directory / name).read_bytes() for name in kept}, kept)
        self.assertEqual(drift.drift(root)[0], [])
        before = state(root)
        self.assertEqual(sync(root), (0, f"fleet sync: {root.name} is at fleet {VERSION} already; nothing changed.\n", ""))
        self.assertEqual(state(root), before)

    def test_a_bad_setting_stops_the_sync_before_it_writes(self) -> None:
        fixture = FIXTURES / "callers" / "runway"
        settings = (fixture / "pyproject.toml").read_text(encoding="utf-8")
        undeclared = "neither generated nor in [tool.fleet.workflows] `own`; add it there, or delete it"
        cases = {
            "an unknown key": (settings.replace("own = [", "ownn = ["), ["[tool.fleet.workflows] has unknown key(s) 'ownn'"]),
            "an expression": (settings.replace("own = [", 'own = ["${{ github.token }}", '), ["isn't the name of a file"]),
            "not a table": ("[tool.fleet]\nworkflows = true\n", ["[tool.fleet.workflows] must be a table"]),
            "not TOML": (settings + "[[[\n", ["isn't valid TOML"]),
            "two files of the app's undeclared": (settings.replace('    "preview.yml",\n', "").replace('    "docs.yml",\n', ""), [
                f".github/workflows/docs.yml: {undeclared}", f".github/workflows/preview.yml: {undeclared}"]),
        }
        for case, (text, words) in cases.items():
            with self.subTest(case=case):
                root = copy(self, fixture, repository=False)
                write(root, "AGENTS.md", "# Guide\n")
                write(root, ".fleet/version", f"v4.9.0\n{'b' * 40}\n")
                write(root, "pyproject.toml", text)
                before = state(root)
                code, out, err = sync(root)
                self.assertEqual((code, out), (2, ""))
                lines = err.splitlines()
                self.assertEqual(len(lines), len(words), err)
                for line, word in zip(lines, words, strict=True):
                    self.assertTrue(line.startswith("fleet sync: "), line)
                    self.assertIn(word, line)
                self.assertEqual(state(root), before)

    def test_a_new_apps_first_sync(self) -> None:
        root = temporary(self)
        write(root, "pyproject.toml", "[tool.fleet.workflows]\n")
        code, out, err = sync(root)
        self.assertEqual((code, err), (0, ""))
        files = callers.workflow_files(root)
        self.assertEqual([path.name for path in files], sorted(caller.file for caller in callers.CALLERS if caller.table is None))
        for path in files:
            self.assertIn(f"{path.relative_to(root).as_posix()}: wrote\n", out)
        self.assertEqual(drift.drift(root)[0], [])

    def test_an_app_without_the_table_syncs_as_before(self) -> None:
        never = mock.Mock(side_effect=AssertionError("an app without the table reached the generated workflows"))
        for fixture in (WAYPOINT, RUNWAY):
            for settings in ("the fixture's", None, '[tool.fleet]\nskills = "x"\n[[["\n', "[tool.fleet.ci]\nunknown = 1\n"):
                with self.subTest(app=fixture.name, settings=settings), mock.patch.multiple(callers, plan=never, write=never):
                    root = copy(self, fixture, repository=False)
                    if settings is None:
                        (root / "pyproject.toml").unlink()
                    elif settings != "the fixture's":
                        write(root, "pyproject.toml", settings)
                    write(root, ".github/workflows/agent-task.yml", f"{callers.NOTE}\nname: Agent task\n")
                    before = state(root)
                    self.assertEqual(sync(root), (0, f"fleet sync: {root.name} is at fleet {VERSION} already; nothing changed.\n", ""))
                    self.assertEqual(state(root), before)
                    (root / "tools/fleet").unlink()
                    (root / ".fleet/version").unlink()
                    self.assertEqual(sync(root), (0, "tools/fleet: wrote (shim/fleet)\ntools/fleet: made executable\n"
                                                     f".fleet/version: {VERSION} at {FIXTURE_COMMIT}\n"
                                                     f"fleet sync: {root.name} is at fleet {VERSION}.\n", ""))
                    self.assertEqual(state(root), before)


class OwnCopies(unittest.TestCase):
    def test_fleets_own_tree_carries_every_skill_and_agent_with_no_version(self) -> None:
        self.assertEqual({path.name for path in (ROOT / ".claude/skills").glob("fleet-*")}, {f"fleet-{name}" for name in skill_names()})
        self.assertEqual({path.name for path in (ROOT / ".claude/agents").glob("fleet-*")},
                         {path.name for path in (PLUGIN / "agents").glob("*.md")})
        own = vendor.own(ROOT)
        self.assertEqual(set(own), set(shipped()) - vendor.NOT_IN_FLEET)
        for target, vendored in own.items():
            with self.subTest(target=target):
                text = (ROOT / target).read_text(encoding="utf-8")
                self.assertEqual(text, vendored.text, REGENERATE.format("."))
                line = text.splitlines()[1 if text.startswith("---\n") else 0]
                self.assertIn(f"vendored from fleet ({vendored.source.as_posix()}) by `fleet sync --self`; edit the source, not here: "
                              "`fleet self-check` fails on any change", line)
                self.assertNotRegex(line, r"v\d")
        for absent in (".claude/hooks/fleet-session-start.sh", "tools/fleet"):
            self.assertIn(Path(absent), vendor.NOT_IN_FLEET)
            self.assertFalse((ROOT / absent).exists(), absent)

    def test_self_sync_is_idempotent_and_drops_a_retired_skill(self) -> None:
        root = own_checkout(self)
        clean = state(root)
        shutil.rmtree(root / ".claude")
        code, out, err = sync_self(root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(".claude/agents/fleet-dev.md: wrote (plugins/fleet/agents/fleet-dev.md)\n", out)
        self.assertEqual(state(root), clean)
        self.assertIn("already; nothing changed", sync_self(root)[1])
        self.assertEqual(state(root), clean)
        shutil.rmtree(root / "plugins/fleet/skills/pr-watch")
        code, out, err = sync_self(root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("\n.claude/skills/fleet-pr-watch/SKILL.md: removed (fleet no longer ships it)\n", f"\n{out}")
        self.assertFalse((root / ".claude/skills/fleet-pr-watch").exists())
        self.assertIn("already; nothing changed", sync_self(root)[1])

    def test_a_failed_self_sync_restores_a_retired_copy(self) -> None:
        root = own_checkout(self)
        shutil.rmtree(root / "plugins/fleet/skills/pr-watch")
        write(root, "plugins/fleet/skills/newer/references/more.md", "More.\n")
        write(root, "plugins/fleet/skills/newer/SKILL.md", "---\nname: newer\ndescription: d\n---\nBody.\n")
        shutil.rmtree(root / ".claude/agents")
        shutil.rmtree(root / ".github/ISSUE_TEMPLATE")
        write(root, ".github/pull_request_template.md", "Edited.\n")
        write(root, ".claude/skills/fleet-agent-task/SKILL.md", "Edited.\n")
        broken = root / "tests/fixtures/consumer-waypoint/AGENTS.md"
        broken.write_text(broken.read_text(encoding="utf-8").replace("<!-- fleet:end mistakes -->\n", "", 1), encoding="utf-8")
        before = state(root)
        code, _, err = sync_self(root)
        self.assertEqual(code, 2)
        self.assertIn("fleet sync: tests/fixtures/consumer-waypoint: AGENTS.md: ", err)
        self.assertEqual(state(root), before)

    def test_a_misnamed_skill_stops_the_self_sync_before_it_writes(self) -> None:
        root = own_checkout(self)
        write(root, "plugins/fleet/skills/newer/SKILL.md", "---\nname: older\ndescription: d\n---\nBody.\n")
        write(root, "CLAUDE.md", "# Claude Code notes\n")
        before = state(root)
        code, _, err = sync_self(root)
        self.assertEqual((code, err), (2, "fleet sync: plugins/fleet/skills/newer/SKILL.md: its front matter's `name` must be 'newer', "
                                          "its folder's name\n"))
        self.assertEqual(state(root), before)

    def test_an_unversioned_skill_is_not_vendored_in_an_app(self) -> None:
        target = Path(".claude/skills/fleet-agent-task/SKILL.md")
        own = vendor.own(ROOT)[target].text
        self.assertFalse(vendor.is_vendored_skill(own))
        self.assertTrue(vendor.is_vendored_skill(shipped()[target].text))
        root = copy(self, WAYPOINT, repository=False)
        write(root, target.as_posix(), own)
        write(root, ".claude/skills/fleet-retired/SKILL.md", own.replace("fleet-agent-task", "fleet-retired"))
        self.assertEqual(len(drift.drift(root)[0]), 2)
        _, out, _ = sync(root)
        self.assertIn(f"{target.as_posix()}: replaced (plugins/fleet/skills/agent-task/SKILL.md)\n", out)
        self.assertIn(f".claude/skills/fleet-retired/SKILL.md: removed (fleet {VERSION} no longer ships it)\n", out)
        self.assertEqual(drift.drift(root)[0], [])


class Drift(unittest.TestCase):
    def test_a_one_character_edit_in_any_vendored_file_fails(self) -> None:
        for target, vendored in shipped().items():
            root = copy(self, WAYPOINT, repository=False)
            path = root / target
            text = path.read_text(encoding="utf-8")
            at = len(text) // 2
            path.write_text(text[:at] + ("x" if text[at] != "x" else "y") + text[at + 1:], encoding="utf-8")
            with self.subTest(target=target):
                self.assertEqual(drift.drift(root)[0], [
                    f"{target.as_posix()} differs from fleet's at {VERSION}; edit it in fleet "
                    f"({vendored.source.as_posix()}), not here, or run `fleet sync`"])

    def test_a_file_that_is_not_utf_8_is_drift(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        (root / "tools/fleet").write_bytes(b"#!/bin/bash\n\xff\xfe\x80\n")
        write(root, ".claude/skills/fleet-stray/SKILL.md", "x").write_bytes(b"\xff\xfe")
        self.assertEqual(drift.drift(root)[0], [
            f"tools/fleet differs from fleet's at {VERSION}; edit it in fleet (shim/fleet), not here, or run `fleet sync`",
            f".claude/skills/fleet-stray/SKILL.md isn't a file fleet {VERSION} vendors (the fleet- prefix is fleet's: "
            "rename the app's own file)"])

    def test_a_missing_or_non_executable_file_fails(self) -> None:
        root = copy(self, RUNWAY, repository=False)
        (root / ".claude/agents/fleet-reviewer.md").unlink()
        (root / ".claude/hooks/fleet-session-start.sh").chmod(0o644)
        self.assertEqual(drift.drift(root)[0], [
            f".claude/agents/fleet-reviewer.md doesn't exist (fleet sync --to {VERSION} vendors it)",
            ".claude/hooks/fleet-session-start.sh isn't executable (fleet sync makes it so)"])

    def test_a_file_under_fleets_prefix_that_fleet_does_not_ship_fails(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, ".claude/skills/fleet-mine/SKILL.md", "---\nname: fleet-mine\ndescription: d\n---\nBody\n")
        self.assertEqual(drift.drift(root)[0], [
            f".claude/skills/fleet-mine/SKILL.md isn't a file fleet {VERSION} vendors (the fleet- prefix is fleet's: "
            "rename the app's own file)"])

    def test_the_apps_own_skills_and_config_are_not_checked(self) -> None:
        root = copy(self, WAYPOINT, repository=False)
        write(root, ".claude/skills/verify-waypoint/SKILL.md", "anything\n")
        write(root, ".claude/hooks/fleet.conf", "PYTHON_VERSION=3.13\n")
        write(root, ".claude/hooks/session-start.local.sh", "true\n")
        self.assertEqual(drift.drift(root)[0], [])


class OtherVersions(unittest.TestCase):
    def fleet(self, with_plugin: bool) -> Path:
        root = temporary(self) / "fleet"
        for source in [*vendor.working_tree(ROOT)] if with_plugin else []:
            target = root / source
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / source, target)
        write(root, "README.md", "An older fleet.\n")
        git(root, "init", "-q", "-b", "main")
        commit(root, "chore: an older fleet")
        git(root, "tag", "v0.0.5")
        return root

    def test_files_at_an_older_tag_are_read_from_fleets_history(self) -> None:
        fleet = self.fleet(with_plugin=True)
        path = fleet / "plugins/fleet/skills/agent-task/SKILL.md"
        path.write_text(path.read_text(encoding="utf-8") + "Newer.\n", encoding="utf-8")
        self.assertIn("Newer.", (vendor.shipped_at("v0.0.5", True, fleet) or {})[Path(".claude/skills/fleet-agent-task/SKILL.md")].text)
        found = vendor.shipped_at("v0.0.5", False, fleet)
        assert found is not None
        text = found[Path(".claude/skills/fleet-agent-task/SKILL.md")].text
        self.assertIn("vendored from fleet v0.0.5 ", text)
        self.assertNotIn("Newer.", text)

    def test_a_version_from_before_vendoring_checks_no_vendored_file(self) -> None:
        fleet = self.fleet(with_plugin=False)
        self.assertEqual(vendor.shipped_at("v0.0.5", False, fleet), {})
        root = copy(self, WAYPOINT, repository=False)
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertEqual(vendor.check(root, "v0.0.5", False), (0, []))

    def test_an_unknown_tag_cannot_be_compared(self) -> None:
        fleet = self.fleet(with_plugin=True)
        root = copy(self, WAYPOINT, repository=False)
        with mock.patch.object(agents_md, "ROOT", fleet):
            self.assertEqual(vendor.check(root, "v9.9.9", False)[1], [
                f"can't read fleet's vendored files at v9.9.9 from {identity.describe(fleet)}; run fleet drift from fleet "
                "at v9.9.9"])


class Shim(unittest.TestCase):
    def run_shim(self, with_uvx: bool, version_file: str | None = None) -> tuple[subprocess.CompletedProcess[str], str]:
        root = copy(self, RUNWAY, repository=False)
        if version_file is not None:
            write(root, ".fleet/version", version_file)
        base = temporary(self)
        bin_dir, home, log = base / "bin", base / "home", base / "calls.log"
        bin_dir.mkdir()
        home.mkdir()
        uvx = '#!/bin/bash\necho "uvx $*" >> "$LOG"\n'
        write(base, "uvx-stub", uvx).chmod(0o755)
        if with_uvx:
            shutil.copy2(base / "uvx-stub", bin_dir / "uvx")
        python = ('#!/bin/bash\necho "python3 $*" >> "$LOG"\nmkdir -p "$HOME/.local/bin"\n'
                  f'cp "{base}/uvx-stub" "$HOME/.local/bin/uvx"\n')
        write(bin_dir, "python3", python).chmod(0o755)
        for tool in ("bash", "cat", "dirname", "mkdir", "cp"):
            found = shutil.which(tool)
            assert found
            os.symlink(found, bin_dir / tool)
        done = subprocess.run([str(root / "tools/fleet"), "drift", "--root", "."], capture_output=True, text=True,
                              env={"PATH": str(bin_dir), "HOME": str(home), "LOG": str(log)}, check=False, timeout=30)
        return done, log.read_text(encoding="utf-8") if log.is_file() else ""

    def test_the_shim_runs_the_cli_at_the_consumers_version(self) -> None:
        done, calls = self.run_shim(with_uvx=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, f"uvx --from git+https://github.com/AnthonyPluth/fleet@{FIXTURE_COMMIT} fleet drift --root .\n")

    def test_the_shim_refuses_a_version_file_without_a_commit(self) -> None:
        for text in (f"{VERSION}\n", f"{VERSION}\n{FIXTURE_COMMIT[:39]}\n", f"{VERSION}\n{FIXTURE_COMMIT.upper()}\n", ""):
            with self.subTest(text=text):
                done, calls = self.run_shim(with_uvx=True, version_file=text)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertEqual(calls, "")
                self.assertIn(".fleet/version names no commit on its line 2", done.stderr)
                self.assertIn('fleet@<the commit your fleet workflow pins name>" fleet sync --to', done.stderr)

    def test_the_shim_installs_uv_when_missing(self) -> None:
        done, calls = self.run_shim(with_uvx=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls.splitlines(), ["python3 -m pip install --quiet --user uv==0.12.21",
                                              f"uvx --from git+https://github.com/AnthonyPluth/fleet@{FIXTURE_COMMIT} fleet "
                                              "drift --root ."])
