import contextlib
import io
import json
import os
import unittest
from typing import Any
from unittest import mock

from consumers import FIXTURES, temporary, write

from fleet_tools import caller_settings, ci_changes, cli

HERE = FIXTURES / "ci-changes"
LISTINGS: dict[str, dict[str, Any]] = json.loads((HERE / "listings.json").read_text(encoding="utf-8"))
DECISIONS: dict[str, dict[str, Any]] = json.loads((HERE / "decisions.json").read_text(encoding="utf-8"))
SHARDS = {"runway": (1, 3, 1), "waypoint": (0, 6, 3), "darkroom": (4, 6, 1)}
SEMGREP = {"darkroom"}
Row = tuple[str, str, str]
COMPONENT: Row = ("modified", "frontend/src/lib/Example.svelte", "")
GUIDE: Row = ("modified", "docs/guide.md", "")
MODULE: Row = ("modified", "runway/domain/example.py", "")
SETTINGS: Row = ("modified", "pyproject.toml", "")
BACKEND = ["lint", "sqlite", "postgres", "coverage"]
WEB = ["web", "web-test", "web-coverage"]
CODE = ["generated", *BACKEND, *WEB]


def settings(app: str) -> str:
    return (HERE / app / "pyproject.toml").read_text(encoding="utf-8")


def rows(listing: dict[str, Any], app: str) -> list[Row]:
    found = []
    for number in range(listing.get("times", 1)):
        for status, path, previous in listing["files"]:
            path, previous = (name.replace("{app}", app).replace("{n}", str(number)) for name in (path, previous))
            found.append((status, path, previous))
    return found


def expected(app: str, answer: dict[str, Any]) -> tuple[list[str], Any]:
    sqlite, postgres, _ = SHARDS[app]
    backend = [name for name, runs in (("lint", True), ("sqlite", sqlite), ("postgres", postgres), ("coverage", True)) if runs]
    if app == "darkroom":
        jobs = ["generated", "semgrep-rules", *(backend + WEB if answer["code"] else []), *(["docs-tests"] if answer["docs_only"] else [])]
        return jobs, "all" if answer["code"] else []
    web = [] if not answer["web"] else WEB if answer["web_tests"] == "all" else ["web"]
    return ["generated", *(backend if answer["backend"] else []), *web], answer["web_tests"]


class Command(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = temporary(self)

    def fleet(self, *arguments: str, environment: dict[str, str] | None = None) -> tuple[int, dict[str, Any], str]:
        output = self.folder / "output"
        output.write_text("before=1\n", encoding="utf-8")
        kept = {name: value for name, value in os.environ.items() if name not in ("NEEDS", "GITHUB_ACTIONS")}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {**kept, "GITHUB_OUTPUT": str(output), **(environment or {})}, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["ci-changes", *arguments])
        first, *lines = output.read_text(encoding="utf-8").splitlines()
        self.assertEqual(first, "before=1")
        self.printed = out.getvalue()
        return code, {name: json.loads(value) for name, _, value in (line.partition("=") for line in lines)}, err.getvalue()


