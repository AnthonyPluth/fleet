# Unified Pipelines 2: Shared Workflows Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** fleet ships one workflow for an app's checks, one for its iPhone app's tests, one for its TestFlight upload, and an image build that fits all three apps, with no app changed yet.

**Architecture:** `app-ci.yml` holds the jobs Runway, Waypoint and Darkroom each write by hand; two new commands (`fleet shard-tests`, `fleet ci-changes`) hold the logic, so it is tested in Python. Setup steps become composite actions in fleet that its workflows name as `$/.github/actions/<name>`. Every workflow and input is new and off by default, so the apps see minor releases and nothing else until phase 5.

**Tech Stack:** GitHub Actions, bash, Python 3.11 standard library, `unittest`, Vitest and XcodeGen in the fixtures.

**Spec:** [docs/unified-pipelines.md](../../unified-pipelines.md), tasks 3.1 to 3.6. It was written on 2026-12-22; where it no longer fits, [What the design gets wrong today](#what-the-design-gets-wrong-today) says what to do instead. Read both.

Read from the apps' `main` on 2026-12-25: Runway `f0965a7`, Waypoint `f90976d`, Darkroom `76c0510` (all on fleet v9.0.0), and fleet `b21c2c5`.

## Global Constraints

- One task, one pull request, one worktree from a fresh `origin/main`. Model: Opus at `xhigh` effort for every task.
- **No release here is a major.** Tasks 2 to 9 are `kind: added` with a `feat:` title, so minors; task 1 is `docs:`, a patch. No existing input, default, output, secret or status name changes. No app's file changes: not its workflows, `pyproject.toml`, Dockerfile or `ios/`.
- **No scan or check an app has today gets weaker.** [What covers each app's jobs](#what-covers-each-apps-jobs) is the list to check a task against.
- Secrets are declared one by one under `workflow_call.secrets` and passed by name, never `secrets: inherit`. Third-party actions are pinned by commit SHA with the version in a comment, at the SHAs fleet uses today.
- `app-ci.yml` checks the caller out into `app/` and fleet into `.fleet/`, as `checks.yml` does. The apps commit `.fleet/version`, which a checkout of fleet at the root would delete, and `ruff check .` would lint fleet's files.
- fleet's Python runs from `.fleet` as `python3 -E -s -m fleet_tools.cli` (`StandardLibraryFirstTest` holds it), behind the guard step. No comments or docstrings in Python; `fleet_tools` imports only the standard library.
- No workflow here has a `concurrency:` of its own. The callers do.
- Each new workflow gets a section in `docs/adopting.md` with its caller and a table of every input, and a test that the table lists them all, as `test_verify_workflow.py` has.
- Locally: the test modules the task names (`PYTHONPATH=tests poetry run python -m unittest <modules>`), then `make lint self-check workflows plugin` once. The full suite is CI's.

## Order

| # | Design | Task | Title (decides the release) | Starts after | Merges after |
| --- | --- | --- | --- | --- | --- |
| 1 | 3.6 | What a called job reads from an environment | `docs: record what a called job reads from an environment` | [the owner's step](#what-the-owner-does) | |
| 2 | 3.1 | Setup actions | `feat: add the shared setup actions` | now | |
| 3 | 3.2 | `fleet shard-tests` | `feat: add fleet shard-tests` | now | |
| 4 | 3.3 | `fleet ci-changes` | `feat: add fleet ci-changes` | now | |
| 5 | 3.5 | Image platforms and commit | `feat: let an app choose its image's platforms` | now | |
| 6 | 3.4 | `app-ci.yml`, the Python half | `feat: add app-ci.yml with the Python jobs` | 2, 3, 4 | 2, 3, 4 |
| 7 | 3.4 | `app-ci.yml`, the web half | `feat: add the web jobs to app-ci.yml` | 6 | 6 |
| 8 | 3.6 | `setup-ios` and `ios.yml` | `feat: add ios.yml` | 2 | 2 |
| 9 | 3.6 | `ios-testflight.yml` | `feat: add ios-testflight.yml` | 1, 8 | 1, 8 |

- **Task 1 goes first**, because its answer decides task 9's inputs. Tasks 2 to 8 don't depend on the answer, so they needn't wait if the owner's step takes a while.
- **Tasks 2 to 5 can be written in parallel.** They share `docs/adopting.md`, `AGENTS.md`'s layout list and `cli.py`, one line each.
- **Task 3.4 is two pull requests** because the Python half can be reviewed, and rejected, without the web half.

### What the apps see

Each merge is a release: Dependabot bumps the pins once it is three days old, and the sync opens `chore: fleet content vX.Y.Z` for the owner. Merging tasks 2 to 5 close together makes that one round instead of four. Three tasks touch something an app runs today:

- **Task 2:** `verify.yml` takes its steps from the new actions. Runway's "Verify flows" and both "Control smoke" workflows list their own caller file among their paths, so the bump that brings it runs it, and the gate stops the bump if it fails.
- **Task 5:** `docker.yml` passes one more build argument. Runway and Waypoint call it on `main` only, so no bump runs it first: the Self-test's build of the fixture image is what holds it.
- **Task 6:** `security-semgrep.sh` learns an option. Without it, its command stays the same, which a test pins.

### Nothing here has to be breaking

Two later changes would be. Neither is in this plan, and both come last, after phase 5:

- Making `security.yml`'s `fail-on-findings` default to true. Each app can pass it instead, which is what 5.1 does.
- Giving a called workflow a job that needs a permission its callers don't grant. `app-ci.yml` therefore fixes its ceiling at `contents: read` and `pull-requests: read` in task 6, and task 7 adds no more.

## What the design gets wrong today

| Design | Now | Do instead |
| --- | --- | --- |
| Composite actions "become fleet's", without saying how a called workflow names them. `./` would read the caller's checkout | Since July GitHub takes [`$/<path>`](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax): the repository and commit of the file it stands in, in a called workflow too, with no checkout. zizmor asks for it; fleet's pinned actionlint and `fleet checks workflows` both refuse it | `$/`, with one more ignore in `.github/actionlint.yaml` and support in the check (task 2) |
| No-comments runs in `lint`, and Waypoint has it "only in `make`" | Waypoint runs it in `feature-map`, on every change, because its paths include `frontend/src` and `docs/src` | It runs in `generated`, which always runs (task 6) |
| `generated` runs two make targets, with no word on setup | The targets go through Poetry, and Darkroom's tools import the app. Runway and Waypoint call theirs on the system Python today | `generated` sets up Poetry for all three (task 6) |
| Darkroom's `semgrep-rules` goes, since "Security scans" has the rules | True only while "Security scans" fails on a finding, which is the open question | An input that keeps the app's own rules blocking, on every change (task 6) |
| Vitest runs only affected tests on a small change, everywhere **(call)** | Darkroom runs them all and holds its thresholds on every pull request | A setting, `web-affected-tests`: on in Runway and Waypoint, off in Darkroom (task 4) |
| `coverage` proves the shards "after that kind" | Runway and Darkroom shard a second database, whose proof would be missing | It waits for both kinds and proves each (task 6) |
| Classes of 50 tests are split by default | Runway and Waypoint never split a class | `split-classes-from` defaults to 0, which is off; Darkroom passes 50 (task 3) |
| `docs-tests = true` is enough for Darkroom | `docs/openapi.json`, `docs/feature-map.json`, `docs/screenshots/` and `docs/design/web/` count as code there | A setting, `not-docs` (task 4) |
| Without `backend-only`, only a docs change skips anything | A change to `frontend/` alone skips the Python tests in Runway and Waypoint, and must not in Darkroom | A setting, `web-only`, empty by default (task 4) |
| One way to start Postgres | Darkroom passes server options the others don't | `postgres-options` (task 6) |
| Codecov runs off the way to the release | A caller waits for every job of a called workflow | The job can't fail the run and stops after 5 minutes (task 6). Open question 4 |
| `image-checks.yml` keeps Darkroom's path filter | The sandbox start and the version check are in `build` today, which runs on every pull request | In 5.4a they go in a job of `image-checks.yml` outside the filter |
| Darkroom's `web` runs `npm run check` like the others | Its `check` runs everything; the type check is `typecheck` | 5.4a renames the script. No input for one app |
| Shards 1 + 1 in Darkroom, 4 + 6 in Darkroom#855 | #855 is still open, and its lint steps conflict with `main`'s separate `python-lint` job | Task 3 covers what it does. Open question 5 |
| `python = "3.14"` for Runway and Waypoint, "what the image runs" | Both images have run 3.15 since 2026-11-16 | `python-version` is required and has no default. Open question 2 |

## What covers each app's jobs

"Same" is a call of a workflow that is already fleet's and keeps doing what it does. CodeQL is GitHub's default setup in all three and doesn't change. The reviews, the gate, cancel-on-close and the scheduled or manual callers (`agent-task`, `mining-tasks`, `review-mining`, `deep-scan-due`, `tidy-releases`, `fleet-sync`) are fleet's already and check no code, so they are left out.

### Runway

| Job today | Covered by |
| --- | --- |
| `changes` | `changes`, with the paths in `[tool.fleet.ci]` |
| `test` (sqlite): tests, coverage, JUnit, Codecov | `sqlite`, `coverage`, `codecov`: `sqlite-shards: 1`, `coverage-from: sqlite`, `coverage-floor: false` (Runway has no floor yet, Runway#655), `codecov: true` |
| `test` (postgres 1/3 to 3/3), `timings` | `postgres`: `postgres: "16"`, `postgres-shards: 3`, `timings` |
| `lint`: pip-audit with one exception, ruff, mypy, import-linter | `lint`, `audit-ignore` |
| `feature-map`: feature map, API contract | `generated` |
| `web`: type check, ESLint, Vitest, coverage, JUnit, build | `web`, `web-test`, `web-coverage`: `web-shards: 1` |
| `fleet-checks` | Same (`checks.yml`) |
| `build`, `publish` | Same (`docker.yml`); `publish` waits for `ok` |
| `scans` (Semgrep, npm audit, Trivy files and image, zizmor, Scorecard) | Same (`security.yml`) |
| `flows`, `docs`, `diff` | Same (`verify.yml`, `docs.yml`, `screenshot-diff.yml`) |
| iOS `build` | `ios.yml`: `bundle-files` with the nine `StoreEngine/` files |
| iOS `upload` | `ios-testflight.yml` |
| `preview` | The app's own `preview.yml` |

Not covered: nothing. Different: the tests run in parallel by class, not by module, so 5.3 first shows one green run that way.

### Waypoint

| Job today | Covered by |
| --- | --- |
| `changes` | `changes` |
| `test` (1 to 6), `timings` | `postgres`: `postgres: "16"`, `postgres-shards: 6`, its `tools/test_weights.json` |
| `coverage`: the proof, the floors | `coverage`: `coverage-from: postgres` |
| `codecov` | `codecov` |
| `lint`: pip-audit, ruff, mypy, import-linter | `lint` |
| `lint`: "Check every test runs in exactly one shard" | `coverage` proves it for the shards that ran, and fleet's tests prove the planner for 1 to 12 shards. `fleet shard-tests check` stays for `make shard-check` |
| `feature-map`: feature map, API contract, no-comments | `generated` |
| `web`, `web-test` (1 to 3), `web-coverage` | The same names: `web-shards: 3` |
| `fleet-checks`, `build`, `publish`, `scans`, `smoke`, `docs`, `diff` | Same |
| iOS `build`, `upload` | `ios.yml`, `ios-testflight.yml`: `npm: true`, `extensions` |

Not covered: nothing. Different: `changes` also runs on a push, since it works out the shard lists.

### Darkroom

| Job today | Covered by |
| --- | --- |
| `ci.yml` `changes` | `changes`: `not-docs`, `docs-tests` |
| `python`: tests, coverage floor | `sqlite`, `coverage`: `apt-packages`, `sqlite-shards`, `coverage-from: sqlite` |
| `python-postgres` | `postgres`: `postgres: "17"`, `database-url-variable: TEST_DATABASE_URL`, `postgres-options` with the settings only it passes (`wal_level`, `max_wal_senders`, `checkpoint_timeout`, `max_wal_size`, `min_wal_size`, `shared_buffers`, `autovacuum`, `log_checkpoints`) |
| `python-lint`: pip-audit, ruff, mypy, import-linter | `lint` |
| `python-lint`: no-comments | `generated` |
| `python-docs` | `docs-tests` |
| `generated` | `generated` |
| `semgrep-rules` | `semgrep-rules`: `semgrep-rules: darkroom darkroom_browser darkroom_init run.py` |
| `web`: type check, ESLint, Vitest with thresholds in Chromium, build | `web`, `web-test`, `web-coverage`: `web-shards: 1`, `web-browser: chromium`, `web-affected-tests` off |
| `fleet-checks`, `scans`, `single-image`, `smoke` | Same |
| `docker.yml` `changes` | The app's own, in `image-checks.yml` |
| `build`: version, image, `/healthz`, compose file | `docker.yml`: `smoke-port: 8000`, `compose-file`, `compose-env`, called on pull requests too |
| `build`: `/healthz` in the deployment sandbox; the image knows its version and commit | **No shared job.** The app's own `image-checks.yml`, on every pull request |
| `single` (seven legs) | **No shared job.** The app's own `image-checks.yml`, with its filter |
| `publish` | `docker.yml`: `platforms: linux/amd64` |

Stronger: today Darkroom publishes without waiting for `ci.yml`; `ok` makes it wait.

### Either answer on scan findings works

Whether a Semgrep or Trivy finding blocks a merge in every app is the owner's to answer (open question 1). It is set by `sarif-upload` and `fail-on-findings` on the "Security scans" call, which no task here touches, so both answers are a settings change in 5.1. `app-ci.yml` blocks on pip-audit in all three, as today, and on Darkroom's own Semgrep rules through `semgrep-rules`. If the answer is "block", 5.4a may drop that input, since "Security scans" then blocks on the same rules.

## Review Focus

- A shard's runner dies or is cancelled: `ok` isn't true and nothing is published (tasks 4, 6).
- A pull request edits its own `[tool.fleet.ci]` so that its tests are skipped: everything runs (task 4).
- A change to `docs/openapi.json` alone in Darkroom: the code's tests run, not only the docs' (task 4).
- A shard is left with no test, or an app has fewer classes than shards: the job fails and says to lower the count (task 3).
- TestFlight is started while a secret is missing: the first step names it, before anything is signed (task 9).

---

### Task 1: What a called job reads from an environment

**Files:**
- Throwaway, never merged: branch `claude/environment-reads-test` with `.github/workflows/throwaway-caller.yml` and `throwaway-called.yml`
- Modify, on this task's own branch: `docs/unified-pipelines.md` (the constraints), `docs/agent-review.md` ("The secrets' environment"), `changelog.d/`

GitHub's [how-to](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) says a called job's `environment` gives it that environment's secrets when the caller passes their names. Neither it nor the [`vars` reference](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts) says whether the job reads the environment's variables too. Both TestFlight uploads need both.

**Needs:** the environment `testflight-self-test` in fleet, from [the owner's step](#what-the-owner-does). An agent's session can't create it: GitHub's environment API is closed to it.

- [ ] **Step 1: The caller** runs on `push` to that branch only, with `permissions: {}`. Its one job calls `./.github/workflows/throwaway-called.yml` with `prefix: SELFTEST` and `SELFTEST_SECRET: ${{ secrets.SELFTEST_SECRET }}`.
- [ ] **Step 2: The called workflow** has two jobs with the same step, `in-environment` with `environment: testflight-self-test` and `outside` without. Each checks what it reads, every value being made up:

| Expression | `in-environment` | `outside` |
| --- | --- | --- |
| `vars.DEVELOPMENT_TEAM` | `SELFTEST01` | empty |
| `vars[format('{0}_BUNDLE_ID', inputs.prefix)]` | `org.example.selftest` | empty |
| `secrets.SELFTEST_SECRET` | not empty (print its length) | empty |

- [ ] **Step 3: Push, and read the run's log.** Expected: three values and three blanks. A value in `outside` means it is set for the whole repository, and the run proves nothing: ask the owner to remove that copy, and run it again.
- [ ] **Step 4: Record it** in both documents with the run's link, and in the description say which outcome it is:

| Outcome | What changes |
| --- | --- |
| **A.** All three are read | Task 9 as written. The owner re-enters nothing |
| **B.** The variables are empty, the secret isn't | Task 9 gets two required inputs, `development-team` and `bundle-id`, in place of the two `vars`. Before 5.5 the owner copies both variables, which aren't secret, to repository level in Runway and Waypoint. Template 4.3 passes them |
| **C.** Only the name built with `format` is empty | Task 9 reads a fixed name, `vars.BUNDLE_ID`. Before 5.5 the owner adds that variable to each app's `testflight` environment |
| **D.** The secret is empty | Task 9 isn't built, and each app keeps its `ios-testflight.yml` in `own`. Tell the owner too: moving the review secrets into an environment (`docs/adopting.md`) rests on the same behaviour |

The run is in one repository. That a workflow in another one reads the caller's environment too is checked by 5.5's first upload, whose first step names whatever is empty and stops there.

- [ ] **Step 5:** `make lint self-check`. Expected: pass. Delete the throwaway branch, and commit the documents.

### Task 2: Setup actions

**Files:**
- Create: `.github/actions/setup-python-poetry/action.yml`, `.github/actions/setup-node-app/action.yml`, `.github/actions/apt-packages/action.yml`, `tests/test_setup_actions.py`
- Modify: `.github/workflows/verify.yml`, `fleet_tools/checks/workflows.py`, `fleet_tools/self_check.py`, `.github/actionlint.yaml`, `Makefile` (zizmor also reads `.github/actions/`), `.github/dependabot.yml` (`directories: ["/", "/.github/actions/*"]`), `AGENTS.md` (the fleet-ref rule), `docs/adopting.md`
- Test: also `tests/test_verify_workflow.py`, `test_checks_workflows.py`, `test_self_check.py`

**Interfaces, produced:**

| Action | Inputs (default) |
| --- | --- |
| `setup-python-poetry` | `python-version` (required), `poetry-version` (`2.5.1`), `directory` (`.`), `cache-name` (`all`), `install-args` (none) |
| `setup-node-app` | `directory` (required), `node-version-file` (`.nvmrc`), `node-version` (none; wins over the file), `install` (`true`), `cache` (`true`), `browser` (none) |
| `apt-packages` | `packages` (none), `faketime` (`false`), `recommends` (`true`) |

The first two are the apps' own with `directory` added. The cache keys stay `poetry-<version>-<os>-py<python>` and `venv-<os>-py<python>-<cache-name>-<hash of poetry.lock>`, so `verify.yml` with `cache-name: verify` still finds its cache. `browser` is Darkroom's cached Playwright install, so `verify.yml` stops downloading the browser each time. `verify.yml` keeps its `if:` on each step, for a caller that sets up no Python or no Node. `apt-packages` is `verify.yml`'s script, its messages included, with `--no-install-recommends` when `recommends` is `false`.

**Rule, in `AGENTS.md` and `self_check.py`:** a reusable workflow names fleet's own action as `$/.github/actions/<name>`, always at the workflow's own commit. `./.github/actions/` there would run the caller's file, and a pinned `AnthonyPluth/fleet/.github/actions/…` would name a version. Calls of a workflow stay `./`, as `self-check` requires.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_setup_actions` | `test_the_inputs_and_their_defaults` | The table above |
| | `test_the_cache_keys_are_the_ones_verify_had` | The two key strings, exactly |
| | `test_no_input_reaches_a_script_through_an_expression` | No `${{` in any `run:` |
| | `test_every_nested_action_is_pinned` | `check_workflow(name, text, workflow=False) == []` for each |
| | `InstallTest`, moved from `test_verify_workflow` | Unchanged, and one case with `recommends: false` |
| `test_verify_workflow` | `test_its_setup_is_fleets_own_actions` | The three `$/` steps in order, `cache-name: verify`, no `uses:` but `actions/checkout` beside them, and one `run:` left, the target |
| | `test_the_other_defaults_are_unchanged` | Passes without a change |
| `test_checks_workflows` | `test_a_self_repository_reference_needs_no_pin` | `$/.github/actions/x` passes; `$/.github/actions/x@v1` is a problem |
| `test_self_check` | `test_a_reusable_workflow_names_fleets_actions_by_self_reference` | One error each for `./.github/actions/x` and a pinned `AnthonyPluth/fleet/.github/actions/x`; none for `$/` |

- [ ] **Step 2: Run the four modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement.** The actionlint ignore is that one message for `$/.github/actions/`: `'specifying action "\$/\.github/actions/[a-z-]+" in invalid format because ref is missing'`.
- [ ] **Step 4: Run the four modules, then `make lint self-check workflows plugin`.** Expected: pass, with no new zizmor ignore. Commit.
- [ ] **Step 5: On the pull request,** the Self-test's "Verify (fixture)" job passes: it installs the two packages and prints Python, Node and exiftool versions, as before.

A self-hosted runner needs version 2.336.0 or newer for `$/`. Say so in `docs/adopting.md`.

### Task 3: `fleet shard-tests`

**Files:**
- Create: `fleet_tools/shard_tests.py`, `fleet_tools/test_results.py`, `tests/test_shard_tests.py`, `tests/test_test_results.py`, `tests/fakes/unittest_parallel/`
- Modify: `fleet_tools/cli.py`, `AGENTS.md`, `docs/adopting.md`, `docs/drift.md`

**Interfaces, produced:**

```
fleet shard-tests run INDEX TOTAL --root DIR [--weights FILE] [--split-from N] [--ids-dir DIR] -- <unittest-parallel's arguments>
fleet shard-tests covered DIR --total N
fleet shard-tests check [TOTALS ...] --root DIR [--weights FILE] [--split-from N]
fleet shard-tests weights TIMINGS_DIR --to FILE
fleet shard-tests jobs
```

- `shard_tests.py`: `plan(suite: unittest.TestSuite, total: int, weights: dict[str, float], split_from: int) -> list[list[unittest.TestSuite]]`, `covered(directory: Path, total: int) -> list[str]`, `jobs(cpus: int) -> int`, which is `max(4, min(16, cpus))`.
- `test_results.py`: `JUnitResult` (reads `JUNIT_DIR`, `JUNIT_SUITE`) and `TimingResult` (reads `TIMINGS_DIR`), for unittest-parallel's `--result fleet_tools.test_results.<name>`.

Start from Waypoint's `tools/shard_tests.py` and the two result classes at `f90976d`. What differs:

- **`--root`.** The command runs from `.fleet` under the app's own Python. It changes to `--root` and puts it first on `sys.path` before importing `unittest_parallel`, whose spawned workers inherit both. A scratch run with unittest-parallel 1.8.6 on Python 3.14 and 3.15 confirmed this, with coverage and a result class.
- **Splitting.** With `split_from` above 0, a class of that many tests or more is dealt test by test, each with an equal part of the class's weight. A shard's tests of one class go back into one suite, so `setUpClass` runs once per shard.
- **An empty shard fails:** `shard 5 of 6 has no tests: lower the number of shards`.
- **The result classes** subclass `unittest.TextTestResult`, not unittest-parallel's class, so fleet stays standard library only, and both print failures. `TimingResult` takes `PHASES` and `ENDED` from the app's `tests.shared` when it has them, and leaves the phases empty when it hasn't.
- **`JUNIT_SUITE`** is the suite's name in the XML, `runway` and `waypoint` today. `app-ci.yml` passes the repository's name in lower case, so Codecov gets the reports it gets now.

- [ ] **Step 1: Write the failing tests.** Waypoint's `tests/test_shard_tests.py`, all 23 tests, and:

| Module | Test | Asserts |
| --- | --- | --- |
| `test_shard_tests` | `test_every_test_runs_once_for_one_to_twelve_shards_split_or_not` | Over a suite of 40 classes, one of 120 tests, with `split_from` 0 and 50 |
| | `test_no_class_is_split_by_default` | With 0, each class's ids are in one shard |
| | `test_a_split_class_is_one_suite_in_each_shard` | One suite for the class in a shard; `setUpClass` runs once in each |
| | `test_a_shard_with_no_tests_fails_and_says_what_to_do` | Exit 1 and the message above |
| | `test_covered_needs_the_number_of_shards_that_ran` | Three complete files that say 3, with `--total 4`, is a problem |
| | `test_the_run_starts_in_the_apps_root_before_the_library_is_imported` | The fake records `os.getcwd()` and `sys.path[0]` at import |
| | `test_jobs_follow_the_cpus` | 2 gives 4, 8 gives 8, 64 gives 16 |
| `test_test_results` | `test_the_junit_file_has_each_outcome` | One success, failure, error, skip and unexpected success, with the suite's name |
| | `test_a_failure_is_printed` | Its text is in the output, for both classes |
| | `test_timings_without_the_apps_phases` | `"phases": {}`, `"ended": 0`, and `fleet test-timings` reads the file |

- [ ] **Step 2: Run both modules.** Expected: they fail, no such module.
- [ ] **Step 3: Implement.** `unittest_parallel` is imported only inside `run`, through `importlib`, so mypy and every other command do without it.
- [ ] **Step 4: Run both modules and `make lint self-check`.** Expected: pass. Commit.
- [ ] **Step 5: Try it on the real suites,** without changing the apps: `check 1 6` against Waypoint's checkout and `check 1 4 --split-from 50` against Darkroom's, each under that app's Poetry environment. Expected: "every test runs exactly once" for each. Put the shard sizes it prints in the description.

### Task 4: `fleet ci-changes`

**Files:**
- Create: `fleet_tools/ci_changes.py`, `tests/test_ci_changes.py`, `tests/fixtures/ci-changes/` (file listings and what today's scripts decide)
- Modify: `fleet_tools/cli.py`, `AGENTS.md`, `docs/adopting.md`

**Interfaces, produced:**

```
fleet ci-changes decide --event NAME --files FILE --base DIR --head DIR --sqlite-shards N --postgres-shards N --web-shards N [--semgrep-rules]
fleet ci-changes docs-tests --root DIR
fleet ci-changes verdict
```

- `decide` reads `FILE` (one `status<TAB>path<TAB>previous path` per line, as the apps' scripts list it) and `[tool.fleet.ci]` in `--base`'s `pyproject.toml`. It appends one-line JSON outputs to `$GITHUB_OUTPUT`: `jobs` (the names of every job that must run), `web-tests` (`"all"` or the changed paths under `frontend/`), and `sqlite`, `postgres`, `web` (the shard numbers, `[1, 2, 3]`).
- `docs-tests` prints the test modules that name `docs` or a `.md` file, as Darkroom's `tools/ci_changes.py docs-tests` does.
- `verdict` reads `NEEDS` (`toJSON(needs)`) and prints each problem. It writes `ok=true` and exits 0, or `ok=false` and exits 1.

**Settings, in `[tool.fleet.ci]`.** A path ending in `/` is a directory; any other is one file.

| Key | Default | Means |
| --- | --- | --- |
| `web-only`, `backend-only` | none | Paths that can't affect the other half |
| `web-also` | none | Backend paths the web app's checks read |
| `web-affected-tests` | `false` | Run only the Vitest tests a change under `frontend/src/` can reach |
| `web-tests-all` | none | Paths that run every Vitest test anyway. `frontend/src/test/` always does |
| `docs-tests` | `false` | A documentation-only change runs the test modules that read documentation |
| `not-docs` | none | Paths under `docs/` that are not documentation |

**Everything runs when** the event isn't `pull_request`; the listing is empty or has 3,000 files; a path is under `.github/`; the base has no `[tool.fleet.ci]`; or `[tool.fleet]` differs between base and head, a file that doesn't parse counting as different. Documentation is `docs/` and the top-level `.md` files, less `not-docs`.

**Jobs:** always `generated`, and `semgrep-rules` with that flag; for the backend `lint`, `sqlite` and `postgres` (each with shards) and `coverage` (with either); for the web app, with shards, `web`, and `web-test` and `web-coverage` when all tests run; `docs-tests` for a documentation-only change where it is on.

- [ ] **Step 1: Capture today's decisions.** Run the scripts of Runway's and Waypoint's `changes` jobs, and Darkroom's `ci_changes.py`, on 25 made-up listings, among them a rename out of `frontend/`, a deleted component, `runway/static/` alone, `docs/openapi.json` alone, `poetry.lock` alone, a `.github/` file and 3,000 files. Commit listings and answers as the fixture.
- [ ] **Step 2: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_decisions_are_todays_in_each_app` | Every listing, under each app's settings, gives the captured answer |
| `test_a_change_to_fleets_settings_runs_everything` | `backend-only` widened in the head to cover the change: every job is wanted |
| `test_another_change_to_pyproject_follows_the_settings` | A dependency bump is backend only in Runway |
| `test_a_base_without_settings_runs_everything` | An app's own adoption pull request |
| `test_a_generated_file_under_docs_is_code_in_darkroom` | `docs/openapi.json` alone: `sqlite` and `web` wanted, `docs-tests` not |
| `test_without_affected_tests_every_vitest_test_runs` | One component changed, the setting off: `web-tests` is `"all"` |
| `test_a_shard_count_of_zero_leaves_its_job_out` | For each of the three counts |
| `test_an_unknown_key_is_refused` | Exit 2, naming it, so a typing mistake never skips tests |
| `VerdictTest`: `test_each_result_of_a_wanted_job` | `success` passes; `failure`, `cancelled` and `skipped` are each a problem naming the job |
| `test_an_unwanted_job_may_be_skipped_but_not_fail` | `skipped` passes, `failure` doesn't |
| `test_a_failed_changes_job_is_never_ok` | Whatever the others say, and when its `jobs` output is empty |

- [ ] **Step 3: Run the module.** Expected: it fails, no such module.
- [ ] **Step 4: Implement.** `verdict` takes the wanted names from `needs.changes.outputs.jobs`, so one list decides what runs and what must have passed.
- [ ] **Step 5: Run the module and `make lint self-check`.** Expected: pass. Commit.

### Task 5: Image platforms and commit

**Files:**
- Modify: `.github/workflows/docker.yml`, `.github/workflows/self-test.yml`, `tests/fixtures/docker/Dockerfile`, `docs/adopting.md`
- Test: `tests/test_docker_workflow.py`

**Interfaces, produced:** input `platforms` (string, default `linux/amd64,linux/arm64`), passed on both calls like `image`. A second build argument, `COMMIT=${{ github.sha }}`, on every build and push of either image.

- `platforms` must match `^linux/(amd64|arm64)(,linux/(amd64|arm64))?$`, checked in both jobs.
- QEMU is set up only when `platforms` contains `arm64`.
- `COMMIT` is passed on a pull request too, where `VERSION` still isn't: Darkroom's image checks its commit there.
- An image that declares no `ARG COMMIT` gets a warning from BuildKit, and its layers and tags don't change. `tidy-releases.yml` and the outputs are untouched.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_default_platforms_are_todays` | The input's default, and no `linux/` literal left in any step |
| `test_a_bad_platform_is_refused_in_both_jobs` | `linux/386`, `linux/amd64,`, `linux/amd64 --push` each exit 1 |
| `test_qemu_only_for_arm` | The `if:` of both setup steps |
| `test_the_same_arguments_reach_every_build` | `COMMIT` in all six; `VERSION` exactly where it is today; build and publish equal, so the push stays a cache hit |

- [ ] **Step 2: Run the module.** Expected: the new tests fail.
- [ ] **Step 3: Implement.** The fixture's Dockerfile takes `ARG COMMIT` and fails when it isn't 40 hexadecimal digits, so the Self-test proves that the argument arrives.
- [ ] **Step 4: In `docs/adopting.md`,** add the list Darkroom#785 asks for, the old publish beside fleet's: tags, labels, platforms, release title and notes are the same with `platforms: linux/amd64`. fleet also deletes untagged versions, which `cleanup: false` turns off.
- [ ] **Step 5: Run the module and `make self-check workflows`.** Expected: pass, no new zizmor ignore. Commit.

### Task 6: `app-ci.yml`, the Python half

**Files:**
- Create: `.github/workflows/app-ci.yml`, `tests/test_app_ci_workflow.py`, `tests/fixtures/app-ci/` (a small app: `pyproject.toml` with `[tool.fleet.ci]`, `poetry.lock`, a `Makefile` with the two generated checks, a package, tests that pass on SQLite and Postgres, one class of 60 tests, a Semgrep rule with its examples)
- Modify: `.github/scripts/security-semgrep.sh`, `.github/workflows/self-test.yml`, `.github/dependabot.yml` (the fixture's lockfile), `docs/adopting.md`, `docs/drift.md`, `AGENTS.md`

**Interfaces:**
- Consumes: `$/.github/actions/setup-python-poetry` and `apt-packages` (task 2); `fleet shard-tests` (task 3); `fleet ci-changes` (task 4).
- Produces: output `ok`; optional secret `CODECOV_TOKEN`; the job names below. The caller grants `contents: read` and `pull-requests: read`, and calls it once per run, since artifact names are per run.

| Input | Default | |
| --- | --- | --- |
| `python-version` | required | |
| `sqlite-shards`, `postgres-shards` | `0` | 0 runs no such job |
| `postgres` | none | The tag (`16`); required with `postgres-shards` |
| `postgres-options` | none | Extra server settings, one `name=value` per line, each `^[a-z_]+=[A-Za-z0-9._-]+$` |
| `database-url-variable` | `DATABASE_URL` | |
| `coverage-from` | none | `sqlite` or `postgres`; none measures no coverage |
| `coverage-floor` | `true` | `false` for an app with no `[tool.fleet.coverage]`. On without that table, the job fails |
| `split-classes-from`, `test-weights` | `0`, `tools/test_weights.json` | A weights file that isn't there is fine |
| `apt-packages`, `audit-ignore`, `semgrep-rules` | none | `audit-ignore`: one `<id> <package> <version>` per line |
| `codecov`, `timings` | `false` | |
| `working-directory`, `runs-on`, `fleet-ref` | as `checks.yml` | |

| Job | Does |
| --- | --- |
| `changes` | Checks every input against a pattern; checks out only `pyproject.toml` of the pull request's base and of its merge commit; lists the files with `gh api --paginate`; `fleet ci-changes decide` |
| `lint` | pip-audit, ruff, mypy, import-linter, each even after another failed |
| `sqlite`, `postgres` | One runner per shard, `fail-fast: false`, `TMPDIR=/dev/shm`, `--level class`, `fleet shard-tests jobs` processes; saves its ids, and its coverage and JUnit files when it is `coverage-from` |
| `coverage` | After both kinds: `covered` for each that ran, then combine, report to the summary, floor. With `timings`, `fleet test-timings` and a new weights file instead |
| `codecov` | Uploads both reports. `continue-on-error: true`, `timeout-minutes: 5`, and `result` doesn't need it |
| `generated` | `make feature-map-check`, `make api-contract-check`, `fleet no-comments`, each even after another failed |
| `docs-tests` | `python -m unittest` on the modules `fleet ci-changes docs-tests` prints |
| `semgrep-rules` | `security-semgrep.sh` with `SARIF_UPLOAD=false`, only the app's own rules, over the input's paths |
| `result` | `if: always()`; `fleet ci-changes verdict`; sets `ok` |

**Behaviour to pin:**
- `fleet shard-tests run` goes through the app's own Python: from `.fleet`, `"$APP/.venv/bin/python3" -E -s -m fleet_tools.cli shard-tests run … --root "$APP"`, with `APP` the app's directory under `app/`. Everything else of fleet's runs on the runner's `python3`.
- Every job but `changes` and `result` runs on `contains(fromJSON(needs.changes.outputs.jobs), '<its name>')`; `codecov` runs whenever the tests ran, passed or not.
- Postgres starts as Waypoint's "Start Postgres in the background" and "Wait for Postgres" do at `f90976d`, with four changes: the image is `mirror.gcr.io/library/postgres:<tag>`; the names and the label are `fleet-test-pg`; `PGDATA` is `/var/lib/postgresql/pgdata` on a tmpfs at `/var/lib/postgresql`, as in `docker.yml`, so Postgres 18 works too; and `postgres-options` come last, where the server lets them win.
- `audit-ignore` adds `--ignore-vuln <id>` only while `poetry.lock` holds that package at that version. Otherwise it prints a notice that the exception has ended.
- `security-semgrep.sh` gains `REGISTRY_PACKS` (default `true`). With `false` and no rule file it fails rather than scan with nothing.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_permissions_and_the_one_secret` | `{}` at the top; `pull-requests: read` on `changes` alone; `CODECOV_TOKEN` optional, read in `codecov` alone; no `inherit` |
| `test_no_concurrency_group` | At the top or on a job |
| `test_the_app_and_fleet_are_checked_out_apart` | `path: app` and `path: .fleet` in each job that uses both; no app step has fleet's files in its tree |
| `test_every_job_but_three_is_in_the_wanted_list` | The jobs in the file, less `changes`, `codecov` and `result`, are the names `ci_changes` can want |
| `test_the_result_needs_every_job_but_codecov` | |
| `test_a_bad_input_is_refused` | A database with no tag, an unknown `coverage-from`, an option `-c x=y`, an `audit-ignore` line with two fields: exit 1 each, naming the input |
| `test_postgres_that_never_starts_fails_with_its_log` | The wait script against a fake `docker`: exit 1, the log printed |
| `test_an_audit_exception_ends_with_its_version` | The step's script against two lockfiles: the option, then the notice |
| `test_the_apps_own_rules_block` | `security-semgrep.sh` with `REGISTRY_PACKS=false` calls Semgrep with `--error` and only `.semgrep/*.yml`; without a rule file it exits 1; without the variable its command is today's |
| `test_every_input_is_in_the_table` | `docs/adopting.md` |

- [ ] **Step 2: Run `test_app_ci_workflow` and `test_security_workflow`.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** with the caller for `docs/adopting.md`:

```yaml
  ci:
    permissions:
      contents: read
      pull-requests: read
    uses: AnthonyPluth/fleet/.github/workflows/app-ci.yml@<commit>   # vX.Y.Z
    with:
      python-version: "3.14"
      postgres: "16"
      postgres-shards: 6
      coverage-from: postgres
      codecov: true
      timings: ${{ inputs.timings || false }}
    secrets:
      CODECOV_TOKEN: ${{ secrets.CODECOV_TOKEN }}

  publish:
    needs: [ci, build]
    if: ${{ !cancelled() && needs.ci.outputs.ok == 'true' && needs.build.result == 'success' && needs.build.outputs.skip != 'true' }}
```

- [ ] **Step 4: Self-test.** One call on the fixture with `sqlite-shards: 1`, `postgres: "16"`, `postgres-shards: 2`, `coverage-from: sqlite`, `split-classes-from: 50`, `semgrep-rules: fixture`, and a job after it that fails unless `ok` is `true`. A pull request to fleet has no base with the fixture's settings the first time, so everything runs then.
- [ ] **Step 5: Run both modules and `make lint self-check workflows plugin`.** Expected: pass. Commit.
- [ ] **Step 6: Show that a failure is one.** On the pull request, push a commit that breaks one fixture test on Postgres, link the run (`ok` is `false`, Self-test fails), and revert it.

### Task 7: `app-ci.yml`, the web half

**Files:**
- Create: `tests/fixtures/app-ci/frontend/` (a small Vitest project with thresholds and a lockfile)
- Modify: `.github/workflows/app-ci.yml`, `self-test.yml`, `.github/dependabot.yml` (the fixture's lockfile), `docs/adopting.md`
- Test: `tests/test_app_ci_workflow.py`

**Interfaces:**
- Consumes: `$/.github/actions/setup-node-app` (task 2); `needs.changes.outputs.web-tests` and `web` (task 4).
- Produces: inputs `web-shards` (`0`: no web jobs), `node-version-file` (`.nvmrc`), `web-browser` (none). An app needs the npm scripts `check` (the type check only), `lint` and `build`.

| Job | Does |
| --- | --- |
| `web` | `npm run check`, `npm run lint`, `npx vitest related --run --passWithNoTests` on the changed files when not all tests run, `npm run build` (with `CODECOV_TOKEN` when `codecov`, for the bundle sizes) |
| `web-test` | One shard: `npx vitest run --coverage --shard=<n>/<total>`, a blob report, the four thresholds at 0, as Waypoint's |
| `web-coverage` | Merges the blobs with the app's own thresholds; saves `lcov.info` and `junit.xml` for `codecov` |

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_web_jobs_are_wanted_and_in_the_result` | Task 6's two list tests, now with the three |
| `test_only_the_build_step_and_codecov_read_the_token` | |
| `test_only_the_shards_drop_the_thresholds` | The four flags in `web-test` and nowhere else |
| `test_the_browser_is_installed_where_vitest_runs` | `browser` on `web`'s and `web-test`'s setup, not on `web-coverage`'s |
| `test_a_changed_path_is_never_an_option` | The affected-tests script with `["src/a b.ts"]` passes one argument; a path not under `src/` exits 1 |

- [ ] **Step 2: Run the module.** Expected: the new tests fail.
- [ ] **Step 3: Implement.** The Self-test's call gains `web-shards: 2`.
- [ ] **Step 4: Run the module and `make self-check workflows`.** Expected: pass. Commit.
- [ ] **Step 5: Show that the thresholds hold.** On the pull request, push the fixture with a threshold of 100, link the failing `web-coverage` run, and revert it.

### Task 8: `setup-ios` and `ios.yml`

**Files:**
- Create: `.github/actions/setup-ios/action.yml`, `.github/workflows/ios.yml`, `.github/workflows/self-test-ios.yml` ("Self-test iOS"), `tests/fixtures/ios/` (an XcodeGen project `Fixture`: one view, one test, `public/index.html`, `capacitor.config.json`, no package), `tests/test_ios_workflow.py`
- Modify: `fleet_tools/self_check.py` (both self-test files pass `fleet-ref`), `.github/workflows/merge-gate-caller.yml` (`workflow_run` also lists "Self-test iOS"; it isn't required), `docs/adopting.md`, `AGENTS.md`
- Test: also `tests/test_self_check.py`, `test_agent_review_workflow.py`

**Interfaces, produced:**
- `setup-ios`: inputs `directory` (`ios`), `npm` (`false`), `npm-cache` (`true`). In order: with `npm`, `$/.github/actions/setup-node-app` at Node 22; Xcode 27.2 and the check that its SDK is 27.x; XcodeGen 2.49.0 against its SHA-256; `xcodegen`. The apps' steps are word for word the same today, so take Runway's.
- `ios.yml`: inputs `project` (required, `^[A-Za-z][A-Za-z0-9]*$`), `npm` (`false`), `bundle-files` (none; one path per line), `working-directory`, `fleet-ref`. `contents: read`, no secret. `runs-on: xcode-27   # hosted: …`, 30 minutes.

`ios.yml` picks the simulator with the apps' script, tests unsigned, then checks the built app holds `public/index.html`, `capacitor.config.json` and each of `bundle-files`. The Xcode version and the runner's label are fleet's, not inputs, so a new Xcode is one change here.

The self-test is a file of its own because it needs a Mac: with `paths:` on the iOS files, other pull requests never wait for one.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_newest_numbered_iphone_is_picked` | The step's script on a made-up `simctl` listing with "iPhone Duo", iOS 26.5 and 27.2: an iPhone 17 on 27.2 |
| `test_no_simulator_fails_and_says_so` | Exit 1, the message |
| `test_a_file_missing_from_the_bundle_fails` | The check's script on a directory without `StoreEngine/engine.js`: exit 1, the file named |
| `test_a_path_out_of_the_bundle_is_refused` | `../x` and `/x` in `bundle-files`: exit 1 |
| `test_xcodegen_is_checked_against_its_sum` | The SHA-256, and `shasum -c` before `unzip` |
| `test_the_runner_and_the_xcode_agree` | `xcode-<n>` in the workflow is the major version in the action |
| `test_both_self_tests_pass_the_fleet_ref` (`test_self_check`) | A call in `self-test-ios.yml` without it is one error |
| `test_the_gate_listens_to_the_ios_self_test_and_doesnt_require_it` (`test_agent_review_workflow`) | The two lists |

- [ ] **Step 2: Run the three modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** then run them and `make lint self-check workflows plugin`. Expected: pass. Commit.
- [ ] **Step 4: On the pull request,** "Self-test iOS" builds the fixture and passes. Link the run. `npm: true` isn't exercised there: 5.5 is its first run.

### Task 9: `ios-testflight.yml`

**Files:**
- Create: `.github/workflows/ios-testflight.yml`, `tests/test_ios_testflight_workflow.py`, `tests/fakes/apple/` (`security`, `xcodebuild`, `xcrun`, `gh`)
- Modify: `docs/adopting.md`, `docs/drift.md`

**Interfaces:**
- Consumes: `$/.github/actions/setup-ios` (task 8); task 1's outcome. This is outcome A.
- Produces: inputs `project` (required), `prefix` (required, `^[A-Z][A-Z0-9]*$`), `npm` (`false`), `extensions` (none; one per line, `share` or `widgets`), `environment` (`testflight`), `fleet-ref`. Secrets by name: `IOS_DIST_CERT_P12_BASE64`, `IOS_DIST_CERT_PASSWORD`, `IOS_PROVISIONING_PROFILE_BASE64`, `APP_STORE_CONNECT_KEY_ID`, `APP_STORE_CONNECT_ISSUER_ID`, `APP_STORE_CONNECT_KEY_P8_BASE64` (required), `IOS_SHARE_PROFILE_BASE64`, `IOS_WIDGETS_PROFILE_BASE64` (optional). Variables from the environment: `DEVELOPMENT_TEAM`, `<prefix>_BUNDLE_ID`.

One job, so one approval, with Waypoint's steps in their order. What differs:

- It runs only on `refs/heads/main` and never for `pull_request` or `pull_request_target`, whatever the caller says, as `docker.yml`'s publish does.
- The first step names every missing secret and variable, the two profiles only when `extensions` names them.
- `setup-ios` gets `npm-cache: false`: the job that signs reads no cache another branch could write, as in Waypoint.
- Xcode gets `<prefix>_BUNDLE_ID`, `<prefix>_PROFILE_NAME`, and `<prefix>_SHARE_PROFILE_NAME` and `<prefix>_WIDGETS_PROFILE_NAME` for the extensions. Waypoint's project reads these. Runway's must read `RUNWAY_PROFILE_NAME`, which is 5.5's change there.
- A profile's UUID and name are read with `plistlib`, so the script can be tested on Linux.
- Each secret is in the `env:` of the step that uses it, never the job's.

- [ ] **Step 1: Write the failing tests,** running the steps' scripts against the fakes, which record their arguments:

| Test | Asserts |
| --- | --- |
| `test_it_runs_only_on_main_and_never_for_a_pull_request` | The job's `if:` |
| `test_each_missing_name_is_listed_before_anything_is_signed` | Two missing: exit 1, both named; the step is first and has no `uses:` before it |
| `test_a_profile_is_required_only_with_its_extension` | None, `share`, both |
| `test_an_unknown_extension_is_refused` | `watch`: exit 1 |
| `test_the_archive_gets_the_apps_names` | `RUNWAY_BUNDLE_ID=…`, `RUNWAY_PROFILE_NAME=…`, no `SHARE`; with both extensions Waypoint's five settings |
| `test_the_export_options_name_each_bundle` | The plist for none and for both: `<id>`, `<id>.share`, `<id>.widgets` |
| `test_a_release_tag_that_is_no_version_stops_the_build` | `nightly`: exit 1 |
| `test_the_keychain_goes_whatever_happened` | The last step is `if: always()` and passes when nothing was made |
| `test_no_secret_is_in_an_expression_in_a_script_or_in_the_jobs_env` | |

- [ ] **Step 2: Run the module.** Expected: it fails, no such file.
- [ ] **Step 3: Implement,** then run it and `make lint self-check workflows plugin`. Expected: pass, and no zizmor ignore the apps' files don't carry. Commit.
- [ ] **Step 4: Say what isn't verified:** nothing here signs or uploads, since fleet has no certificate. 5.5's first approved upload in Waypoint is the proof, and its old workflow comes back by reverting that pull request.

---

## What the owner does

| When | Step |
| --- | --- |
| Before task 1 | In fleet, make an environment with two variables and a secret, all made up. Five commands, below, or Settings, Environments |
| After task 1, only on outcome B or C | Before 5.5: add the variables its table names in Runway and Waypoint |
| Before 5.1 | Answer open question 1 |
| Before 5.2 and 5.3 | Answer open question 2 |
| Each release | Merge the three `chore: fleet content vX.Y.Z` pull requests, as now |

```
gh api -X PUT repos/AnthonyPluth/fleet/environments/testflight-self-test
gh variable set DEVELOPMENT_TEAM --repo AnthonyPluth/fleet --env testflight-self-test --body SELFTEST01
gh variable set SELFTEST_BUNDLE_ID --repo AnthonyPluth/fleet --env testflight-self-test --body org.example.selftest
gh secret set SELFTEST_SECRET --repo AnthonyPluth/fleet --env testflight-self-test --body made-up-value
gh api repos/AnthonyPluth/fleet/environments/testflight-self-test --jq .name
```

No reviewers, no wait timer, no branch rule. Expected from the last one: `testflight-self-test`. It can be deleted once task 1 is merged. Nothing changes in the apps' own `testflight` environments.

## Open questions

1. **Do scan findings block merges in all three apps?** Recommended: yes, with the upload on, as the design says. This plan works with either answer.
2. **Runway and Waypoint test on Python 3.14 and ship 3.15.** Dependabot moved both images on 2026-11-16 (Runway#612, Waypoint#725), while CI, mypy and ruff stayed. Recommended: move the tests to 3.15 in a small pull request in each app before 5.2 and 5.3, so that the move changes one thing at a time.
3. **Darkroom's `python-lint` fails on `main`** over the Pillow advisory Runway accepted in Runway#766, and Darkroom#888 merged with it red. Recommended: the same exception there now, tied to Pillow 13.0.0 (nothing in Darkroom uses `ImageMath` either), which becomes `audit-ignore` in 5.4a. Accepting it is the owner's decision. Until then no Darkroom pull request that changes code passes its gate, 5.1's included. "Security scans" fails there too, over CVE-2026-97050 in the pinned Syncthing, which this plan doesn't touch.
4. **Waypoint's release waits a little longer,** for `changes` and `result`, and for up to five minutes if Codecov hangs. Recommended: accept it. The alternative is a second path through the workflow for pushes.
5. **Darkroom#855 (test shards) is open since 2026-12-18.** Recommended: rebase and merge it. Darkroom's Postgres tests took 23 minutes on one runner today, and 5.4a, which replaces its script, comes after most of phases 3 to 5.

## Afterwards

Phase 4 renders these callers from `[tool.fleet]`; its template passes the counts as inputs and leaves the paths where `fleet ci-changes` reads them. What each app needs before its 5.x pull request, beyond the design's list: Runway, `RUNWAY_PROFILE_NAME` in `ios/project.yml`; Waypoint, a runner of 2.336.0 or newer if `RUNS_ON` names one of its own; Darkroom, `check` as the type check alone, `VERSION` and `COMMIT` in its Dockerfile, and `image-checks.yml` with the unfiltered job.
