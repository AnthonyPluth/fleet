import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from fleet_tools import cli, self_check
from fleet_tools.checks.workflows import check_workflow

WORKFLOWS = cli.ROOT / ".github" / "workflows"
IOS = WORKFLOWS / "ios.yml"
SELF_TEST = WORKFLOWS / "self-test-ios.yml"
ACTION = cli.ROOT / ".github" / "actions" / "setup-ios" / "action.yml"
FIXTURE = cli.ROOT / "tests" / "fixtures" / "ios"
ADOPTING = cli.ROOT / "docs" / "adopting.md"
SETUP_IOS = "$/.github/actions/setup-ios"
RUNWAYS_FILES = ("StoreEngine/engine.html", "StoreEngine/engine.js", "StoreEngine/importers/page.js", "StoreEngine/importers/util.js",
                 "StoreEngine/importers/stores.js", "StoreEngine/importers/amazon.js", "StoreEngine/importers/target.js",
                 "StoreEngine/importers/costco.js", "StoreEngine/importers/carta.js")
ALWAYS = ("public/index.html", "capacitor.config.json")
PRODUCTS = "build/Build/Products/Debug-iphonesimulator"
RUNTIME = "com.apple.CoreSimulator.SimRuntime."
FAKE_SIMCTL = ('#!/bin/sh\n[ "$1 $2 $3 $4" = "simctl list devices available" ] || exit 2\n'
               'if [ "$5" = -j ]; then cat "$LISTING"; else echo "== Devices =="; fi\n')
FAKE_XCODEBUILD = '#!/bin/sh\n[ "$*" = -version ] || exit 2\nprintf "Xcode %s\\nBuild version 1A1\\n" "$XCODE"\n'
FAKE_XCRUN = '#!/bin/sh\n[ "$*" = "--sdk iphoneos --show-sdk-version" ] || exit 2\necho "$SDK"\n'
FAKE_CURL = ('#!/bin/sh\nwhile [ "$#" -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
             'echo "$1" >> "$LOG"\necho "not the release" > "$out"\n')
FAKE_UNZIP = '#!/bin/sh\necho unzip >> "$LOG"\n'
Node = dict[str, Any]
Ran = subprocess.CompletedProcess[str]


def parsed(path: Path) -> Node:
    tree = self_check.parse(path.read_text(encoding="utf-8"))
    assert isinstance(tree, dict)
    return tree


def job() -> Node:
    jobs = parsed(IOS)["jobs"]
    assert list(jobs) == ["build"]
    found = jobs["build"]
    assert isinstance(found, dict)
    return found


def inputs(path: Path = IOS) -> Node:
    tree = parsed(path)
    found = tree["on"]["workflow_call"]["inputs"] if path != ACTION else tree["inputs"]
    assert isinstance(found, dict)
    return found


def script(path: Path, step: str) -> str:
    text = path.read_text(encoding="utf-8")
    found = re.search(rf"^( *)- name: {re.escape(step)}\n(?:\1  .*\n)*?\1  run: \|\n((?:\1    .*\n|\n)+)", text, re.MULTILINE)
    assert found, (path.name, step)
    margin = len(found.group(1)) + 4
    return "".join(line[margin:] or "\n" for line in found.group(2).splitlines(keepends=True))


def run(test: unittest.TestCase, body: str, env: dict[str, str], fakes: dict[str, str] | None = None) -> tuple[Ran, Path]:
    temporary = tempfile.TemporaryDirectory()
    test.addCleanup(temporary.cleanup)
    root = Path(temporary.name)
    fake_bin = root / "bin"
    fake_bin.mkdir()
    for name, text in (fakes or {}).items():
        (fake_bin / name).write_text(text, encoding="utf-8")
        (fake_bin / name).chmod(0o755)
    given = {"PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}", "GITHUB_ENV": str(root / "env"),
             "RUNNER_TEMP": str(root), "LOG": str(root / "log")}
    result = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", body], env={**given, **env}, cwd=root,
                            capture_output=True, text=True, check=False)
    return result, root


