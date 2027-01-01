import contextlib
import io
import os
import re
import shutil
import subprocess
import unittest
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest import mock

from consumers import (
    FIXTURES,
    RUNWAY,
    WAYPOINT,
    commit,
    copy,
    git,
    shadow_the_standard_library,
    state,
    temporary,
    write,
)
from test_checks_workflows import ROOT, snippets
from test_merge_gate_threads_caller import zizmor

from fleet_tools import (
    agents_md,
    caller_settings,
    callers,
    cli,
    config,
    release,
    sync_workflow,
)
from fleet_tools.self_check import Node, flow, parse

APPS = tuple(FIXTURES / "callers" / name for name in ("runway", "waypoint", "darkroom"))
ACTIONLINT = ROOT / ".tools" / "actionlint"
REUSABLE = ROOT / ".github" / "workflows"
PIN = callers.Pin(release.FIXTURE_COMMIT, release.FIXTURE_VERSION)
NEWER = callers.Pin("b" * 40, "v5.1.0")
FLEET = re.compile(r"AnthonyPluth/fleet/\.github/workflows/([a-z-]+\.yml)@(\S+)")
NO_RUNNER = ("screenshot-diff.yml",)
LEVELS = {"none": 0, "read": 1, "write": 2}
SETTINGS = "[tool.fleet.workflows]\n"
TASK = ".github/workflows/agent-task.yml"
MADE_UP = """name: Made up

on:
  pull_request:

permissions: {}

jobs:
  checks:
    permissions:
      contents: read
    uses: AnthonyPluth/fleet/.github/workflows/checks.yml@%%pin%%
    with:
      working-directory: .
%%if runs-on%%
      runs-on: %%runs-on%%
%%end%%
"""


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    environment = {key: value for key, value in os.environ.items() if key != "GITHUB_ACTIONS"}
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.dict(os.environ, environment, clear=True):
        code = cli.main(["workflows", *args])
    return code, out.getvalue(), err.getvalue()


def mapping(node: "Node | None") -> dict[str, Node]:
    read = flow(node) if isinstance(node, str) and node[:1] == "{" else node
    return read if isinstance(read, dict) else {}


def workflow(path: Path) -> dict[str, Node]:
    return mapping(parse(path.read_text(encoding="utf-8")))


def workflows_of(root: Path) -> list[Path]:
    return sorted((root / callers.DIRECTORY).iterdir())


def calls(root: Path) -> list[tuple[str, dict[str, Node]]]:
    return [(f"{root.name}/{path.name}: {name}", mapping(job)) for path in workflows_of(root)
            for name, job in mapping(workflow(path)["jobs"]).items() if "uses" in mapping(job)]


def inputs_of(called: str) -> dict[str, Node]:
    return mapping(mapping(mapping(workflow(REUSABLE / called)["on"])["workflow_call"]).get("inputs"))


def asked(called: Path) -> dict[str, str]:
    tree = workflow(called)
    most: dict[str, str] = {}
    for job in mapping(tree["jobs"]).values():
        nested = mapping(job).get("uses")
        wanted = asked(ROOT / str(nested)) if nested else mapping(mapping(job).get("permissions", tree.get("permissions")))
        for scope, level in wanted.items():
            if LEVELS[str(level)] > LEVELS[most.get(scope, "none")]:
                most[scope] = str(level)
    return most


def app(test: unittest.TestCase, settings: str = SETTINGS, pin: callers.Pin | None = PIN) -> Path:
    root = temporary(test) / "app"
    write(root, "pyproject.toml", settings)
    if pin is not None:
        write(root, ".fleet/version", agents_md.render_version_file(pin.version, pin.commit))
    return root


def files(root: Path) -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in workflows_of(root)}