class DecideTest(Command):
    def ask(self, listing: list[Row] | str | bytes | None, base: str | None, head: str | None = "", event: str = "pull_request",
            shards: tuple[int, int, int] = (1, 3, 1), extra: tuple[str, ...] = ()) -> tuple[int, dict[str, Any], str]:
        files = self.folder / "changed"
        files.unlink(missing_ok=True)
        if isinstance(listing, list):
            listing = "".join("\t".join(row) + "\n" for row in listing)
        if listing is not None:
            files.write_bytes(listing.encode() if isinstance(listing, str) else listing)
        for name, text in (("base", base), ("head", base if head == "" else head)):
            (self.folder / name).mkdir(exist_ok=True)
            (self.folder / name / "pyproject.toml").unlink(missing_ok=True)
            if text is not None:
                write(self.folder / name, "pyproject.toml", text)
        return self.fleet("decide", "--event", event, "--files", str(files), "--base", str(self.folder / "base"),
                          "--head", str(self.folder / "head"), "--sqlite-shards", str(shards[0]), "--postgres-shards", str(shards[1]),
                          "--web-shards", str(shards[2]), *extra)

    def decide(self, *arguments: Any, **options: Any) -> dict[str, Any]:
        code, outputs, err = self.ask(*arguments, **options)
        self.assertEqual((code, err), (0, ""))
        return outputs

    def assertEverything(self, outputs: dict[str, Any]) -> None:
        self.assertEqual((outputs["jobs"], outputs["web-tests"]), (CODE, "all"))

    def test_the_decisions_are_todays_in_each_app(self) -> None:
        self.assertGreaterEqual(len(LISTINGS), 25)
        for app, captured in DECISIONS.items():
            self.assertEqual(captured["answers"].keys(), LISTINGS.keys())
            for name, listing in LISTINGS.items():
                with self.subTest(app=app, listing=name):
                    outputs = self.decide(rows(listing, app), settings(app), event=listing.get("event", "pull_request"),
                                          shards=SHARDS[app], extra=("--semgrep-rules",) if app in SEMGREP else ())
                    self.assertEqual((outputs["jobs"], outputs["web-tests"]), expected(app, captured["answers"][name]))

    def test_a_change_to_fleets_settings_runs_everything(self) -> None:
        base = settings("runway")
        widened = base.replace('backend-only = [', 'backend-only = ["frontend/", ')
        self.assertNotEqual(base, widened)
        self.assertEverything(self.decide([COMPONENT, SETTINGS], base, widened))
        self.assertEverything(self.decide([GUIDE, SETTINGS], base, base.replace('".claude/skills"', '".claude/others"')))
        self.assertEverything(self.decide([GUIDE, SETTINGS], base, base.replace("[tool.fleet.ci]", "[tool.fleet.gone]")))
        self.assertEverything(self.decide([GUIDE], base + "\n[tool.fleet.verification]\nrequired = true\n", base + "\n[tool.fleet.verification]\nrequired = 1\n"))

    def test_another_change_to_pyproject_follows_the_settings(self) -> None:
        base = settings("runway")
        outputs = self.decide([SETTINGS], base, base.replace("example==1.0", "example==1.1"))
        self.assertEqual((outputs["jobs"], outputs["web-tests"]), (["generated", *BACKEND], []))

    def test_a_base_without_settings_runs_everything(self) -> None:
        head = settings("runway")
        bare = head[:head.index("[tool.fleet.ci]")]
        self.assertEverything(self.decide([GUIDE, SETTINGS], bare, head))
        self.assertEverything(self.decide([GUIDE], bare, bare))
        self.assertEverything(self.decide([GUIDE], None, head))
        self.assertEverything(self.decide([GUIDE], None, None))

    def test_a_file_that_doesnt_parse_runs_everything(self) -> None:
        for base, head in (("[tool.fleet", "[tool.fleet"), ("[tool.fleet", settings("runway")), (settings("runway"), "[tool.fleet"),
                           (settings("runway"), None)):
            with self.subTest(base=base, head=head):
                self.assertEverything(self.decide([GUIDE], base, head))

    def test_a_listing_that_cant_be_read_runs_everything(self) -> None:
        for listing in (None, "", "\n", "modified\tdocs/guide.md\n", "docs/guide.md\n", "modified\t\t\n", "surprised\tdocs/guide.md\t\n",
                        "renamed\tdocs/guide.md\t\n", "modified\tdocs/a\\qb.md\t\n", b"modified\tdocs/\xff.md\t\n",
                        "modified\tdocs/guide.md\t\nmodified\tdocs/gui"):
            with self.subTest(listing=listing):
                self.assertEverything(self.decide(listing, settings("runway")))

    def test_every_other_event_runs_everything(self) -> None:
        for event in ("push", "workflow_dispatch", "schedule", "merge_group", "pull_request_target", ""):
            with self.subTest(event=event):
                self.assertEverything(self.decide([GUIDE], settings("runway"), event=event))
                self.assertEverything(self.decide(None, None, event=event))

    def test_a_renamed_files_old_path_counts(self) -> None:
        outputs = self.decide([("renamed", "docs/example.md", "runway/example.md")], settings("runway"))
        self.assertEqual(outputs["jobs"], ["generated", *BACKEND])
        self.assertEverything(self.decide([("renamed", "docs/example.md", ".github/example.md")], settings("runway")))

    def test_a_path_under_github_runs_everything_whatever_the_settings_say(self) -> None:
        for key in ("web-only", "backend-only"):
            with self.subTest(key=key):
                base = settings("runway").replace(f"\n{key} = [", f'\n{key} = [".github/", ')
                self.assertNotEqual(base, settings("runway"))
                self.assertEverything(self.decide([("modified", ".github/workflows/example.yml", "")], base))

    def test_a_generated_file_under_docs_is_code_in_darkroom(self) -> None:
        jobs = self.decide([("modified", "docs/openapi.json", "")], settings("darkroom"))["jobs"]
        self.assertIn("sqlite", jobs)
        self.assertIn("web", jobs)
        self.assertNotIn("docs-tests", jobs)
        self.assertEqual(self.decide([GUIDE], settings("darkroom"))["jobs"], ["generated", "docs-tests"])
        self.assertNotIn("docs-tests", self.decide([GUIDE, MODULE], settings("darkroom"))["jobs"])

    def test_without_affected_tests_every_vitest_test_runs(self) -> None:
        on = settings("runway")
        off = on.replace("web-affected-tests = true\n", "")
        self.assertEqual(self.decide([COMPONENT], on), {"jobs": ["generated", "web"], "web-tests": ["src/lib/Example.svelte"],
                                                        "sqlite": [1], "postgres": [1, 2, 3], "web": [1]})
        outputs = self.decide([COMPONENT], off)
        self.assertEqual((outputs["jobs"], outputs["web-tests"]), (["generated", *WEB], "all"))

    def test_a_change_the_web_tests_only_read_runs_them_all(self) -> None:
        base = settings("runway").replace('web-tests-all = [', 'web-tests-all = ["tests/shared/", ')
        outputs = self.decide([("modified", "tests/shared/example.json", "")], base)
        self.assertEqual((outputs["jobs"], outputs["web-tests"]), (CODE, "all"))

    def test_a_path_both_lists_name_runs_both_halves(self) -> None:
        base = settings("runway").replace('web-only = [', 'web-only = ["runway/static/", ')
        self.assertEverything(self.decide([("modified", "runway/static/example.js", "")], base))
        both = settings("runway").replace('web-only = [', 'web-only = ["runway/shared/", ')
        self.assertEverything(self.decide([("modified", "runway/shared/example.json", "")], both))

    def test_a_directory_ends_in_a_slash_and_a_file_matches_exactly(self) -> None:
        for path in ("poetry.lock.bak", "pyproject.toml/example", "runwayish/example.py", "docsish/guide.md"):
            with self.subTest(path=path):
                self.assertEverything(self.decide([("added", path, "")], settings("runway")))

    def test_a_shard_count_of_zero_leaves_its_job_out(self) -> None:
        for shards, gone in (((0, 3, 1), ["sqlite"]), ((1, 0, 1), ["postgres"]), ((0, 0, 1), ["sqlite", "postgres", "coverage"]), ((1, 3, 0), WEB)):
            with self.subTest(shards=shards):
                outputs = self.decide([GUIDE], settings("runway"), event="push", shards=shards)
                self.assertEqual(outputs["jobs"], [name for name in CODE if name not in gone])
                self.assertEqual([outputs["sqlite"], outputs["postgres"], outputs["web"]], [list(range(1, count + 1)) for count in shards])

    def test_a_shard_count_is_a_whole_number(self) -> None:
        for count in ("-1", "two", "1.5", ""):
            with self.subTest(count=count), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                cli.main(["ci-changes", "decide", "--event", "push", "--files", "x", "--base", "x", "--head", "x", "--sqlite-shards", count,
                          "--postgres-shards", "0", "--web-shards", "0"])
            self.assertEqual(raised.exception.code, 2)

    def test_every_job_that_can_be_wanted_is_in_the_list_of_jobs(self) -> None:
        everything = self.decide([GUIDE], None, event="push", extra=("--semgrep-rules",))["jobs"]
        documentation = self.decide([GUIDE], settings("darkroom"))["jobs"]
        self.assertEqual({*everything, *documentation}, set(ci_changes.JOBS))

    def test_an_unknown_key_is_refused(self) -> None:
        typed = settings("runway").replace("web-also", "web-allso")
        for event in ("pull_request", "push"):
            with self.subTest(event=event):
                code, outputs, err = self.ask([MODULE], typed, event=event)
                self.assertEqual((code, outputs), (2, {}))
                self.assertIn("'web-allso'", err)
        self.assertEqual(self.ask([SETTINGS], settings("runway"), typed)[0], 2)

    def test_ci_changes_takes_the_callers_keys(self) -> None:
        self.assertEqual({*ci_changes.CALLERS_KEYS}, {*caller_settings.TABLES[ci_changes.TABLE]})
        plain = self.decide([MODULE], settings("runway"))
        for key in caller_settings.TABLES[ci_changes.TABLE]:
            with self.subTest(key=key):
                self.assertEqual(self.decide([MODULE], f'{settings("runway")}{key} = "x"\n'), plain)
                code, outputs, err = self.ask([MODULE], f'{settings("runway")}{key}s = "x"\n')
                self.assertEqual((code, outputs), (2, {}))
                self.assertIn(f"'{key}s'", err)

    def test_the_pull_request_that_corrects_a_bad_setting_runs_everything(self) -> None:
        self.assertEverything(self.decide([SETTINGS], settings("runway").replace("web-also", "web-allso"), settings("runway")))

    def test_a_setting_that_could_never_match_is_refused(self) -> None:
        for before, after, named in (('["frontend/"]', '"frontend/"', "web-only"), ('["frontend/"]', '[1]', "web-only"),
                                     ('["runway/static/"]', '[""]', "web-also"), ('["runway/static/"]', '["/runway/static/"]', "web-also"),
                                     ('["runway/static/"]', '["./runway/static/"]', "web-also"), ('["runway/static/"]', '["runway/static/*"]', "web-also"),
                                     ('["runway/static/"]', '["runway/../static/"]', "web-also"), ('["runway/static/"]', '[" runway/static/"]', "web-also"),
                                     ("web-affected-tests = true", 'web-affected-tests = "yes"', "web-affected-tests"),
                                     ("web-affected-tests = true", 'not-docs = ["doc/openapi.json"]', "not-docs")):
            with self.subTest(after=after):
                changed = settings("runway").replace(before, after)
                self.assertNotEqual(changed, settings("runway"))
                code, outputs, err = self.ask([GUIDE], changed)
                self.assertEqual((code, outputs), (2, {}))
                self.assertIn(named, err)

    def test_each_output_is_one_line_whatever_a_file_is_called(self) -> None:
        listing = "added\tfrontend/src/a\\nok=true\\tb\\\\c.ts\t\nadded\tfrontend/src/\u2028é.ts\t\n"
        outputs = self.decide(listing, settings("runway"))
        self.assertEqual(set(outputs), {"jobs", "web-tests", "sqlite", "postgres", "web"})
        self.assertEqual(outputs["web-tests"], ["src/a\nok=true\tb\\c.ts", "src/\u2028é.ts"])
        self.assertNotIn(".ts", self.printed)


