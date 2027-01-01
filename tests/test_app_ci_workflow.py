import ast
import datetime
import json
import os
import re
import subprocess
import tomllib
import unittest
from pathlib import Path
from typing import Any

from consumers import temporary, write

from fleet_tools import ci_changes, cli, config, self_check, shard_tests
from fleet_tools.checks.workflows import check_workflow

WORKFLOWS = cli.ROOT / ".github" / "workflows"
APP_CI = WORKFLOWS / "app-ci.yml"
SELF_TEST = WORKFLOWS / "self-test.yml"
SCRIPTS = cli.ROOT / ".github" / "scripts"
FIXTURE = cli.ROOT / "tests" / "fixtures" / "app-ci"
ADOPTING = cli.ROOT / "docs" / "adopting.md"
SEMGREP_SCRIPT = SCRIPTS / "security-semgrep.sh"
SETUP_PYTHON = "$/.github/actions/setup-python-poetry"
SETUP_NODE = "$/.github/actions/setup-node-app"
APT_PACKAGES = "$/.github/actions/apt-packages"
UNWANTED = ("changes", "codecov", "result")
WEB = ("web", "web-test", "web-coverage")
MEASURES = ("statements", "lines", "functions", "branches")
AFFECTED = "Only the tests the change can affect (Vitest)"
MERGE = "Merge the shards' reports and hold the coverage to the app's thresholds"
PACKS = ("p/python", "p/security-audit", "p/owasp-top-ten", "p/javascript")
FAKE_DOCKER = """#!/bin/sh
case "$1" in
  port) [ -n "$PORT" ] || exit 1; echo "127.0.0.1:$PORT" ;;
  exec) [ "$READY" = true ] ;;
  inspect) case "$3" in "{{.Created}}") cat "$CREATED/$4" ;; *) echo "${STATE:-running}" ;; esac ;;
  logs) echo "FATAL: the server's own log" ;;
  ps) ls "$CREATED" ;;
  *) printf '%s\\n' "--- $*" >> "$LOG" ;;
esac
"""
FAKE_SLEEP = "#!/bin/sh\nexit 0\n"
FAKE_POETRY = '#!/bin/sh\nprintf "%s\\n" "$*" >> "$LOG"\n'
FAKE_NPX = '#!/bin/sh\nprintf "[%s]\\n" "$@" > "$LOG"\n'
FAKE_SEMGREP = '#!/bin/sh\nprintf "%s\\n" "$@" > "$LOG"\n'
FAKE_PYTHON = """#!/bin/sh
printf '%s\\n' "$@" > "$LOG"
echo "JUNIT_DIR=$JUNIT_DIR JUNIT_SUITE=$JUNIT_SUITE TIMINGS_DIR=$TIMINGS_DIR" >> "$LOG"
for each in "$@"; do if [ "$each" = --coverage ]; then echo data > "$APP_ROOT/.coverage"; fi; done
"""
RUNWAY = {"PYTHON_VERSION": "3.14", "SQLITE_SHARDS": "1", "POSTGRES": "16", "POSTGRES_SHARDS": "3", "COVERAGE_FROM": "sqlite",
          "CODECOV": "true", "AUDIT_IGNORE": "CVE-2026-0001 pillow 13.0.0\n", "WEB_SHARDS": "1"}
WAYPOINT = {"PYTHON_VERSION": "3.14", "SQLITE_SHARDS": "0", "POSTGRES": "16", "POSTGRES_SHARDS": "6", "COVERAGE_FROM": "postgres",
            "CODECOV": "true", "WEB_SHARDS": "3"}
DARKROOM = {"PYTHON_VERSION": "3.15", "SQLITE_SHARDS": "4", "POSTGRES": "17", "POSTGRES_SHARDS": "6", "COVERAGE_FROM": "sqlite",
            "SPLIT_CLASSES_FROM": "50", "DATABASE_URL_VARIABLE": "TEST_DATABASE_URL",
            "POSTGRES_OPTIONS": "wal_level=minimal\nmax_wal_senders=0\ncheckpoint_timeout=1d\nmax_wal_size=4GB\nautovacuum=off\n",
            "SEMGREP_RULES": "darkroom darkroom_browser darkroom_init run.py with_secrets.py\n",
            "WEB_SHARDS": "1", "NODE_VERSION_FILE": "frontend/.nvmrc", "WEB_BROWSER": "chromium"}
Node = dict[str, Any]
Ran = subprocess.CompletedProcess[str]


def parsed(path: Path) -> Node:
    tree = self_check.parse(path.read_text(encoding="utf-8"))
    assert isinstance(tree, dict)
    return tree


def jobs() -> Node:
    found = parsed(APP_CI)["jobs"]
    assert isinstance(found, dict)
    return found


def call() -> Node:
    found = parsed(APP_CI)["on"]["workflow_call"]
    assert isinstance(found, dict)
    return found


def inputs() -> Node:
    found = call()["inputs"]
    assert isinstance(found, dict)
    return found


def steps(job: str) -> list[Node]:
    found = jobs()[job]["steps"]
    assert isinstance(found, list)
    return found


def step(job: str, name: str) -> Node:
    hits = [each for each in steps(job) if each.get("name") == name]
    assert len(hits) == 1, (job, name, hits)
    return hits[0]


def source(job: str) -> str:
    found = re.search(rf"^  {re.escape(job)}:\n((?:    .*\n|\n)+)", APP_CI.read_text(encoding="utf-8"), re.MULTILINE)
    assert found, job
    return found.group(1)


def script(job: str, name: str) -> str:
    found = re.search(rf"^      - name: {re.escape(name)}\n(?:        .*\n)*?        run: \|\n((?:          .*\n|\n)+)", source(job), re.MULTILINE)
    assert found, (job, name)
    return "".join(line[10:] or "\n" for line in found.group(1).splitlines(keepends=True))


def listed(value: str) -> list[str]:
    found = self_check.flow(value)
    assert isinstance(found, list)
    return [str(each) for each in found]