class Fixtures(unittest.TestCase):
    def test_the_fixtures_are_what_the_templates_render(self) -> None:
        for root in APPS:
            with self.subTest(app=root.name):
                code, out, err = run("--check", "--root", str(root))
                self.assertEqual((code, err), (0, ""))
                generated = [path.name for path in workflows_of(root) if callers.is_generated(path)]
                self.assertEqual(out, f"fleet workflows: {len(generated)} generated workflows match [tool.fleet].\n")
                planned = callers.plan(root, PIN)
                self.assertEqual(sorted(path.name for path in planned), generated)
                self.assertEqual(callers.write(root, planned), [])
        templates = sorted(path.name for path in callers.TEMPLATES.iterdir())
        self.assertEqual(sorted(caller.file for caller in callers.CALLERS), templates)
        self.assertLessEqual({*templates}, {path.name for root in APPS for path in workflows_of(root) if callers.is_generated(path)})

    def test_each_call_fits_the_workflow_it_calls(self) -> None:
        for root in APPS:
            for where, job in calls(root):
                found = FLEET.fullmatch(str(job["uses"]))
                if found is None:
                    continue
                with self.subTest(call=where):
                    called = REUSABLE / found[1]
                    declared = mapping(mapping(workflow(called)["on"])["workflow_call"])
                    inputs, given = inputs_of(found[1]), mapping(job.get("with"))
                    self.assertLessEqual({*given}, {*inputs})
                    self.assertLessEqual({name for name, each in inputs.items() if mapping(each).get("required") == "true"}, {*given})
                    secrets = mapping(job.get("secrets"))
                    self.assertEqual(bool(secrets), "secrets" in job)
                    self.assertLessEqual({*secrets}, {*mapping(declared.get("secrets"))})
                    self.assertEqual(secrets, {name: f"${{{{ secrets.{name} }}}}" for name in secrets})
                    granted = mapping(job.get("permissions"))
                    for scope, level in asked(called).items():
                        self.assertGreaterEqual(LEVELS[str(granted.get(scope, "none"))], LEVELS[level], scope)

    def test_every_call_is_fleets_or_the_apps_own(self) -> None:
        for root in APPS:
            own = caller_settings.load(config.load(root)).workflows.own
            for path in workflows_of(root):
                uses = [line for line in path.read_text(encoding="utf-8").splitlines() if re.match(r"\s*(?:- )?uses:", line)]
                if callers.is_generated(path):
                    self.assertTrue(uses)
                for line in uses:
                    with self.subTest(app=root.name, file=path.name, line=line.strip()):
                        called = line.strip().removeprefix("uses: ")
                        local = called.removeprefix("./.github/workflows/")
                        if local != called:
                            self.assertIn(local, own)
                        else:
                            self.assertRegex(called, rf"\A{FLEET.pattern.split('@')[0]}@{PIN.commit}   # {re.escape(PIN.version)}\Z")

    def test_the_files_pass_every_workflow_check(self) -> None:
        self.assertTrue(ACTIONLINT.is_file(), "`make setup` installs the pinned actionlint")
        for fixture in APPS:
            root = copy(self, fixture)
            for command in ((str(ACTIONLINT), "-no-color"),
                            (zizmor(), "--offline", "--no-progress", ".github/workflows/")):
                with self.subTest(app=fixture.name, command=command[0]):
                    environment = {key: value for key, value in os.environ.items() if key != "GH_TOKEN"}
                    done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False, env=environment, timeout=300)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            with self.subTest(app=fixture.name), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["checks", "--only", "workflows", "--root", str(root)]), 0)
                self.assertIn("workflow conventions", out.getvalue())

    def test_a_generated_file_only_calls_workflows(self) -> None:
        for root in APPS:
            for path in workflows_of(root):
                if not callers.is_generated(path):
                    continue
                with self.subTest(app=root.name, file=path.name):
                    tree = workflow(path)
                    self.assertEqual(tree["permissions"], "{}")
                    for job in mapping(tree["jobs"]).values():
                        self.assertIn("uses", mapping(job))
                        self.assertNotIn("steps", mapping(job))

    def test_the_templates_are_in_the_wheel(self) -> None:
        poetry = shutil.which("poetry")
        assert poetry is not None, "poetry isn't on PATH"
        out = temporary(self)
        done = subprocess.run([poetry, "build", "--format", "wheel", "--output", str(out)], cwd=ROOT, capture_output=True, text=True,
                              check=False, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        (wheel,) = out.glob("*.whl")
        with zipfile.ZipFile(wheel) as built:
            packaged = built.namelist()
        for caller in callers.CALLERS:
            self.assertIn(f"fleet_tools/workflow_templates/{caller.file}", packaged, "an installed fleet would render nothing for it")


class Command(unittest.TestCase):
    def test_an_app_without_the_table_gets_nothing(self) -> None:
        nothing = "fleet workflows: no [tool.fleet.workflows] in pyproject.toml, so fleet generates no workflow here.\n"
        others = app(self, '[tool.fleet.ci]\nweb-only = ["frontend/"]\n[tool.fleet.image]\nname = "x"\nunknown = 1\n')
        write(others, TASK, f"{callers.NOTE}\nname: Agent task\n")
        for root in (copy(self, WAYPOINT), copy(self, RUNWAY), others):
            before = state(root)
            for check in ((), ("--check",)):
                with self.subTest(app=root.name, check=check):
                    self.assertEqual(run("--root", str(root), *check), (0, nothing, ""))
                    self.assertEqual(state(root), before)

    def test_a_new_app_gets_the_core_at_its_contents_pin_and_a_second_run_changes_nothing(self) -> None:
        root = app(self)
        core = sorted(caller.file for caller in callers.CALLERS if caller.table is None)
        code, out, err = run("--root", str(root))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [*(f".github/workflows/{name}: wrote" for name in core),
                                            f"fleet workflows: {len(core)} workflows at fleet v5.0.0."])
        self.assertEqual(sorted(files(root)), core)
        before = state(root)
        self.assertEqual(run("--root", str(root)),
                         (0, f"fleet workflows: {len(core)} workflows at fleet v5.0.0 already; nothing changed.\n", ""))
        self.assertEqual(run("--check", "--root", str(root))[0], 0)
        self.assertEqual(state(root), before)

    def test_a_file_is_written_over_whatever_is_there(self) -> None:
        root = app(self)
        write(root, TASK, "name: The app's own\n")
        code, out, _ = run("--root", str(root))
        self.assertEqual(code, 0)
        self.assertIn(f"{TASK}: replaced\n", out)
        self.assertEqual((root / TASK).read_text(encoding="utf-8"), callers.render(root, config.load(root), PIN)[root / TASK])

    def test_a_link_is_replaced_and_what_it_leads_to_left_alone(self) -> None:
        root = app(self)
        for name, target in (("agent-task.yml", "elsewhere.yml"), ("mining-tasks.yml", "missing.yml")):
            (root / callers.DIRECTORY).mkdir(parents=True, exist_ok=True)
            (root / callers.DIRECTORY / name).symlink_to(root / target)
        elsewhere = write(root, "elsewhere.yml", callers.render(root, config.load(root), PIN)[root / TASK])
        before = elsewhere.read_bytes()
        planned = callers.plan(root, PIN)
        changed = callers.write(root, planned)
        self.assertIn(f"{TASK}: replaced", changed)
        self.assertFalse((root / TASK).is_symlink())
        self.assertFalse((root / callers.DIRECTORY / "mining-tasks.yml").is_symlink())
        self.assertEqual(elsewhere.read_bytes(), before)
        self.assertFalse((root / "missing.yml").exists())

    def test_own_files_are_left_alone(self) -> None:
        root = copy(self, APPS[0], repository=False)
        before = state(root)
        self.assertEqual(run("--root", str(root))[0], 0)
        self.assertEqual(state(root), before)
        own = config.load(root).section("workflows")["own"]
        cases: dict[str, tuple[str, Callable[[], object]]] = {
            "preview.yml": ("names a file that isn't there", lambda: (root / ".github/workflows/preview.yml").unlink()),
            "agent-task.yml": ("starts with the generated note", lambda: write(root, "pyproject.toml", with_own([*own, "agent-task.yml"]))),
            "more.yaml": ("neither generated nor in [tool.fleet.workflows] `own`", lambda: write(root, ".github/workflows/more.yaml", "name: More\n")),
        }
        for name, (words, change) in cases.items():
            with self.subTest(case=words):
                change()
                broken = state(root)
                for check in ((), ("--check",)):
                    code, out, err = run("--root", str(root), *check)
                    self.assertEqual((code, out), (1, ""))
                    (problem,) = err.splitlines()
                    self.assertIn(name, problem)
                    self.assertIn(words, problem)
                    self.assertEqual(state(root), broken)
                shutil.rmtree(root)
                shutil.copytree(APPS[0], root)

    def test_a_problem_stops_every_write(self) -> None:
        root = app(self, with_own(["agent-tsk.yml"]))
        write(root, TASK, "name: The app's own\n")
        before = state(root)
        code, _, err = run("--root", str(root))
        self.assertEqual(code, 1)
        self.assertIn("agent-tsk.yml", err)
        self.assertEqual(state(root), before)

    def test_a_file_taken_over_is_the_apps(self) -> None:
        root = copy(self, APPS[2], repository=False)
        own = config.load(root).section("workflows")["own"]
        write(root, "pyproject.toml", with_own([*own, "agent-task.yml"]))
        text = (root / TASK).read_text(encoding="utf-8").removeprefix(f"{callers.NOTE}\n").replace("opus", "sonnet")
        write(root, TASK, text)
        before = state(root)
        self.assertEqual(run("--root", str(root))[0], 0)
        self.assertEqual(run("--check", "--root", str(root))[0], 0)
        self.assertEqual(state(root), before)

    def test_a_file_no_setting_asks_for_goes(self) -> None:
        root = app(self)
        self.assertEqual(run("--root", str(root))[0], 0)
        retired = write(root, ".github/workflows/retired.yml", f"{callers.NOTE}\nname: Retired\n")
        code, out, err = run("--check", "--root", str(root))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn(".github/workflows/retired.yml", err)
        code, out, _ = run("--root", str(root))
        self.assertEqual(code, 0)
        self.assertIn(".github/workflows/retired.yml: deleted\n", out)
        self.assertFalse(retired.exists())
        for text in ("name: Retired\n", f"\n{callers.NOTE}\nname: X\n", f" {callers.NOTE}\nname: X\n", f"# x\n{callers.NOTE}\n", f"{callers.NOTE} \n", f"{callers.NOTE[:-1]}\n", callers.NOTE, ""):
            with self.subTest(text=text):
                write(root, ".github/workflows/retired.yml", text)
                before = state(root)
                code, _, err = run("--root", str(root))
                self.assertEqual(code, 1)
                self.assertIn(".github/workflows/retired.yml: neither generated nor in [tool.fleet.workflows] `own`", err)
                self.assertEqual(state(root), before)

    def test_only_what_github_reads_as_a_workflow_counts(self) -> None:
        root = app(self)
        self.assertEqual(run("--root", str(root))[0], 0)
        write(root, ".github/workflows/README.md", f"{callers.NOTE}\n")
        write(root, ".github/workflows/scripts/x.yml", f"{callers.NOTE}\n")
        before = state(root)
        self.assertEqual(run("--check", "--root", str(root))[0], 0)
        self.assertEqual(run("--root", str(root))[0], 0)
        self.assertEqual(state(root), before)
        write(root, ".github/workflows/X.YML", "name: X\n")
        self.assertIn("X.YML: neither generated nor in [tool.fleet.workflows] `own`", run("--check", "--root", str(root))[2])

    def test_a_bad_setting_writes_nothing(self) -> None:
        for setting in ('runner-variable = "X || secrets.Y"', r'own = ["a\nb.yml"]', 'own = ["${{ secrets.X }}.yml"]', "steps = []"):
            root = copy(self, APPS[0], repository=False)
            write(root, "pyproject.toml", f"{SETTINGS}{setting}\n")
            (root / TASK).unlink()
            before = state(root)
            for check in ((), ("--check",)):
                with self.subTest(setting=setting, check=check):
                    code, out, err = run("--root", str(root), *check)
                    self.assertEqual((code, out), (2, ""))
                    self.assertEqual(len(err.splitlines()), 1)
                    self.assertEqual(state(root), before)

    def test_everything_is_rendered_before_anything_is_written(self) -> None:
        root = app(self)
        write(root, ".github/workflows/retired.yml", f"{callers.NOTE}\n")
        before = state(root)
        with templates(self, {"made-up.yml": "%%unknown%%\n"}), self.assertRaises(callers.TemplateError):
            run("--root", str(root))
        self.assertEqual(state(root), before)

    def test_a_table_brings_its_files(self) -> None:
        with templates(self, {"made-up.yml": MADE_UP}, table="made-up"):
            without, with_table = app(self), app(self, f"{SETTINGS}[tool.fleet.made-up]\n")
            for root in (without, with_table):
                self.assertEqual(run("--root", str(root))[0], 0)
            self.assertEqual({*files(with_table)} - {*files(without)}, {"made-up.yml"})
            write(with_table, "pyproject.toml", SETTINGS)
            self.assertIn("made-up.yml: deleted\n", run("--root", str(with_table))[1])
            own = app(self, with_own(["made-up.yml"]) + "[tool.fleet.made-up]\n")
            write(own, ".github/workflows/made-up.yml", "name: The app's own\n")
            self.assertEqual(run("--root", str(own))[0], 0)
            self.assertEqual(files(own)["made-up.yml"], "name: The app's own\n")