class DocsTestsTest(Command):
    def test_a_module_is_listed_when_it_names_docs_or_a_markdown_file(self) -> None:
        root = temporary(self)
        write(root, "tests/test_reads_docs.py", 'PAGE = ROOT / "docs" / "runbook"\n')
        write(root, "tests/browser/test_reads_guide.py", 'GUIDE = "AGENTS.md"\n')
        write(root, "tests/test_plain.py", "X = 1\n")
        write(root, "tests/helper.py", 'PAGE = "docs/x.md"\n')
        code, outputs, err = self.fleet("docs-tests", "--root", str(root))
        self.assertEqual((code, outputs, err), (0, {}, ""))
        self.assertEqual(self.printed, "tests.browser.test_reads_guide tests.test_reads_docs\n")

    def test_no_module_is_an_error_and_not_an_empty_run(self) -> None:
        code, _, err = self.fleet("docs-tests", "--root", str(temporary(self)))
        self.assertEqual((code, self.printed), (1, ""))
        self.assertIn("docs-tests", err)


class VerdictTest(Command):
    def verdict(self, wanted: Any, results: dict[str, Any], changes: str = "success") -> tuple[int, Any, str]:
        needs = {"changes": {"result": changes, "outputs": {} if wanted is None else {"jobs": wanted if isinstance(wanted, str) else json.dumps(wanted)}},
                 **{name: {"result": result, "outputs": {}} for name, result in results.items()}}
        return self.say(json.dumps(needs))

    def say(self, needs: str | None) -> tuple[int, Any, str]:
        code, outputs, err = self.fleet("verdict", environment={} if needs is None else {"NEEDS": needs})
        self.assertEqual(set(outputs), {"ok"})
        self.assertEqual(code, 0 if outputs["ok"] is True else 1)
        self.assertEqual(outputs["ok"], err == "")
        return code, outputs["ok"], err

    def test_each_result_of_a_wanted_job(self) -> None:
        self.assertEqual(self.verdict(["generated", "lint"], {"generated": "success", "lint": "success"}), (0, True, ""))
        for result in ("failure", "cancelled", "skipped", "", "timed_out", None):
            with self.subTest(result=result):
                _, ok, err = self.verdict(["generated", "lint"], {"generated": "success", "lint": result})
                self.assertFalse(ok)
                self.assertEqual([line.split(":")[1].strip() for line in err.splitlines()], ["lint"])

    def test_an_unwanted_job_may_be_skipped_but_not_fail(self) -> None:
        for result, passes in (("skipped", True), ("success", True), ("failure", False), ("cancelled", False), (None, False)):
            with self.subTest(result=result):
                self.assertEqual(self.verdict(["generated"], {"generated": "success", "web": result})[1], passes)

    def test_a_failed_changes_job_is_never_ok(self) -> None:
        for result in ("failure", "cancelled", "skipped"):
            with self.subTest(result=result):
                self.assertFalse(self.verdict(["generated"], {"generated": "success"}, changes=result)[1])
        for wanted in (None, "", "[]", "all", '"generated"', '{"generated": 1}', "[1]", "null"):
            with self.subTest(wanted=wanted):
                self.assertFalse(self.verdict(wanted, {"generated": "success", "lint": "skipped"})[1])

    def test_every_problem_is_named_at_once(self) -> None:
        _, _, err = self.verdict(["generated", "lint", "web"], {"generated": "success", "lint": "failure", "web": "skipped", "coverage": "cancelled"})
        self.assertEqual([line.split(":")[1].strip() for line in err.splitlines()], ["lint", "web", "coverage"])

    def test_a_wanted_job_the_result_doesnt_wait_for_is_a_problem(self) -> None:
        _, ok, err = self.verdict(["generated", "postgres"], {"generated": "success"})
        self.assertFalse(ok)
        self.assertIn("postgres", err)

    def test_needs_that_cant_be_read_is_never_ok(self) -> None:
        for needs in (None, "", "{", "[]", "{}", '{"changes": "success"}', '{"changes": {"result": "success", "outputs": "none"}}',
                      '{"changes": {"result": "success", "outputs": {"jobs": "[\\"generated\\"]"}}, "generated": "success"}'):
            with self.subTest(needs=needs):
                self.assertFalse(self.say(needs)[1])

    def test_what_decide_wants_is_what_the_verdict_holds(self) -> None:
        files = self.folder / "changed"
        files.write_text("modified\tdocs/guide.md\t\n", encoding="utf-8")
        _, outputs, _ = self.fleet("decide", "--event", "pull_request", "--files", str(files), "--base", str(HERE / "runway"),
                                   "--head", str(HERE / "runway"), "--sqlite-shards", "1", "--postgres-shards", "3", "--web-shards", "1")
        skipped = dict.fromkeys(ci_changes.JOBS, "skipped")
        self.assertTrue(self.verdict(outputs["jobs"], {**skipped, "generated": "success"})[1])
        self.assertFalse(self.verdict(outputs["jobs"], skipped)[1])


if __name__ == "__main__":
    unittest.main()