class Runner(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temporary(self)
        (self.root / ".fleet").symlink_to(cli.ROOT)
        (self.root / "bin").mkdir()
        self.log = self.root / "log"

    def fake(self, name: str, text: str) -> None:
        write(self.root, f"bin/{name}", text).chmod(0o755)

    def run_script(self, body: str, env: dict[str, str], folder: str = ".") -> Ran:
        given = {"PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(self.root), "LOG": str(self.log),
                 "GITHUB_OUTPUT": str(self.root / "output"), "GITHUB_STEP_SUMMARY": str(self.root / "summary")}
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", body], env={**given, **env}, cwd=self.root / folder,
                              capture_output=True, text=True, check=False)

    def outputs(self) -> dict[str, str]:
        text = (self.root / "output").read_text(encoding="utf-8")
        return dict(line.split("=", 1) for line in text.splitlines())

    def logged(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()


class InterfaceTest(unittest.TestCase):
    def test_the_inputs_and_their_defaults(self) -> None:
        self.assertEqual({name: (spec["type"], spec.get("required"), spec.get("default")) for name, spec in inputs().items()}, {
            "python-version": ("string", "true", None), "sqlite-shards": ("number", None, "0"), "postgres-shards": ("number", None, "0"),
            "postgres": ("string", None, ""), "postgres-options": ("string", None, ""),
            "database-url-variable": ("string", None, "DATABASE_URL"), "coverage-from": ("string", None, ""),
            "coverage-floor": ("boolean", None, "true"), "split-classes-from": ("number", None, "0"),
            "test-weights": ("string", None, "tools/test_weights.json"), "apt-packages": ("string", None, ""),
            "audit-ignore": ("string", None, ""), "semgrep-rules": ("string", None, ""), "web-shards": ("number", None, "0"),
            "node-version-file": ("string", None, ".nvmrc"), "web-browser": ("string", None, ""), "codecov": ("boolean", None, "false"),
            "timings": ("boolean", None, "false"), "working-directory": ("string", None, "."),
            "runs-on": ("string", None, '"ubuntu-latest"'), "fleet-ref": ("string", None, "")})

    def test_the_permissions_and_the_one_secret(self) -> None:
        self.assertEqual(parsed(APP_CI)["permissions"], "{}")
        for name, job in jobs().items():
            wanted = {"contents": "read"} | ({"pull-requests": "read"} if name == "changes" else {})
            self.assertEqual(job["permissions"], wanted, name)
        self.assertEqual({name: spec["required"] for name, spec in call()["secrets"].items()}, {"CODECOV_TOKEN": "false"})
        self.assertEqual([name for name in jobs() if "secrets." in source(name)], ["codecov"])
        self.assertEqual(set(re.findall(r"\$\{\{ secrets\.[^}]*\}\}", source("codecov"))), {"${{ secrets.CODECOV_TOKEN }}"})
        self.assertNotIn("inherit", APP_CI.read_text(encoding="utf-8"))

    def test_no_concurrency_group(self) -> None:
        self.assertNotIn("concurrency", parsed(APP_CI))
        for name, job in jobs().items():
            self.assertNotIn("concurrency", job, name)

    def test_the_one_output_is_the_verdict(self) -> None:
        self.assertEqual({name: spec["value"] for name, spec in call()["outputs"].items()}, {"ok": "${{ jobs.result.outputs.ok }}"})
        self.assertEqual(jobs()["result"]["outputs"], {"ok": "${{ steps.verdict.outputs.ok }}"})
        self.assertEqual(step("result", "Every job the change needs passed")["id"], "verdict")

    def test_it_follows_the_apps_conventions(self) -> None:
        problems = check_workflow(APP_CI.name, APP_CI.read_text(encoding="utf-8"))
        self.assertEqual([problem for problem in problems if "`runs-on: " not in problem], [])
        for name, job in jobs().items():
            self.assertEqual(job["runs-on"], "${{ fromJSON(inputs.runs-on) }}", name)

    def test_no_input_or_event_reaches_a_script_through_an_expression(self) -> None:
        for name in jobs():
            for each in steps(name):
                run = each.get("run")
                if isinstance(run, self_check.BlockScalar):
                    self.assertNotIn("${{", script(name, each["name"]), (name, each["name"]))
                elif run is not None:
                    self.assertNotIn("${{", run, (name, each.get("name")))


class JobsTest(unittest.TestCase):
    def test_every_job_but_three_is_in_the_wanted_list(self) -> None:
        self.assertEqual(set(jobs()) - set(UNWANTED), set(ci_changes.JOBS))

    def test_each_job_runs_when_the_change_needs_it(self) -> None:
        for name, job in jobs().items():
            if name in UNWANTED:
                continue
            wanted = f"contains(fromJSON(needs.changes.outputs.jobs || '[]'), '{name}')"
            if name == "coverage":
                self.assertIn(wanted, job["if"])
            elif name == "web-coverage":
                self.assertEqual((listed(job["needs"]), job["if"]), (["changes", "web-test"], wanted))
            else:
                self.assertEqual((job["needs"], job["if"]), ("changes", wanted), name)
        self.assertNotIn("if", jobs()["changes"])

    def test_no_job_is_gated_on_its_list_of_shards(self) -> None:
        for name, shards in (("sqlite", "sqlite"), ("postgres", "postgres"), ("web-test", "web")):
            strategy = jobs()[name]["strategy"]
            self.assertEqual(strategy["matrix"], {"shard": f"${{{{ fromJSON(needs.changes.outputs.{shards}) }}}}"})
            self.assertEqual(strategy["fail-fast"], "false")

    def test_the_result_needs_every_job_but_codecov(self) -> None:
        self.assertEqual(jobs()["result"]["if"], "always()")
        self.assertEqual(set(listed(jobs()["result"]["needs"])), set(jobs()) - {"codecov", "result"})

    def test_coverage_waits_for_both_databases_and_runs_when_one_isnt_used(self) -> None:
        job = jobs()["coverage"]
        self.assertEqual(listed(job["needs"]), ["changes", "sqlite", "postgres"])
        for part in ("!cancelled()", "!contains(needs.*.result, 'failure')", "!contains(needs.*.result, 'cancelled')"):
            self.assertIn(part, job["if"])

    def test_codecov_cant_hold_up_or_fail_a_release(self) -> None:
        job = jobs()["codecov"]
        self.assertEqual((job["continue-on-error"], job["timeout-minutes"]), ("true", "5"))
        self.assertIn("!cancelled()", job["if"])
        uploads = [each for each in steps("codecov") if each.get("uses", "").startswith("codecov/codecov-action@")]
        self.assertEqual([(each["with"]["flags"], each["with"].get("report_type")) for each in uploads],
                         [("backend", "test_results"), ("backend", None), ("frontend", "test_results"), ("frontend", None)])
        for each in uploads:
            self.assertEqual((each["timeout-minutes"], each["with"]["fail_ci_if_error"], each["with"]["disable_search"]), ("2", "false", "true"))

    def test_the_app_and_fleet_are_checked_out_apart(self) -> None:
        for name in jobs():
            paths = [each["with"].get("path") for each in steps(name) if each.get("uses", "").startswith("actions/checkout@")]
            expected = {"changes": ["base", "head", ".fleet"], "lint": ["app"], "codecov": [None], "result": [".fleet"],
                        **{web: ["app"] for web in WEB}}
            self.assertEqual(paths, expected.get(name, ["app", ".fleet"]), name)
            for each in steps(name):
                if each.get("uses") == SETUP_PYTHON:
                    self.assertEqual(each["with"], {"python-version": "${{ inputs.python-version }}",
                                                    "directory": "${{ needs.changes.outputs.directory }}"}, name)

    def test_the_settings_come_from_the_pull_requests_base(self) -> None:
        base, head = (each["with"] for each in steps("changes") if each.get("with", {}).get("path") in ("base", "head"))
        self.assertEqual(base["ref"], "${{ github.event.pull_request.base.sha || github.sha }}")
        self.assertNotIn("ref", head)
        for each in (base, head):
            self.assertEqual((each["sparse-checkout"], each["sparse-checkout-cone-mode"]), ("pyproject.toml", "false"))

    def test_the_changed_files_are_listed_as_fleet_reads_them(self) -> None:
        body = script("changes", "List the changed files")
        self.assertIn("gh api --paginate ", body)
        self.assertIn("""--jq '.[] | [.status, .filename, (.previous_filename // "")] | @tsv'""", body)

    def test_a_check_runs_after_another_failed(self) -> None:
        later = {"lint": ["Lint (ruff)", "Type-check (mypy)", "Check import boundaries (import-linter)"],
                 "generated": ["The API contract is up to date (make api-contract-check)", "No comments or docstrings (fleet no-comments)"],
                 "web": ["Lint (npm run lint)", "Build (npm run build)"]}
        for job, names in later.items():
            for name in names:
                self.assertEqual(step(job, name)["if"], "${{ !cancelled() && steps.setup.outcome == 'success' }}", (job, name))
        self.assertEqual([step("lint", name)["run"] for name in later["lint"]],
                         ["poetry run ruff check .", "poetry run mypy", "poetry run lint-imports"])

    def test_the_comments_are_read_by_the_apps_own_python(self) -> None:
        names = [each.get("name") for each in steps("generated")]
        self.assertLess(names.index("Set up Python and Poetry"), names.index("No comments or docstrings (fleet no-comments)"))
        with self.assertRaises(SyntaxError):
            ast.parse((FIXTURE / "tools" / "generated.py").read_text(encoding="utf-8"), feature_version=(3, 13))

    def test_the_packages_are_installed_where_the_tests_run(self) -> None:
        users = [name for name in jobs() if any(each.get("uses") == APT_PACKAGES for each in steps(name))]
        self.assertEqual(users, ["sqlite", "postgres", "docs-tests"])
        for name in users:
            self.assertEqual(step(name, "Install the system packages")["with"], {"packages": "${{ inputs.apt-packages }}", "recommends": "false"})
            self.assertIn("TMPDIR: /dev/shm", source(name))

    def test_no_two_jobs_save_an_artifact_of_one_name(self) -> None:
        saved = [(name, each["with"]["name"], each.get("if", "")) for name in jobs() for each in steps(name)
                 if each.get("uses", "").startswith("actions/upload-artifact@")]
        for name in {artifact for _, artifact, _ in saved}:
            hits = [(job, when) for job, artifact, when in saved if artifact == name]
            if len(hits) > 1:
                self.assertEqual([job for job, when in hits if f"inputs.coverage-from == '{job}'" in when], ["sqlite", "postgres"], name)


class InputsTest(Runner):
    def check(self, **env: str) -> Ran:
        (self.root / "output").unlink(missing_ok=True)
        given = {"PYTHON_VERSION": "3.14", "SQLITE_SHARDS": "0", "POSTGRES_SHARDS": "0", "POSTGRES": "", "POSTGRES_OPTIONS": "",
                 "DATABASE_URL_VARIABLE": "DATABASE_URL", "COVERAGE_FROM": "", "SPLIT_CLASSES_FROM": "0",
                 "TEST_WEIGHTS": "tools/test_weights.json", "AUDIT_IGNORE": "", "SEMGREP_RULES": "", "WEB_SHARDS": "0",
                 "NODE_VERSION_FILE": ".nvmrc", "WEB_BROWSER": "", "CODECOV": "false", "WORKING_DIRECTORY": "."}
        self.assertEqual(set(given), set(step("changes", "Check the inputs")["env"]))
        return self.run_script(script("changes", "Check the inputs"), {**given, **env})

    def test_the_apps_values_pass(self) -> None:
        for values in ({}, RUNWAY, WAYPOINT, DARKROOM, {"TEST_WEIGHTS": "", "SEMGREP_RULES": ". .github/scripts a-b/c_d.py"},
                       {"WEB_SHARDS": "2", "CODECOV": "true"}):
            with self.subTest(values=values):
                result = self.check(**values)
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
                self.assertEqual(self.outputs(), {"directory": "app"})

    def test_an_app_in_a_directory_of_its_repository(self) -> None:
        self.assertEqual(self.check(WORKING_DIRECTORY="tests/fixtures/app-ci").returncode, 0)
        self.assertEqual(self.outputs(), {"directory": "app/tests/fixtures/app-ci"})

    def test_a_bad_input_is_refused(self) -> None:
        on_postgres = {"POSTGRES_SHARDS": "2", "POSTGRES": "16"}
        for name, values in (
            ("python-version", {"PYTHON_VERSION": "3"}), ("python-version", {"PYTHON_VERSION": "3.14; x"}), ("python-version", {"PYTHON_VERSION": ""}),
            ("sqlite-shards", {"SQLITE_SHARDS": "1.5"}), ("sqlite-shards", {"SQLITE_SHARDS": "-1"}), ("sqlite-shards", {"SQLITE_SHARDS": "100"}),
            ("postgres-shards", {"POSTGRES_SHARDS": "x"}), ("split-classes-from", {"SPLIT_CLASSES_FROM": "-1"}),
            ("postgres-shards needs postgres", {"POSTGRES_SHARDS": "2"}),
            ("postgres-shards needs postgres", {"POSTGRES_SHARDS": "2", "POSTGRES": "16 --privileged"}),
            ("postgres-shards needs postgres", {"POSTGRES_SHARDS": "2", "POSTGRES": "-v"}),
            ("postgres and postgres-options need postgres-shards", {"POSTGRES": "16"}),
            ("postgres and postgres-options need postgres-shards", {"POSTGRES_OPTIONS": "fsync=on"}),
            ("postgres-options, line 1,", {**on_postgres, "POSTGRES_OPTIONS": "-c x=y"}),
            ("postgres-options, line 2,", {**on_postgres, "POSTGRES_OPTIONS": "wal_level=minimal\nx=a b"}),
            ("postgres-options, line 3,", {**on_postgres, "POSTGRES_OPTIONS": "a=b\n\narchive_command=$(x)\n"}),
            ("database-url-variable", {"DATABASE_URL_VARIABLE": "A=B"}), ("database-url-variable", {"DATABASE_URL_VARIABLE": ""}),
            ("coverage-from must be", {"COVERAGE_FROM": "mysql"}), ("coverage-from is sqlite", {"COVERAGE_FROM": "sqlite"}),
            ("coverage-from is postgres", {"COVERAGE_FROM": "postgres"}), ("codecov needs coverage-from", {"CODECOV": "true"}),
            ("test-weights", {"TEST_WEIGHTS": "../weights.json"}), ("test-weights", {"TEST_WEIGHTS": "/weights.json"}),
            ("test-weights", {"TEST_WEIGHTS": "--root"}),
            ("audit-ignore, line 1,", {"AUDIT_IGNORE": "CVE-2026-0001 pillow"}), ("audit-ignore, line 1,", {"AUDIT_IGNORE": "CVE-2026-0001 Pillow 13.0.0"}),
            ("audit-ignore, line 2,", {"AUDIT_IGNORE": "CVE-2026-0001 pillow 13.0.0\n--fix x 1"}),
            ("audit-ignore, line 1,", {"AUDIT_IGNORE": "CVE-2026-0001 pillow 13.0.0 more"}),
            ("semgrep-rules", {"SEMGREP_RULES": "app --config=p/ci"}), ("semgrep-rules", {"SEMGREP_RULES": "../x"}),
            ("semgrep-rules", {"SEMGREP_RULES": "/etc"}), ("semgrep-rules must be on one line", {"SEMGREP_RULES": "app\nrun.py\n"}),
            ("web-shards", {"WEB_SHARDS": "-1"}), ("web-shards", {"WEB_SHARDS": "1.5"}), ("web-shards", {"WEB_SHARDS": "100"}),
            ("node-version-file", {"NODE_VERSION_FILE": "../.nvmrc"}), ("node-version-file", {"NODE_VERSION_FILE": ""}),
            ("web-browser must be", {"WEB_SHARDS": "1", "WEB_BROWSER": "chrome"}),
            ("web-browser must be", {"WEB_SHARDS": "1", "WEB_BROWSER": "chromium --force"}),
            ("web-browser needs web-shards", {"WEB_BROWSER": "chromium"}),
            ("working-directory", {"WORKING_DIRECTORY": "a/../.."}), ("working-directory", {"WORKING_DIRECTORY": "./a"}),
            ("working-directory", {"WORKING_DIRECTORY": ""}),
        ):
            with self.subTest(values=values):
                result = self.check(**values)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertTrue(result.stdout.startswith(f"::error::{name}"), result.stdout)
                self.assertEqual(result.stdout.count("\n"), 1)
                self.assertFalse((self.root / "output").exists())


class DecideTest(Runner):
    def decide(self, event: str, rows: str, settings: str = "[tool.fleet.ci]\ndocs-tests = true\n", **env: str) -> dict[str, Any]:
        write(self.root, "changed.tsv", rows)
        for side in ("base", "head"):
            write(self.root, f"{side}/app/pyproject.toml", settings)
        given = {"EVENT": event, "FILES": str(self.root / "changed.tsv"), "DIR": "app", "SQLITE_SHARDS": "1", "POSTGRES_SHARDS": "2",
                 "WEB_SHARDS": "0", "SEMGREP_RULES": ""}
        self.assertEqual(set(given), set(step("changes", "Which jobs the change needs")["env"]))
        result = self.run_script(script("changes", "Which jobs the change needs"), {**given, **env})
        self.assertEqual(result.returncode, 0, result.stderr)
        found = {name: json.loads(value) for name, value in self.outputs().items()}
        (self.root / "output").unlink()
        return found

    def test_a_push_runs_every_job_there_is(self) -> None:
        found = self.decide("push", "", SEMGREP_RULES="fixture")
        self.assertEqual(found["jobs"], ["generated", "semgrep-rules", "lint", "sqlite", "postgres", "coverage"])
        self.assertEqual((found["sqlite"], found["postgres"]), ([1], [1, 2]))

    def test_an_app_with_web_shards_gets_the_web_jobs(self) -> None:
        found = self.decide("push", "", WEB_SHARDS="3")
        self.assertEqual(found["jobs"], ["generated", "lint", "sqlite", "postgres", "coverage", *WEB])
        self.assertEqual((found["web"], found["web-tests"]), ([1, 2, 3], "all"))

    def test_a_small_change_runs_only_the_tests_it_can_affect(self) -> None:
        settings = '[tool.fleet.ci]\nweb-only = ["frontend/"]\nweb-affected-tests = true\n'
        found = self.decide("pull_request", "modified\tfrontend/src/a b.ts\t\n", settings, WEB_SHARDS="3")
        self.assertEqual((found["jobs"], found["web-tests"]), (["generated", "web"], ["src/a b.ts"]))

    def test_a_documentation_change_runs_the_tests_that_read_it(self) -> None:
        self.assertEqual(self.decide("pull_request", "modified\tdocs/guide.md\t\n")["jobs"], ["generated", "docs-tests"])

    def test_the_outputs_are_the_ones_the_jobs_read(self) -> None:
        self.assertEqual(jobs()["changes"]["outputs"], {
            "directory": "${{ steps.inputs.outputs.directory }}",
            **{name: f"${{{{ steps.decide.outputs.{name} }}}}" for name in ("jobs", "sqlite", "postgres", "web", "web-tests")}})
        self.assertEqual({"jobs", "sqlite", "postgres", "web", "web-tests"}, set(self.decide("push", "")))

    def test_the_verdict_fails_the_run_and_says_so(self) -> None:
        good = {"changes": {"result": "success", "outputs": {"jobs": '["generated", "sqlite"]'}}, "generated": {"result": "success"},
                "sqlite": {"result": "success"}, "postgres": {"result": "skipped"}}
        for sqlite, code, ok in (("success", 0, "true"), ("failure", 1, "false"), ("cancelled", 1, "false"), ("skipped", 1, "false")):
            with self.subTest(sqlite=sqlite):
                needs = json.dumps({**good, "sqlite": {"result": sqlite}}, indent=2)
                result = self.run_script(script("result", "Every job the change needs passed"), {"NEEDS": needs})
                self.assertEqual((result.returncode, self.outputs()), (code, {"ok": ok}), result.stderr)
                (self.root / "output").unlink()


class AuditTest(Runner):
    def audit(self, locked: str) -> tuple[Ran, list[str]]:
        self.fake("poetry", FAKE_POETRY)
        self.log.unlink(missing_ok=True)
        write(self.root, "poetry.lock", f'[[package]]\nname = "pillow-heif"\nversion = "13.0.0"\n\n[[package]]\nname = "pillow"\nversion = "{locked}"\n')
        result = self.run_script(script("lint", "Check dependencies for known vulnerabilities (pip-audit)"),
                                 {"AUDIT_IGNORE": "CVE-2026-0001 pillow 13.0.0\n\n"})
        return result, self.logged()

    def test_an_audit_exception_ends_with_its_version(self) -> None:
        result, asked = self.audit("13.0.0")
        self.assertEqual((result.returncode, result.stdout, asked), (0, "", ["run pip-audit --ignore-vuln CVE-2026-0001"]), result.stderr)
        for locked in ("13.0.1", "13.0.0.1", "1300"):
            with self.subTest(locked=locked):
                result, asked = self.audit(locked)
                self.assertEqual((result.returncode, asked), (0, ["run pip-audit"]), result.stderr)
                self.assertEqual(result.stdout, "::notice::The exception for CVE-2026-0001 has ended: poetry.lock doesn't have pillow 13.0.0 any more. "
                                                "Remove its line from audit-ignore.\n")


class PostgresTest(Runner):
    def setUp(self) -> None:
        super().setUp()
        self.fake("docker", FAKE_DOCKER)
        self.fake("sleep", FAKE_SLEEP)
        self.created = self.root / "created"
        self.created.mkdir()

    def wait(self, log: str = "", **env: str) -> Ran:
        write(self.root, "postgres-start.log", log)
        return self.run_script(script("postgres", "Wait for Postgres"), {"PG_NAME": "test-pg", **env})

    def test_postgres_that_never_starts_fails_with_its_log(self) -> None:
        for log, env in (("docker: Error response from daemon: no such image\n", {}), ("", {"STATE": "exited"}), ("", {}), ("", {"PORT": "49153"})):
            with self.subTest(log=log, env=env):
                result = self.wait(log, **env)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, f"{log}FATAL: the server's own log\n::error::Postgres didn't start, never published its port or "
                                                "never became ready. Its log is above.\n")
                self.assertFalse((self.root / "output").exists())

    def test_the_url_names_the_port_docker_picked(self) -> None:
        result = self.wait(PORT="49153", READY="true")
        self.assertEqual((result.returncode, self.outputs()), (0, {"url": "postgresql://fleet:fleet@127.0.0.1:49153/fleet"}), result.stderr)
        run = step("postgres", "Run this shard's tests")
        self.assertEqual((run["env"]["VARIABLE"], run["env"]["URL"]), ("${{ inputs.database-url-variable }}", "${{ steps.postgres.outputs.url }}"))
        self.assertEqual(script("postgres", "Run this shard's tests").splitlines(), ['export "$VARIABLE=$URL"', ".fleet/.github/scripts/app-ci-shard.sh"])

    def start(self, options: str = "") -> list[str]:
        result = self.run_script(script("postgres", "Start Postgres in the background") + "\nwait\n",
                                 {"PG_NAME": "test-pg", "POSTGRES": "17", "POSTGRES_OPTIONS": options, "CREATED": str(self.created)})
        self.assertEqual(result.returncode, 0, result.stderr)
        return [*self.logged(), *(self.root / "postgres-start.log").read_text(encoding="utf-8").splitlines()]

    def test_the_apps_settings_come_last_where_they_win(self) -> None:
        (started,) = self.start("shared_buffers=1GB\n\nautovacuum=off\n")
        command, _, given = started.partition("mirror.gcr.io/library/postgres:17 ")
        settings = given.split(" -c ")
        self.assertEqual((settings[0], settings[-2:]), ("-c fsync=off", ["shared_buffers=1GB", "autovacuum=off"]))
        self.assertIn("shared_buffers=512MB", settings[:-2])
        for part in ("--name test-pg --label fleet-test-pg", "-e PGDATA=/var/lib/postgresql/pgdata --tmpfs /var/lib/postgresql ", "-p 127.0.0.1::5432"):
            self.assertIn(part, command)

    def test_only_a_server_left_for_an_hour_is_removed(self) -> None:
        now = datetime.datetime.now(datetime.UTC)
        for name, minutes in (("left-behind", 61), ("still-in-use", 30)):
            write(self.created, name, (now - datetime.timedelta(minutes=minutes)).isoformat() + "\n")
        self.assertEqual([line for line in self.start() if line.startswith("--- rm")], ["--- rm -fv left-behind"])
        self.assertLess(int(jobs()["postgres"]["timeout-minutes"]), 60)

    def test_it_is_stopped_whatever_happened(self) -> None:
        self.assertEqual(steps("postgres")[-1], {"name": "Stop Postgres", "if": "always()", "run": 'docker rm -fv "$PG_NAME" || true'})