class Check(unittest.TestCase):
    def broken(self, root: Path, *names: str) -> str:
        before = state(root)
        code, out, err = run("--check", "--root", str(root))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual([line.split(": ")[0] for line in err.splitlines()], [f".github/workflows/{name}" for name in names], err)
        self.assertEqual(state(root), before)
        return err

    def test_each_file_that_differs_is_named(self) -> None:
        root = copy(self, APPS[1], repository=False)
        path = root / TASK
        text = path.read_text(encoding="utf-8")
        for edited in (text.replace("issues: write ", "issues: read  "), text + "\n", text.replace("\n", "\r\n"), text.replace("   # v5", "  # v5"),
                       text.replace("    if: ", "    # x\n    if: "), text.replace("jobs:\n", "jobs:\n  more:\n    runs-on: x\n"), text.removeprefix(callers.NOTE)):
            self.assertNotEqual(edited, text)
            path.write_bytes(edited.encode("utf-8"))
            self.assertIn("agent-task.yml: differs from", self.broken(root, "agent-task.yml"))
        path.write_bytes(b"\xff" + text.encode("utf-8"))
        self.broken(root, "agent-task.yml")
        path.unlink()
        (root / callers.DIRECTORY / "mining-tasks.yml").write_text("", encoding="utf-8")
        err = self.broken(root, "agent-task.yml", "mining-tasks.yml")
        self.assertIn("agent-task.yml: isn't there", err)

    def test_a_problem_is_one_line_whatever_the_files_name(self) -> None:
        root = copy(self, APPS[0], repository=False)
        write(root, ".github/workflows/a\n::error::b.yml", "name: More\n")
        self.assertIn("neither generated", self.broken(root, r"'a\n::error::b.yml'"))

    def test_a_file_with_a_bad_pin_is_written_again_once_deleted(self) -> None:
        root = copy(self, APPS[0], repository=False)
        before = state(root)
        text = (root / TASK).read_text(encoding="utf-8")
        write(root, TASK, text.replace(PIN.version, NEWER.version))
        self.assertEqual(run("--root", str(root))[0], 1)
        (root / TASK).write_text(text.replace(f"   # {PIN.version}", ""), encoding="utf-8")
        self.assertIn("delete it and run `fleet workflows`", self.broken(root, "agent-task.yml"))
        (root / TASK).unlink()
        self.assertEqual(run("--root", str(root))[0], 0)
        self.assertEqual(state(root), before)

    def test_it_names_problems_as_annotations_on_github(self) -> None:
        root = copy(self, APPS[1], repository=False)
        (root / TASK).unlink()
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["workflows", "--check", "--root", str(root)]), 1)
        self.assertRegex(err.getvalue(), r"\A::error::\.github/workflows/agent-task\.yml: isn't there[^\n]*\n\Z")

    def test_it_takes_each_files_own_pin(self) -> None:
        root = copy(self, APPS[0], repository=False)
        for path in workflows_of(root):
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace(f"{PIN.commit}   # {PIN.version}", f"{NEWER.commit}   # {NEWER.version}"), encoding="utf-8")
            self.assertEqual(run("--check", "--root", str(root))[0], 0)
        path = root / TASK
        bumped = path.read_text(encoding="utf-8")
        path.write_text(bumped.replace("issues: write", "issues: read "), encoding="utf-8")
        self.broken(root, "agent-task.yml")

    def test_a_file_has_one_pin(self) -> None:
        root = copy(self, APPS[0], repository=False)
        path = root / callers.DIRECTORY / "merge-gate-threads.yml"
        text = path.read_text(encoding="utf-8")
        written = f"{PIN.commit}   # {PIN.version}"
        for first in (f"{NEWER.commit}   # {NEWER.version}", f"{NEWER.commit}   # {PIN.version}", f"{PIN.commit}   # {NEWER.version}",
                      f"main   # {PIN.version}", PIN.commit):
            with self.subTest(pin=first):
                path.write_text(text.replace(written, first, 1), encoding="utf-8")
                self.assertIn("one pin", self.broken(root, "merge-gate-threads.yml"))
        for both in ("main   # v5.0.0", "v5.0.0   # v5.0.0", PIN.commit, f"{PIN.commit}   # v\u0665.0.0", f"{PIN.commit.upper()}   # v5.0.0"):
            with self.subTest(pin=both):
                path.write_text(text.replace(written, both), encoding="utf-8")
                self.assertIn("one pin", self.broken(root, "merge-gate-threads.yml"))