class InterfaceTest(unittest.TestCase):
    def test_the_workflows_inputs(self) -> None:
        self.assertEqual({name: (spec["type"], spec.get("required"), spec.get("default")) for name, spec in inputs().items()}, {
            "project": ("string", "true", None), "npm": ("boolean", None, "false"), "bundle-files": ("string", None, ""),
            "working-directory": ("string", None, "ios"), "fleet-ref": ("string", None, "")})

    def test_the_actions_inputs(self) -> None:
        self.assertEqual({name: spec.get("default") for name, spec in inputs(ACTION).items()},
                         {"directory": "ios", "npm": "false", "npm-cache": "true"})

    def test_it_reads_the_repository_and_takes_no_secret(self) -> None:
        workflow = parsed(IOS)
        self.assertEqual(workflow["permissions"], "{}")
        self.assertEqual(job()["permissions"], {"contents": "read"})
        self.assertEqual(list(workflow["on"]["workflow_call"]), ["inputs"])
        self.assertNotIn("concurrency", workflow)
        self.assertNotIn("concurrency", job())
        self.assertNotIn("secrets", IOS.read_text(encoding="utf-8").split("\njobs:\n")[1])
        self.assertEqual(job()["timeout-minutes"], "30")

    def test_both_workflows_follow_the_apps_conventions(self) -> None:
        for path in (IOS, SELF_TEST):
            self.assertEqual(check_workflow(path.name, path.read_text(encoding="utf-8")), [])

    def test_the_steps_in_their_order(self) -> None:
        steps = job()["steps"]
        self.assertEqual([step.get("name") or step["uses"].split("@")[0] for step in steps], [
            "Check the inputs", "actions/checkout", "Set up Xcode and the project", "Pick an iPhone simulator", "Build and test",
            "Check the app bundle holds what the app needs"])
        self.assertEqual(steps[1]["with"], {"persist-credentials": "false"})
        self.assertEqual(steps[2]["uses"], SETUP_IOS)
        self.assertEqual(steps[2]["with"], {"directory": "${{ inputs.working-directory }}", "npm": "${{ inputs.npm }}"})
        for step in steps[4:]:
            self.assertEqual(step["working-directory"], "${{ inputs.working-directory }}")
        self.assertFalse(any("if" in step or "continue-on-error" in step for step in steps))

    def test_no_input_reaches_a_script_through_an_expression(self) -> None:
        for step in job()["steps"]:
            if "run" in step:
                self.assertNotIn("${{", script(IOS, step["name"]))

    def test_the_tests_run_unsigned_on_the_simulator_picked(self) -> None:
        body = script(IOS, "Build and test")
        result, root = run(self, body, {"PROJECT": "Fixture", "SIMULATOR_UDID": "PICKED"},
                           {"xcodebuild": '#!/bin/sh\nprintf "%s\\n" "$@" > "$LOG"\n'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((root / "log").read_text(encoding="utf-8").splitlines(), [
            "test", "-project", "Fixture.xcodeproj", "-scheme", "Fixture", "-destination", "id=PICKED", "-derivedDataPath", "build",
            "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "CODE_SIGN_IDENTITY="])


class SetupTest(unittest.TestCase):
    def test_npm_goes_through_fleets_own_node_action(self) -> None:
        first, *rest = parsed(ACTION)["runs"]["steps"]
        self.assertEqual(first["uses"], "$/.github/actions/setup-node-app")
        self.assertEqual(first["if"], "inputs.npm == 'true'")
        self.assertEqual(first["with"], {"directory": "${{ inputs.directory }}", "node-version": "22", "cache": "${{ inputs.npm-cache }}"})
        self.assertEqual([step["name"] for step in rest],
                         ["Select Xcode 27.2 and require the iOS 27 SDK", "Install XcodeGen", "Generate the Xcode project"])
        self.assertFalse(any("if" in step for step in rest))
        self.assertEqual(rest[-1]["working-directory"], "${{ inputs.directory }}")

    def test_the_runner_and_the_xcode_agree(self) -> None:
        select = script(ACTION, "Select Xcode 27.2 and require the iOS 27 SDK")
        majors = {*re.findall(r"/Applications/Xcode_(\d+)\.\d+\.app/", select), *re.findall(r"-ge (\d+) \]", select),
                  *re.findall(r'"\$sdk" == (\d+)\.\*', select)}
        self.assertEqual(len(majors), 1, majors)
        users = []
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for name, each in parsed(path).get("jobs", {}).items():
                if any(step.get("uses") == SETUP_IOS for step in each.get("steps", [])):
                    users.append(path.name)
                    self.assertEqual(each["runs-on"], f"xcode-{next(iter(majors))}", f"{path.name}: {name}")
        self.assertIn(IOS.name, users)

    def test_another_xcode_or_sdk_fails(self) -> None:
        body = script(ACTION, "Select Xcode 27.2 and require the iOS 27 SDK")
        for xcode, sdk, there, passes in (("27.2", "27.2", True, True), ("26.4", "27.2", True, False), ("27.2", "26.5", True, False),
                                          ("27.2", "28.0", True, False), ("27.2", "27.2", False, False)):
            with self.subTest(xcode=xcode, sdk=sdk, there=there), tempfile.TemporaryDirectory() as applications:
                if there:
                    (Path(applications) / "Xcode_27.2.app" / "Contents" / "Developer").mkdir(parents=True)
                result, root = run(self, body.replace("/Applications", applications), {"XCODE": xcode, "SDK": sdk},
                                   {"xcodebuild": FAKE_XCODEBUILD, "xcrun": FAKE_XCRUN})
                self.assertEqual(result.returncode == 0, passes, result.stdout + result.stderr)
                if passes:
                    self.assertEqual((root / "env").read_text(encoding="utf-8"),
                                     f"DEVELOPER_DIR={applications}/Xcode_27.2.app/Contents/Developer\n")

    def test_xcodegen_is_checked_against_its_sum(self) -> None:
        step = next(step for step in parsed(ACTION)["runs"]["steps"] if step["name"] == "Install XcodeGen")
        self.assertEqual(step["env"], {"XCODEGEN_VERSION": "2.49.0",
                                       "XCODEGEN_SHA256": "ae5598b33a19ad1e23e775d6648f97375c3529c970905f489358a21055b65e53"})
        body = script(ACTION, "Install XcodeGen")
        self.assertLess(body.index("shasum -a 256 -c -"), body.index("unzip "))
        result, root = run(self, body, step["env"], {"curl": FAKE_CURL, "unzip": FAKE_UNZIP})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((root / "log").read_text(encoding="utf-8"),
                         "https://github.com/yonaskolb/XcodeGen/releases/download/2.49.0/xcodegen.zip\n")
        self.assertEqual(script(ACTION, "Generate the Xcode project"),
                         '"$RUNNER_TEMP/xcodegen/bin/xcodegen" --version\n"$RUNNER_TEMP/xcodegen/bin/xcodegen"\n')


class SimulatorTest(unittest.TestCase):
    def pick(self, devices: dict[str, list[str]]) -> tuple[Ran, str]:
        listing = {"devices": {RUNTIME + runtime: [{"name": name, "udid": f"{runtime}:{name}"} for name in names]
                               for runtime, names in devices.items()}}
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            json.dump(listing, file)
            file.flush()
            result, root = run(self, script(IOS, "Pick an iPhone simulator"), {"LISTING": file.name}, {"xcrun": FAKE_SIMCTL})
        env = root / "env"
        return result, env.read_text(encoding="utf-8") if env.exists() else ""

    def test_the_newest_numbered_iphone_is_picked(self) -> None:
        result, env = self.pick({
            "iOS-26-5": ["iPhone 18", "iPhone 18 Pro"],
            "iOS-27-2": ["iPhone Duo", "iPhone 16", "iPhone 17 Pro", "iPhone 17", "iPhone 17 Pro Max", "iPhone 17e", "iPad Pro"],
            "iOS-27-0": ["iPhone 17"],
            "watchOS-28-0": ["iPhone 19"]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(env, "SIMULATOR_UDID=iOS-27-2:iPhone 17\n")

    def test_a_higher_number_wins_even_where_it_has_only_a_pro(self) -> None:
        result, env = self.pick({"iOS-27-2": ["iPhone 17", "iPhone 18 Pro", "iPhone 18 Pro Max", "iPhone 17 Pro"], "iOS-26-5": ["iPhone 18"]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(env, "SIMULATOR_UDID=iOS-27-2:iPhone 18 Pro\n")

    def test_no_simulator_fails_and_says_so(self) -> None:
        for devices in ({}, {"iOS-27-2": ["iPhone Duo", "iPad Pro"]}, {"tvOS-27-2": ["iPhone 17"]}):
            with self.subTest(devices=devices):
                result, env = self.pick(devices)
                self.assertEqual(result.returncode, 1)
                self.assertIn("No iPhone <number> or iPhone <number> Pro simulator is available.", result.stderr)
                self.assertEqual(env, "")


class BundleTest(unittest.TestCase):
    def check(self, holds: tuple[str, ...], wanted: str, app: str = "Runway.app") -> Ran:
        body = script(IOS, "Check the app bundle holds what the app needs")
        made = "".join(f'mkdir -p "$(dirname "{PRODUCTS}/{app}/{file}")"; touch "{PRODUCTS}/{app}/{file}"\n' for file in holds)
        return run(self, made + body, {"PROJECT": "Runway", "BUNDLE_FILES": wanted, "DIRECTORY": "ios"})[0]

    def test_a_bundle_with_every_file_passes(self) -> None:
        self.assertEqual(self.check((*ALWAYS, *RUNWAYS_FILES), "\n".join(RUNWAYS_FILES) + "\n").returncode, 0)
        self.assertEqual(self.check(ALWAYS, "").returncode, 0)

    def test_a_file_missing_from_the_bundle_fails(self) -> None:
        for missing in (*ALWAYS, *RUNWAYS_FILES):
            with self.subTest(missing=missing):
                holds = tuple(file for file in (*ALWAYS, *RUNWAYS_FILES) if file != missing)
                result = self.check(holds, "\n".join(RUNWAYS_FILES) + "\n")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, f"::error::{missing} is missing from Runway.app, so the app would exit at launch or "
                                                "lack it. Check the sources in ios/project.yml.\n")

    def test_every_missing_file_is_named(self) -> None:
        result = self.check(ALWAYS, "StoreEngine/engine.html\nStoreEngine/engine.js")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(re.findall(r"^::error::(\S+) is missing", result.stdout, re.MULTILINE),
                         ["StoreEngine/engine.html", "StoreEngine/engine.js"])

    def test_no_app_at_all_fails(self) -> None:
        result = self.check(ALWAYS, "", "Other.app")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"::error::The built app is not at {PRODUCTS}/Runway.app.", result.stdout)


class InputsTest(unittest.TestCase):
    def check(self, project: str, files: str) -> Ran:
        return run(self, script(IOS, "Check the inputs"), {"PROJECT": project, "BUNDLE_FILES": files})[0]

    def test_the_apps_values_pass(self) -> None:
        for project, files in (("Runway", "\n".join(RUNWAYS_FILES) + "\n"), ("Waypoint", ""), ("App2", "\n\nmain.jsbundle\n\na/.b/c-d@2x+e_f.png")):
            with self.subTest(project=project):
                result = self.check(project, files)
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_a_path_out_of_the_bundle_is_refused(self) -> None:
        for path in ("../x", "/x", "a/../../x", "a/..", "..", ".", "./x", "a/./x", "a//x", "a/", "a b", " x", "x ", "a*", "$(x)", "::error::x"):
            with self.subTest(path=path):
                result = self.check("Runway", f"public/index.html\n\n{path}\nb.js")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "::error::bundle-files, line 3, isn't a path inside the app: letters, digits and "
                                                "'._@+-' between single slashes, with no '.' or '..' and no slash at either end.\n")

    def test_a_project_that_is_no_name_is_refused(self) -> None:
        for project in ("", "2App", "My App", "App.xcodeproj", "../App", "-App", "App\nOther", "App;x"):
            with self.subTest(project=project):
                result = self.check(project, "")
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stdout.startswith("::error::project must be "), result.stdout)


class SelfTestTest(unittest.TestCase):
    def test_it_runs_for_the_ios_files_only(self) -> None:
        trigger = parsed(SELF_TEST)["on"]
        self.assertEqual(list(trigger), ["pull_request"])
        self.assertEqual(self_check.flow(trigger["pull_request"]["paths"]), [
            ".github/actions/setup-ios/**", ".github/actions/setup-node-app/**", ".github/workflows/ios.yml",
            ".github/workflows/self-test-ios.yml", "tests/fixtures/ios/**"])

    def test_it_runs_the_fixture_with_and_without_npm(self) -> None:
        calls = parsed(SELF_TEST)["jobs"]
        self.assertEqual(list(calls), ["fixture", "fixture-npm"])
        for each in calls.values():
            self.assertEqual(each["uses"], "./.github/workflows/ios.yml")
            self.assertEqual(each["permissions"], {"contents": "read"})
        shared = {"fleet-ref": "${{ github.sha }}", "project": "Fixture", "working-directory": "tests/fixtures/ios"}
        self.assertEqual(calls["fixture"]["with"], shared)
        self.assertEqual({key: value for key, value in calls["fixture-npm"]["with"].items() if key != "bundle-files"}, {**shared, "npm": "true"})

    def test_the_npm_call_checks_a_file_only_its_install_writes(self) -> None:
        text = SELF_TEST.read_text(encoding="utf-8")
        self.assertIn("      bundle-files: |\n        public/npm.txt\n", text.split("\n  fixture-npm:\n")[1])
        package = json.loads((FIXTURE / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["scripts"], {"install": "node -p process.version > Fixture/public/npm.txt"})
        self.assertFalse((FIXTURE / "Fixture" / "public" / "npm.txt").exists())
        self.assertIn("Fixture/public/npm.txt\n", (FIXTURE / ".gitignore").read_text(encoding="utf-8"))

    def test_the_fixture_holds_what_every_app_must(self) -> None:
        self.assertTrue((FIXTURE / "Fixture" / "public" / "index.html").is_file())
        self.assertEqual(json.loads((FIXTURE / "capacitor.config.json").read_text(encoding="utf-8"))["appName"], "Fixture")


class DocsTest(unittest.TestCase):
    def section(self) -> str:
        return ADOPTING.read_text(encoding="utf-8").split("## iPhone app: build and tests\n")[1].split("\n## ")[0]

    def test_every_input_is_in_the_table(self) -> None:
        self.assertEqual(re.findall(r"^\| `([a-z-]+)` \|", self.section(), re.MULTILINE), list(inputs()))

    def test_runways_caller_lists_its_nine_files(self) -> None:
        self.assertIn("      bundle-files: |\n" + "".join(f"        {file}\n" for file in RUNWAYS_FILES), self.section())


if __name__ == "__main__":
    unittest.main()