class ShardTest(Runner):
    def shard(self, **env: str) -> list[str]:
        app = self.root / "app"
        write(app, ".venv/bin/python3", FAKE_PYTHON).chmod(0o755)
        given = {"APP": "app", "APP_ROOT": str(app), "SHARD": "2", "SHARDS": "3", "SPLIT_FROM": "50", "WEIGHTS": "tools/test_weights.json",
                 "MEASURE": "false", "TIMINGS": "false", "OUT": str(self.root / "out"), "GITHUB_REPOSITORY": "Someone/An-App"}
        result = self.run_script(".fleet/.github/scripts/app-ci-shard.sh", {**given, **env})
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.logged()

    def expected(self, *more: str, weights: bool = True) -> list[str]:
        out = self.root / "out"
        return ["-E", "-s", "-m", "fleet_tools.cli", "shard-tests", "run", "2", "3", "--root", str(self.root / "app"), "--split-from", "50",
                "--ids-dir", f"{out}/ids", *(["--weights", "tools/test_weights.json"] if weights else []), "--", "-t", ".", "-s", "tests",
                "--level", "class", "-j", str(shard_tests.jobs(shard_tests.cpus())), *more]

    def test_it_runs_the_shard_under_the_apps_own_python(self) -> None:
        self.assertEqual(self.shard(), [*self.expected(), "JUNIT_DIR= JUNIT_SUITE= TIMINGS_DIR="])
        self.assertEqual(self.shard(WEIGHTS=""), [*self.expected(weights=False), "JUNIT_DIR= JUNIT_SUITE= TIMINGS_DIR="])

    def test_it_measures_coverage_and_results_where_asked(self) -> None:
        out = self.root / "out"
        self.assertEqual(self.shard(MEASURE="true"), [
            *self.expected("--coverage", "--coverage-rcfile", "pyproject.toml", "--result", "fleet_tools.test_results.JUnitResult"),
            f"JUNIT_DIR={out}/junit JUNIT_SUITE=an-app TIMINGS_DIR="])
        self.assertEqual((out / "coverage" / "shard-2").read_text(encoding="utf-8"), "data\n")

    def test_timings_replace_the_coverage(self) -> None:
        out = self.root / "out"
        for measure in ("true", "false"):
            self.assertEqual(self.shard(MEASURE=measure, TIMINGS="true"), [
                *self.expected("--result", "fleet_tools.test_results.TimingResult"), f"JUNIT_DIR= JUNIT_SUITE= TIMINGS_DIR={out}/timings"])
        self.assertFalse((out / "coverage").exists())

    def test_each_database_passes_the_script_its_own_shards(self) -> None:
        for kind in ("sqlite", "postgres"):
            env = step(kind, "Run this shard's tests")["env"]
            self.assertEqual((env["SHARD"], env["SHARDS"], env["MEASURE"]),
                             ("${{ matrix.shard }}", f"${{{{ inputs.{kind}-shards }}}}", f"${{{{ inputs.coverage-from == '{kind}' }}}}"))