class CheckAt(unittest.TestCase):
    def fleet(self, cli_module: str | None = None) -> Path:
        root = temporary(self) / "fleet"
        if cli_module is None:
            shutil.copytree(ROOT / "fleet_tools", root / "fleet_tools", ignore=shutil.ignore_patterns("__pycache__"))
        else:
            write(root, "fleet_tools/__init__.py", "")
            write(root, "fleet_tools/cli.py", cli_module)
        git(root, "init", "-q", "-b", "main")
        commit(root, "chore: fleet at a release")
        git(root, "tag", PIN.version)
        return root

    def check_at(self, root: Path, fleet: Path, version: str = PIN.version) -> list[str] | None:
        with mock.patch.object(agents_md, "ROOT", fleet):
            return callers.check_at(root, version)

    def test_it_says_what_that_fleets_own_check_says(self) -> None:
        fleet, root = self.fleet(), copy(self, APPS[0], repository=False)
        before = state(root)
        self.assertEqual(self.check_at(root, fleet), [])
        self.assertEqual(state(root), before)
        write(root, ".github/workflows/m\u00e9lange.yml", "name: More\n")
        (root / TASK).unlink()
        said = run("--check", "--root", str(root))[2].splitlines()
        self.assertEqual(len(said), 2)
        self.assertTrue(any("m\u00e9lange.yml" in line for line in said))
        self.assertEqual(self.check_at(root, fleet), said)
        warns = self.fleet("import sys\nimport warnings\n\n\ndef main():\n    warnings.warn('a made-up warning')\n    print('a problem', file=sys.stderr)\n"
                           "    return 1\n")
        self.assertEqual(self.check_at(root, warns), ["a problem"])
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertEqual(self.check_at(root, fleet), said)
            self.assertEqual(os.environ["GITHUB_ACTIONS"], "true")

    def test_nothing_of_the_apps_or_of_this_fleets_is_imported(self) -> None:
        fleet, root = self.fleet(), copy(self, APPS[0], repository=False)
        marker = temporary(self) / "ran"
        for where in (root, fleet):
            shadow_the_standard_library(where, marker)
        write(root, "fleet_tools/cli.py", f"open({str(marker)!r}, 'a').write('the app\\n')\n")
        write(fleet, "fleet_tools/cli.py", f"open({str(marker)!r}, 'a').write('not from the tag\\n')\n")
        with contextlib.chdir(root), mock.patch.dict(os.environ, {"PYTHONPATH": str(root)}):
            self.assertEqual(self.check_at(root, fleet), [])
        self.assertFalse(marker.exists())

    def test_only_a_tag_is_read(self) -> None:
        fleet, root = self.fleet(), copy(self, APPS[0], repository=False)
        git(fleet, "branch", "v5.1.0")
        for version in ("v5.1.0", "v9.9.9", "main", "HEAD"):
            with self.subTest(version=version):
                self.assertIsNone(self.check_at(root, fleet, version))
        shutil.rmtree(fleet / ".git", ignore_errors=True)
        self.assertIsNone(self.check_at(root, fleet))
        self.assertIsNone(self.check_at(root, temporary(self)))

    def test_a_fleet_from_before_the_command_says_what_to_do(self) -> None:
        before = ("import argparse\n\n\ndef main():\n    parser = argparse.ArgumentParser(prog='fleet')\n    commands = parser.add_subparsers(dest='command')\n"
                  "    commands.add_parser('drift')\n    parser.parse_args()\n")
        self.assertEqual(self.check_at(copy(self, APPS[0], repository=False), self.fleet(before)),
                         ["fleet v5.0.0 has no fleet workflows: sync the content to a newer fleet first"])

    def test_a_check_that_doesnt_finish_never_passes(self) -> None:
        root = copy(self, APPS[0], repository=False)
        for body, words in (("raise ValueError('a made-up bug')", "exit 1: ValueError: a made-up bug"), ("return 1", "exit 1: it said nothing"),
                            ("return 3", "exit 3: it said nothing"), ("os.kill(os.getpid(), 9)", "exit -9: it said nothing")):
            with self.subTest(body=body):
                self.assertEqual(self.check_at(root, self.fleet(f"import os\n\n\ndef main():\n    {body}\n")),
                                 [f"fleet v5.0.0's `fleet workflows --check` failed ({words}); run `fleet sync` to a newer fleet"])
        with mock.patch.object(callers, "CHECK_SECONDS", 0.5):
            (problem,) = self.check_at(root, self.fleet("import time\n\n\ndef main():\n    time.sleep(60)\n")) or []
        self.assertIn("fleet v5.0.0's `fleet workflows --check` didn't finish", problem)

    def test_a_setting_that_fleet_refuses_names_the_version_that_read_it(self) -> None:
        root = copy(self, APPS[0], repository=False)
        write(root, "pyproject.toml", f'{SETTINGS}newer-key = ["x"]\n')
        (problem,) = self.check_at(root, self.fleet()) or []
        self.assertRegex(problem, r"\A\[tool\.fleet\.workflows\] has unknown key\(s\) 'newer-key'; it takes .* \(read by fleet v5\.0\.0, the content's\)\Z")


class Pins(unittest.TestCase):
    def pinned(self, *pins: str) -> Path:
        root = app(self, with_own([f"own-{index}.yml" for index in range(len(pins))]))
        for index, pin in enumerate(pins):
            write(root, f".github/workflows/own-{index}.yml", "name: Own\non:\n  push:\njobs:\n  a:\n    uses: "
                  f"AnthonyPluth/fleet/.github/workflows/checks.yml@{pin}\n")
        return root

    def test_the_pin(self) -> None:
        for root, pin in ((self.pinned(str(NEWER), str(NEWER)), NEWER), (app(self), PIN)):
            self.assertEqual(run("--root", str(root))[0], 0)
            for name, text in files(root).items():
                self.assertEqual({*re.findall(r"@(.*)", text)}, {str(pin)}, name)
        disagree = self.pinned(str(NEWER), str(PIN))
        with self.assertRaises(sync_workflow.PlanError) as planned:
            sync_workflow.plan(disagree)
        for root, words in ((disagree, str(planned.exception)),
                            (self.pinned(str(NEWER), f"{PIN.commit}   # {NEWER.version}"), "name more than one commit"),
                            (self.pinned("v5.1.0   # v5.1.0"), "a ref that can move"),
                            (self.pinned(NEWER.commit), "has no version in a comment"),
                            (self.pinned(f"{NEWER.commit}   # v\u0665.1.0"), "isn't a commit and a version")):
            with self.subTest(words=words):
                before = state(root)
                code, out, err = run("--root", str(root))
                self.assertEqual((code, out), (1, ""))
                self.assertIn(words, err)
                self.assertEqual(state(root), before)

    def test_an_app_with_no_pin_and_no_usable_version_file_is_told_to_sync(self) -> None:
        for version, words in ((None, "run `fleet sync --to vX.Y.Z`"), ("v1.0.0\n", "names no commit"), ("main\n", "not a version")):
            with self.subTest(version=version):
                root = app(self, pin=None)
                if version is not None:
                    write(root, ".fleet/version", version)
                code, out, err = run("--root", str(root))
                self.assertEqual((code, out), (1, ""))
                self.assertIn(words, err)
                self.assertFalse((root / ".github").exists())