class CoverageTest(Runner):
    def prove(self, sqlite: str, postgres: str) -> Ran:
        return self.run_script(script("coverage", "Check that each database's shards chose every test exactly once"),
                               {"IDS": str(self.root / "ids"), "SQLITE_SHARDS": sqlite, "POSTGRES_SHARDS": postgres})

    def test_each_databases_shards_are_proved(self) -> None:
        for kind, index, total, selected in (("sqlite", 1, 1, ["a", "b"]), ("postgres", 1, 2, ["a"]), ("postgres", 2, 2, ["b"])):
            shard_tests.write_shard_ids(self.root / "ids" / kind, index, total, ["a", "b"], selected)
        self.assertEqual(self.prove("1", "2").returncode, 0)
        self.assertEqual(self.prove("0", "2").returncode, 0)
        for sqlite, postgres in (("2", "2"), ("1", "3"), ("1", "1")):
            with self.subTest(sqlite=sqlite, postgres=postgres):
                self.assertEqual(self.prove(sqlite, postgres).returncode, 1)
        (self.root / "ids" / "sqlite" / "shard-1.json").unlink()
        result = self.prove("1", "2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("postgres, 2 shard(s):\nevery shard found the same tests", result.stdout)

    def test_the_weights_come_from_postgres_where_there_are_both(self) -> None:
        def timed(kind: str, seconds: float) -> None:
            tests = [{"module": "tests.test_a", "class": "ATest", "test": "test_one", "seconds": seconds, "phases": {}}]
            write(self.root, f"timings/{kind}/a.json", json.dumps({"tests": tests, "phases": {}, "ended": 0}))

        weights = self.root / "weights.json"
        env = {"TIMINGS": str(self.root / "timings"), "WEIGHTS": str(weights)}
        for kind, seconds in (("sqlite", 1.5), ("postgres", 4.0)):
            timed(kind, seconds)
            result = self.run_script(script("coverage", "Where the time goes"), env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(weights.read_text(encoding="utf-8")), {"tests.test_a.ATest": seconds})
        self.assertIn("### The tests on postgres\n\n```\n1 tests, 4.0s", (self.root / "summary").read_text(encoding="utf-8"))

    def test_a_run_with_no_timings_fails(self) -> None:
        (self.root / "timings").mkdir()
        result = self.run_script(script("coverage", "Where the time goes"), {"TIMINGS": str(self.root / "timings"), "WEIGHTS": str(self.root / "w.json")})
        self.assertEqual(result.returncode, 1)

    def test_the_floor_is_on_unless_the_app_has_none(self) -> None:
        self.assertEqual(step("coverage", "Check the coverage floors")["if"], "inputs.coverage-from != '' && inputs.coverage-floor && !inputs.timings")
        write(self.root, "coverage.json", json.dumps({"totals": {"percent_covered": 50.0}, "files": {}}))
        for settings, code in (("[tool.fleet.coverage]\noverall = 40\n", 0), ("[tool.fleet.coverage]\noverall = 60\n", 1), ("[tool.fleet]\n", 2)):
            with self.subTest(settings=settings):
                write(self.root, "app/pyproject.toml", settings)
                self.assertEqual(self.run_script(script("coverage", "Check the coverage floors"), {"APP": "app"}).returncode, code)


class WebTest(Runner):
    def test_the_web_app_is_set_up_the_same_in_each_job(self) -> None:
        for name in WEB:
            self.assertEqual(jobs()[name]["defaults"]["run"], {"shell": "bash", "working-directory": "${{ needs.changes.outputs.directory }}/frontend"})
            (setup,) = [each["with"] for each in steps(name) if each.get("uses") == SETUP_NODE]
            self.assertEqual({key: value for key, value in setup.items() if key != "browser"}, {
                "directory": "${{ needs.changes.outputs.directory }}/frontend",
                "node-version-file": "${{ needs.changes.outputs.directory }}/${{ inputs.node-version-file }}"}, name)

    def test_the_browser_is_installed_where_vitest_runs(self) -> None:
        found = {name: each["with"].get("browser") for name in WEB for each in steps(name) if each.get("uses") == SETUP_NODE}
        self.assertEqual(found, {"web": "${{ needs.changes.outputs.web-tests != '\"all\"' && inputs.web-browser || '' }}",
                                 "web-test": "${{ inputs.web-browser }}", "web-coverage": None})

    def test_the_apps_own_scripts_check_and_build_it(self) -> None:
        self.assertEqual([each["run"] for each in steps("web") if str(each.get("run", "")).startswith("npm ")],
                         ["npm run check", "npm run lint", "npm run build"])

    def test_only_the_shards_drop_the_thresholds(self) -> None:
        for measure in MEASURES:
            self.assertEqual([name for name in jobs() if f"--coverage.thresholds.{measure}=0" in source(name)], ["web-test"], measure)
        self.assertEqual(APP_CI.read_text(encoding="utf-8").count("--coverage.thresholds."), len(MEASURES))

    def affected(self, paths: str) -> Ran:
        self.fake("npx", FAKE_NPX)
        self.log.unlink(missing_ok=True)
        return self.run_script(script("web", AFFECTED), {"CHANGED": paths})

    def test_a_changed_path_is_never_an_option(self) -> None:
        related = ["[vitest]", "[related]", "[--run]", "[--passWithNoTests]"]
        for paths in (["src/a b.ts"], ["src/a.ts", "src/$(x)/*.svelte", "src/--b\n.ts"]):
            with self.subTest(paths=paths):
                result = self.affected(json.dumps(paths))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("\n".join(self.logged()), "\n".join([*related, *(f"[{path}]" for path in paths)]))
        for refused in ('["--config=x"]', '["src/a.ts", "vite.config.ts"]', '[""]', '"all"', "", "{", "[1]"):
            with self.subTest(refused=refused):
                self.assertNotEqual(self.affected(refused).returncode, 0)
                self.assertFalse(self.log.exists())

    def test_no_changed_path_is_no_test(self) -> None:
        result = self.affected("[]")
        self.assertEqual((result.returncode, result.stdout), (0, "No file under frontend/src/ changed, so no test can be affected.\n"), result.stderr)
        self.assertFalse(self.log.exists())

    def test_the_affected_tests_run_when_not_all_do(self) -> None:
        found = step("web", AFFECTED)
        self.assertEqual(found["if"], "${{ !cancelled() && steps.setup.outcome == 'success' && needs.changes.outputs.web-tests != '\"all\"' }}")
        self.assertEqual(found["env"], {"CHANGED": "${{ needs.changes.outputs.web-tests }}"})

    def test_a_shard_prints_its_failures_and_keeps_its_reports(self) -> None:
        self.fake("npx", FAKE_NPX)
        found = step("web-test", "Run this shard's tests, measuring coverage")
        self.assertEqual((found["env"]["SHARD"], found["env"]["SHARDS"]), ("${{ matrix.shard }}", "${{ inputs.web-shards }}"))
        result = self.run_script(script("web-test", found["name"]), {"SHARD": "2", "SHARDS": "3", "OUT": "out"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.logged(), [f"[{part}]" for part in (
            "vitest", "run", "--coverage", "--shard=2/3", "--reporter=default", "--reporter=blob", "--outputFile.blob=out/blob/blob-2.json",
            "--reporter=junit", "--outputFile.junit=out/junit/shard-2.xml", *(f"--coverage.thresholds.{measure}=0" for measure in MEASURES))])

    def test_every_shards_report_is_merged_or_the_job_fails(self) -> None:
        self.fake("npx", FAKE_NPX)
        blobs = self.root / "blobs"
        env = {"BLOBS": str(blobs), "SHARDS": "2"}
        for missing in (1, 2):
            with self.subTest(missing=missing):
                (blobs / f"blob-{missing}.json").unlink(missing_ok=True)
                write(blobs, f"blob-{3 - missing}.json", "[]")
                result = self.run_script(script("web-coverage", MERGE), env)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stdout.startswith(f"::error::Shard {missing} of 2 "), result.stdout)
                self.assertFalse(self.log.exists())
        write(blobs, "blob-2.json", "[]")
        self.assertEqual(self.run_script(script("web-coverage", MERGE), env).returncode, 0)
        self.assertEqual(self.logged(), ["[vitest]", "[run]", f"[--merge-reports={blobs}]", "[--coverage]"])


class CodecovTest(unittest.TestCase):
    def test_a_report_is_sent_only_where_there_is_one(self) -> None:
        backend = "contains(fromJSON(needs.changes.outputs.jobs || '[]'), inputs.coverage-from)"
        web = "contains(fromJSON(needs.changes.outputs.jobs || '[]'), 'web-coverage')"
        self.assertEqual(jobs()["codecov"]["if"], f"${{{{ !cancelled() && inputs.codecov && !inputs.timings && ({backend} || {web}) }}}}")
        self.assertEqual({each["name"]: each["if"] for each in steps("codecov") if "name" in each}, {
            "Fetch the shards' test results": backend, "Upload the test results": backend,
            **dict.fromkeys(("Fetch the combined coverage report", "Upload the coverage"),
                            "${{ !cancelled() && inputs.coverage-from != '' && needs.coverage.result == 'success' }}"),
            **dict.fromkeys(("Fetch the web shards' test results", "Upload the web app's test results"), f"${{{{ !cancelled() && {web} }}}}"),
            **dict.fromkeys(("Fetch the web app's coverage report", "Upload the web app's coverage"),
                            "${{ !cancelled() && needs.web-coverage.result == 'success' }}")})

    def test_no_report_is_saved_that_no_test_measured(self) -> None:
        self.assertEqual(step("coverage", "Save the report for Codecov")["if"], "inputs.codecov && inputs.coverage-from != '' && !inputs.timings")
        self.assertEqual(step("web-coverage", "Save the report for Codecov")["if"], "inputs.codecov && !inputs.timings")

    def test_each_report_is_fetched_by_the_name_it_was_saved_under(self) -> None:
        saved = {each["with"]["name"].replace("${{ matrix.shard }}", "*") for name in jobs() for each in steps(name)
                 if each.get("uses", "").startswith("actions/upload-artifact@")}
        for name in jobs():
            for each in steps(name):
                if each.get("uses", "").startswith("actions/download-artifact@"):
                    self.assertIn(each["with"].get("pattern", each["with"].get("name")), saved, (name, each["name"]))


class DocsTestsTest(Runner):
    def test_only_the_modules_that_read_documentation_run(self) -> None:
        app = self.root / "app"
        write(app, "tests/test_guide.py", "GUIDE = 'docs/guide.md'\n")
        write(app, "tests/test_store.py", "STORE = 1\n")
        write(app, ".venv/bin/python3", FAKE_PYTHON).chmod(0o755)
        body = script("docs-tests", "The tests that read documentation")
        self.assertEqual(self.run_script(body, {"APP": "app"}).returncode, 0)
        self.assertEqual(self.logged()[:-1], ["-m", "unittest", "tests.test_guide"])
        (app / "tests" / "test_guide.py").unlink()
        self.assertEqual(self.run_script(body, {"APP": "app"}).returncode, 1)


class SemgrepTest(Runner):
    def scan(self, rules: bool = True, **env: str) -> tuple[Ran, list[str]]:
        self.fake("semgrep", FAKE_SEMGREP)
        self.log.unlink(missing_ok=True)
        app = self.root / "app"
        app.mkdir(exist_ok=True)
        if rules:
            write(app, ".semgrep/app.yml", "rules: []\n")
        result = self.run_script(str(SEMGREP_SCRIPT), {"SEMGREP": "semgrep", "SARIF_UPLOAD": "false", "ROOT": "app", **env})
        return result, self.logged() if self.log.exists() else []

    def test_the_apps_own_rules_block(self) -> None:
        options = ["scan", "--metrics=off", "--disable-version-check", "--project-root", ".", "--error"]
        packs = [part for pack in PACKS for part in ("--config", pack)]
        result, asked = self.scan(REGISTRY_PACKS="false", SEMGREP_PATHS="app run.py")
        self.assertEqual((result.returncode, asked), (0, [*options, "--config", ".semgrep/app.yml", "app", "run.py"]), result.stderr)
        self.assertEqual(self.scan()[1], [*options, *packs, "--config", ".semgrep/app.yml", "."])

    def test_no_rule_file_is_no_scan(self) -> None:
        result, asked = self.scan(rules=False, REGISTRY_PACKS="false")
        self.assertEqual((result.returncode, asked), (1, []))
        self.assertTrue(result.stdout.startswith("::error::No rule to scan with"), result.stdout)
        result, asked = self.scan(rules=False)
        self.assertEqual((result.returncode, len(asked)), (0, 15))

    def test_the_job_scans_with_the_apps_rules_only_and_fails_on_a_finding(self) -> None:
        env = step("semgrep-rules", "The app's own Semgrep rules")["env"]
        security = next(each for each in parsed(WORKFLOWS / "security.yml")["jobs"]["semgrep"]["steps"] if each.get("name") == "Semgrep")["env"]
        self.assertEqual(env, {"ROOT": "${{ needs.changes.outputs.directory }}", "SEMGREP_PATHS": "${{ inputs.semgrep-rules }}",
                               "SARIF_UPLOAD": "false", "REGISTRY_PACKS": "false", "SEMGREP": security["SEMGREP"]})
        self.assertNotIn("REGISTRY_PACKS", security)


class SelfTestTest(unittest.TestCase):
    def test_it_runs_the_fixture_on_both_databases(self) -> None:
        found = parsed(SELF_TEST)["jobs"]["app-ci"]
        self.assertEqual(found["uses"], "./.github/workflows/app-ci.yml")
        self.assertEqual(found["permissions"], {"contents": "read", "pull-requests": "read"})
        self.assertNotIn("secrets", found)
        given = {name: value for name, value in found["with"].items() if not isinstance(value, self_check.BlockScalar)}
        self.assertEqual(given, {
            "fleet-ref": "${{ github.sha }}", "working-directory": "tests/fixtures/app-ci", "python-version": "3.14", "sqlite-shards": "1",
            "postgres": "16", "postgres-shards": "2", "database-url-variable": "TEST_DATABASE_URL", "coverage-from": "sqlite",
            "split-classes-from": "50", "semgrep-rules": "fixture", "apt-packages": "hello", "web-shards": "2"})
        self.assertEqual(set(found["with"]) - set(given), {"postgres-options", "audit-ignore"})

    def test_the_run_fails_unless_ok_is_true(self) -> None:
        job = parsed(SELF_TEST)["jobs"]["app-ci-ok"]
        self.assertEqual((job["needs"], job["if"]), ("[app-ci]", "always()"))
        (only,) = job["steps"]
        self.assertEqual(only["env"], {"OK": "${{ needs.app-ci.outputs.ok }}"})
        for value, code in (("true", 0), ("false", 1), ("", 1)):
            done = subprocess.run(["bash", "-eo", "pipefail", "-c", only["run"]], env={"OK": value}, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, code, value)

    def test_the_fixture_has_what_the_jobs_need(self) -> None:
        settings = tomllib.loads((FIXTURE / "pyproject.toml").read_text(encoding="utf-8"))["tool"]
        self.assertTrue(ci_changes.settings(config.load(FIXTURE)).docs_tests)
        self.assertEqual(set(settings["fleet"]), {"ci", "coverage", "no-comments"})
        self.assertEqual(ci_changes.docs_tests(FIXTURE), ["tests.test_docs"])
        self.assertLessEqual({"check", "lint", "build"}, set(json.loads((FIXTURE / "frontend" / "package.json").read_text(encoding="utf-8"))["scripts"]))
        self.assertGreaterEqual(len(list((FIXTURE / "frontend" / "src").glob("*.test.ts"))), 2)
        updates = [(each["package-ecosystem"], each.get("directory")) for each in parsed(cli.ROOT / ".github" / "dependabot.yml")["updates"]]
        self.assertLessEqual({("pip", "/tests/fixtures/app-ci"), ("npm", "/tests/fixtures/app-ci/frontend")}, set(updates))


class DocsTest(unittest.TestCase):
    def section(self) -> str:
        return ADOPTING.read_text(encoding="utf-8").split("## App checks\n")[1].split("\n## ")[0]

    def test_every_input_is_in_the_table(self) -> None:
        table = self.section().split("| Input |")[1].split("\n\n")[0]
        self.assertEqual(re.findall(r"`([a-z-]+)`", " ".join(line.split("|")[1] for line in table.splitlines()[2:])), list(inputs()))

    def test_every_job_is_in_the_table(self) -> None:
        table = self.section().split("| Job |")[1].split("\n\n")[0]
        self.assertEqual(re.findall(r"`([a-z-]+)`", " ".join(line.split("|")[1] for line in table.splitlines()[2:])), list(jobs()))

    def test_the_caller_grants_what_the_jobs_take_and_publishes_on_ok(self) -> None:
        caller = self_check.parse(self.section().split("```yaml\n")[1].split("```")[0])
        assert isinstance(caller, dict)
        found: Any = caller["jobs"]
        self.assertEqual(found["ci"]["permissions"], {"contents": "read", "pull-requests": "read"})
        self.assertEqual(found["ci"]["secrets"], {"CODECOV_TOKEN": "${{ secrets.CODECOV_TOKEN }}"})
        self.assertLessEqual(set(found["ci"]["with"]), set(inputs()))
        self.assertIn("needs.ci.outputs.ok == 'true'", found["publish"]["if"])
        self.assertIn("!cancelled()", found["publish"]["if"])


if __name__ == "__main__":
    unittest.main()