class Templates(unittest.TestCase):
    def test_a_template_has_three_constructs_and_no_others(self) -> None:
        values: dict[str, callers.Value] = {"one": "1", "two-words": "2", "lines": ("- a", "- b"), "none": "", "empty": ()}
        for template, text in (("a: %%one%%-%%two-words%%\n", "a: 1-2\n"), ("x:\n  %%lines%%\ny: 1\n", "x:\n  - a\n  - b\ny: 1\n"),
                               ("x:\n  %%empty%%\n", "x:\n"), ("%%if one%%\na: %%one%%\n%%end%%\nb: 1\n", "a: 1\nb: 1\n"),
                               ("%%if none%%\na: 1\n%%end%%\n%%if empty%%\nb: 1\n%%end%%\nc: 1\n", "c: 1\n"),
                               ("%%if lines%%\n  x:\n    %%lines%%\n%%end%%\n", "  x:\n    - a\n    - b\n"), ("a: 5% of %{x}\n", "a: 5% of %{x}\n")):
            with self.subTest(template=template):
                self.assertEqual(callers.fill("x.yml", template, values), text)
        for template in ("a: %%three%%\n", "%%three%%\n", "%%if three%%\n%%end%%\n", "%%if one%%\n", "%%end%%\n", "%%if one%%\n%%end%%\n%%end%%\n",
                         "a: %%if one%% b\n", "a: %%end%%\n", "a: %%one%\n", "a: %% one %%\n", "%%else%%\n", "a: %%lines%%\n", "%%one%%\n",
                         "%%for one%%\n", "%%if one%%\n%%if none%%\n%%end%%\n%%end%%\n", "%%if none%%\na: %%three%%\n%%end%%\n"):
            with self.subTest(template=template), self.assertRaisesRegex(callers.TemplateError, r"^x\.yml"):
                callers.fill("x.yml", template, values)

    def test_a_value_is_never_read_as_a_template(self) -> None:
        self.assertEqual(callers.fill("x.yml", "a: %%one%%\n  %%lines%%\n", {"one": "%%two%%", "two": "2", "lines": ("%%end%%",)}),
                         "a: %%two%%\n  %%end%%\n")

    def test_no_template_names_an_action_or_a_step_or_a_pin_of_its_own(self) -> None:
        for caller in callers.CALLERS:
            text = (callers.TEMPLATES / caller.file).read_text(encoding="utf-8")
            with self.subTest(template=caller.file):
                self.assertNotRegex(text, r"(?m)^\s*(?:-\s*)?(?:steps|run|runs-on):(?! %%runs-on%%$)")
                for line in text.splitlines():
                    if "uses:" in line:
                        self.assertRegex(line, r"\A    uses: (?:AnthonyPluth/fleet/\.github/workflows/[a-z-]+\.yml@%%pin%%|\./\.github/workflows/%%[a-z-]+%%)\Z")

    def test_no_setting_changes_more_than_its_value(self) -> None:
        with templates(self, {"made-up.yml": MADE_UP}):
            plain, other = app(self), app(self, f'{SETTINGS}runner-variable = "MY_RUNNERS"\n')
            for root in (plain, other):
                self.assertEqual(run("--root", str(root))[0], 0)
            self.assertEqual(sorted(files(plain)), sorted(files(other)))
            for name, text in files(plain).items():
                with self.subTest(file=name):
                    before, after = parse(text), parse(files(other)[name])
                    for job in mapping(mapping(after)["jobs"]).values():
                        mapping(mapping(job).get("with")).pop("runs-on", None)
                    self.assertEqual(before, after)

    def test_the_runner_variable_reaches_every_call_that_takes_it(self) -> None:
        documented = {match[1] for _, text in snippets() for match in re.finditer(r"^      runs-on: (.*)$", text, re.MULTILINE)}
        (expression,) = documented
        tables = "".join(f"[tool.fleet.{caller.table}]\n" for caller in callers.CALLERS if caller.table is not None)
        takes = 0
        with templates(self, {"made-up.yml": MADE_UP}):
            for variable in (None, "RUNS_ON", "MY_RUNNERS"):
                setting = f'runner-variable = "{variable}"\n' if variable else ""
                root = app(self, SETTINGS + setting + tables)
                self.assertEqual(run("--root", str(root))[0], 0)
                for where, job in calls(root):
                    found = FLEET.fullmatch(str(job["uses"]))
                    with self.subTest(call=where, variable=variable):
                        if variable and found and "runs-on" in inputs_of(found[1]) and found[1] not in NO_RUNNER:
                            takes += 1
                            self.assertEqual(mapping(job["with"])["runs-on"], expression.replace("RUNS_ON", variable))
                        else:
                            self.assertNotIn("runs-on", mapping(job.get("with")))
        self.assertGreaterEqual(takes, 2)


class Interface(unittest.TestCase):
    def test_the_note_is_the_first_line_and_names_no_version(self) -> None:
        self.assertNotRegex(callers.NOTE, r"v\d|[0-9a-f]{40}|\n")
        self.assertTrue(callers.NOTE.startswith("# generated by `fleet workflows` from [tool.fleet] in pyproject.toml; "))
        root = app(self)
        for text in callers.render(root, config.load(root), PIN).values():
            self.assertEqual(text.split("\n", 1)[0], callers.NOTE)

    def test_a_pin_is_a_commit_and_a_version(self) -> None:
        root = app(self)
        for pin in (callers.Pin("main", "v5.0.0"), callers.Pin(PIN.commit, "5.0.0"), callers.Pin(PIN.commit, "v5.0.0\n"), callers.Pin(f"{PIN.commit}\n", "v5.0.0")):
            with self.subTest(pin=pin), self.assertRaises(callers.CallersError):
                callers.render(root, config.load(root), pin)


def with_own(names: list[str]) -> str:
    return f"{SETTINGS}own = [{', '.join(f'{chr(34)}{name}{chr(34)}' for name in names)}]\n"


@contextlib.contextmanager
def templates(test: unittest.TestCase, more: dict[str, str], table: str | None = None) -> Iterator[None]:
    directory = temporary(test) / "workflow_templates"
    shutil.copytree(callers.TEMPLATES, directory)
    for name, text in more.items():
        write(directory, name, text)
    listed = (*callers.CALLERS, *(callers.Caller(name, table) for name in more))
    with mock.patch.multiple(callers, TEMPLATES=directory, CALLERS=listed):
        yield


if __name__ == "__main__":
    unittest.main()
