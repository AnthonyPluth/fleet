# Unified Pipelines 3: Generated Callers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** an app's workflow files are written by fleet from its `[tool.fleet]` settings, kept right by `fleet drift` and updated by the content sync, with no app changed yet.

**Architecture:** A new command, `fleet workflows`, fills plain text templates from checked settings. `fleet sync` runs it, `fleet drift` compares its result with the app's files, and `sync.yml` learns to push a change to them. It does nothing until an app has a `[tool.fleet.workflows]` table, so every task here is invisible to the apps until phase 5.

**Tech Stack:** Python 3.11 standard library, `unittest`, GitHub Actions, bash.

**Spec:** [docs/unified-pipelines.md](../../unified-pipelines.md), tasks 4.1 to 4.3. Where the code as built, or the apps as they are now, don't fit it, [Departures from the design](#departures-from-the-design) says what to do instead. Read both.

Read from the apps' `main` on 2027-01-01: Runway `5906eff`, Waypoint `b5419b0`, Darkroom `e8211ba` (all on fleet v9.2.0), and fleet `f07a4d4`.

## Global Constraints

- One task, one pull request, one worktree from a fresh `origin/main`. Model: Opus at `xhigh` effort for every task.
- **No release here is a major.** No existing input, default, output, secret, permission or status name changes, and no `AGENTS.md` block. No app's file changes.
- **An app without `[tool.fleet.workflows]` sees nothing:** `fleet sync`, `fleet drift` and `sync.yml` do for it exactly what they do today. Each task that touches one of them has a test for that.
- **A setting can't add a step, a trigger, a permission or an expression.** Every value is checked against a pattern before it is written, an unknown key is refused (exit 2, naming it), and no value may hold `${{`, a line break or a character outside printable ASCII.
- **The renderer holds no default of its own.** A key the app doesn't set is an input that isn't written, so each default stays in one place, the called workflow.
- `fleet_tools` imports only the standard library, on Python 3.11. No comments or docstrings in Python. Templates may carry the short comments the documented callers have.
- A called workflow's combinations (`coverage-from` without shards, and the like) are judged by that workflow's own first step, in seconds. The renderer doesn't repeat those rules; the tests feed it each fixture's values.
- Locally: the test modules the task names (`PYTHONPATH=tests poetry run python -m unittest <modules>`), then `make lint self-check workflows plugin` once. The full suite is CI's.

## Order

| # | Design | Task | Title (decides the release) | Kind | Starts and merges after |
| --- | --- | --- | --- | --- | --- |
| 1 | 4.1 | `fleet workflows`, and the six callers with nothing to set | `feat: generate an app's workflow callers` | added, minor | |
| 2 | 4.1 | Drift and sync | `feat: sync the generated callers and check them for drift` | added, minor | 1 |
| 3 | 4.1 | The gate and cancel-on-close | `feat: generate the merge gate's caller` | added, minor | 1 |
| 4 | 4.1 | The review and the scans | `feat: generate the review and scan callers` | added, minor | 1 |
| 5 | 4.1 | Smoke, docs, screenshots, tidy | `feat: generate the smoke, docs, screenshot and tidy callers` | added, minor | 1 |
| 6 | 4.2 | The content sync writes workflows | `feat: let the content sync change generated workflows` | added, minor | 2 |
| 7 | 4.3 | The image pipeline's caller | `feat: generate the Docker image caller` | added, minor | 3, 5 |
| 8 | 4.3 | The iOS caller | `feat: generate the iOS caller` | added, minor | 3 |
| 9 | 4.3 | Adopting fleet through settings | `docs: describe adopting fleet through settings` | changed, patch | 4, 6, 7, 8 |
| 10 | 4.3 | The TestFlight caller | `feat: generate the TestFlight caller` | added, minor | 8, plan 2's task 9, [decision 1](#decisions-for-the-owner) |

- **Task 10 is last and nothing waits for it.** Its reusable workflow doesn't exist yet, and the apps keep their own file meanwhile.
- **Tasks 3, 4, 5 and 8 can be written in parallel,** and 6 beside them. Each adds a template to one list and regenerates the same fixtures, so the second to land merges `main` in and runs `fleet workflows` on the fixtures again. Merge them one at a time.
- **What phase 5 needs:** 5.1 needs tasks 1 to 6, 5.2 to 5.4 need 7, 5.5 needs 8. Each in a release that the app's pins and `.fleet/version` are both at.

### What the apps see

Each merge is a release, so Dependabot opens a bump three days later and the sync its content pull request. Merging tasks 1 to 5 close together makes that one round. Nothing else changes for an app: the new command, the new keys and the new inputs are all unused.

### Nothing here has to be breaking

The command, the settings tables, `sync.yml`'s `environment` and `ios.yml`'s `build-settings` are additions that do nothing unless asked for. No app has any of the tables `workflows`, `ci`, `image`, `security`, `review`, `smoke`, `docs` or `ios` today, so refusing an unknown key in them breaks no one. From task 2's release on, renaming or removing a settings key is a major ([release.md](../../release.md#what-a-version-number-promises)), and so is removing a generated file that a merge gate requires: get the names right now.

## Departures from the design

| # | Design | Now | Do instead |
| --- | --- | --- | --- |
| 1 | The note at the top of a generated file carries fleet's version | Then every release changes every generated file, and the App needs its Workflows permission for each content pull request. The design itself wants that permission "asked for only when a workflow changed" | The note names no version; the pins in the file do. A release that changes no template changes no workflow |
| 2 | `fleet drift` "renders at the version in `.fleet/version`" | On Dependabot's bump, `checks.yml` runs the new fleet over the old content. Old templates filled by the new code would fail as soon as the code changes | For content at another version, `drift` runs that version's own `fleet workflows --check`, taken from its tag (task 2) |
| 3 | The gate listens to `CodeQL`, with Darkroom's `if:` clause, in every app | The clause has never let a run through. It asks for a run named "CodeQL", and GitHub names those runs "PR #123". Of 113 CodeQL runs on Darkroom's pull requests since 17 December, 102 started one gate run, which was skipped | Don't listen to it, as in Runway and Waypoint. The gate's script already waits up to ten minutes for CodeQL, and the code scanning app's check wakes it |
| 4 | The caller leaves `CodeQL` out of the required list for a fork | `merge-gate.sh` does that itself now, on every trigger | A plain list. Darkroom's expression goes |
| 5 | `docker.yml`, `security.yml` and `tidy-releases.yml` in all apps, from `[tool.fleet.workflows]` alone | Each needs values only its own table has | `docker.yml` and `tidy-releases.yml` come with `[tool.fleet.image]`, `security.yml` with `[tool.fleet.security]`. So Darkroom gets `tidy-releases.yml` in 5.4a, not 5.1. Before that its releases run in another concurrency group, which `tidy-releases.yml` wouldn't wait for |
| 6 | Waypoint's TestFlight upload becomes fleet's, with `extensions` | Since 30 December it has two switches for hidden test builds, a job that builds Python for the phone, and steps that change `Info.plist` and check the signed app. Plan 2's task 9 covers none of that | It stays Waypoint's own. No `extensions` setting. Decision 1 |
| 7 | (not there) | Waypoint has a new workflow, `ios-phone.yml`, with jobs of its own, which the gate doesn't listen to today | It stays Waypoint's own, and the generated gate listens to it |
| 8 | Waypoint's `ios.yml` needs only `npm` | It now builds its tests with `WAYPOINT_MODEL_TEST=MODEL_TEST`; without it some tests don't compile, so fewer would run | A new input on fleet's `ios.yml`, `build-settings` (task 8). Its new check for `PrivacyInfo.xcprivacy` is a line of `bundle-files` |
| 9 | The setup actions' copies leave every app | Waypoint's two own iOS workflows use `.github/actions/setup-node-app` | Waypoint keeps that one copy |
| 10 | Settings as in the design's examples | They miss values the apps pass today | More keys, in [Settings](#settings). Among them `sarif-upload`, `fail-on-findings` and `scorecard`, so either answer to the design's open question is a settings change |
| 11 | The App gets its Workflows permission "before 5.1" | 5.1 to 5.5 are pushed by sessions, not by the App | It is needed later, in one place: [What the owner does](#what-the-owner-does) |
| 12 | Cancel-on-close joins the groups of "the generated files" | Today each app lists only some: no docs, iOS or screenshot run is cancelled | The design's rule, so those runs stop too when a pull request closes. A merge starts `main`'s own |

## Settings

| Table | Keys | Makes |
| --- | --- | --- |
| `[tool.fleet.workflows]` | `own`, `gate-required`, `gate-ignored`, `cancel-groups`, `runner-variable`, `sync-environment` | The core: `agent-review.yml`, `agent-task.yml`, `cancel-on-close.yml`, `deep-scan-due.yml`, `fleet-sync.yml`, `merge-gate.yml`, `merge-gate-threads.yml`, `mining-tasks.yml`, `review-mining.yml`. Without this table, nothing is generated whatever else is set |
| `[tool.fleet.ci]` | The seven keys it has, and `python`, `sqlite-shards`, `postgres-shards`, `web-shards`, `postgres`, `postgres-options`, `database-url-variable`, `coverage-from`, `coverage-floor`, `split-classes-from`, `test-weights`, `apt-packages`, `audit-ignore`, `semgrep-rules`, `node-version-file`, `web-browser`, `codecov` | Nothing alone; `docker.yml` needs it |
| `[tool.fleet.image]` | `name` (required), `smoke-port`, `smoke-env`, `smoke-postgres`, `platforms`, `on-pull-requests`, `checks`, `compose-file`, `compose-env` | `docker.yml`, `tidy-releases.yml` |
| `[tool.fleet.security]` | `code-paths`, `semgrep-paths` (both required), `image-paths`, `image-ignore-file`, `sarif-upload`, `fail-on-findings`, `scorecard` | `security.yml` |
| `[tool.fleet.review]` | `generated`, `second-review-paths` | Nothing alone; `agent-review.yml` reads it |
| `[tool.fleet.smoke]` | `name`, `make-target`, `paths` (all required), `timeout-minutes`, `poetry-install-args`, `apt-packages` | `smoke.yml` |
| `[tool.fleet.docs]` | `paths`, `make-target`, `npm-lockfiles`, `browser` | `docs.yml`. An empty table is enough |
| `[tool.fleet.screenshots]` | As today | `screenshot-diff.yml`, from its `dir` |
| `[tool.fleet.ios]` | `project` (required), `icon`, `npm`, `bundle-files`, `build-settings` | `ios.yml` |

- Paths are written as in `[tool.fleet.ci]` today: one ending in `/` is a directory, any other is one file. `second-review-paths` and `generated` in `[tool.fleet.review]` are the reviewer's globs, as now. `audit-ignore` is the design's list of `id`, `package` and `version`.
- **`own` wins.** A file named there is never written, whatever its table says. That is how an app moves one file at a time, and how it gets out of a wrong template while fleet is fixed.
- **Each task adds the `[tool.fleet.ci]` keys it reads to the list in `fleet_tools/ci_changes.py`,** in the same pull request. Without that, `fleet ci-changes` refuses the app's settings and its checks fail.

### What each app will set

The fixtures in `tests/fixtures/callers/` hold these, with the values from the app's workflow files at the commits above. This is the state after phase 5. Until a task adds a file's template, the fixtures have that file cut down and in `own`, as an app in the middle of its move does; the task takes it out and adds its table.

| | Runway | Waypoint | Darkroom |
| --- | --- | --- | --- |
| `workflows` | `own`: `preview.yml`, `ios-testflight.yml`; `gate-ignored`: `Preview` | `own`: `ios-phone.yml`, `ios-testflight.yml`; `runner-variable`: `RUNS_ON` | `own`: `image-checks.yml` |
| `ci`, Python | 3.14; SQLite 1 shard, Postgres 16 on 3; coverage from SQLite, `coverage-floor = false`; `codecov`; `audit-ignore` | 3.14; Postgres 16 on 6; coverage from Postgres; `codecov` | 3.15; SQLite 4, Postgres 17 on 6 with its eight `postgres-options`; `split-classes-from = 50`; `TEST_DATABASE_URL`; coverage from SQLite; four `apt-packages`; `audit-ignore`; `semgrep-rules` |
| `ci`, web | `web-shards = 1` | `web-shards = 3` | `web-shards = 1`, `web-browser = "chromium"`, `node-version-file = "frontend/.nvmrc"` |
| `ci`, paths | `tests/fixtures/ci-changes/` has each app's, for all three | | |
| `image` | Two `smoke-env` | `smoke-postgres = "postgres:16"`, two `smoke-env` | `smoke-port = 8000`, `platforms = ["linux/amd64"]`, `on-pull-requests = true`, `checks = "image-checks.yml"`, `compose-file`, `compose-env` |
| `security` | Its two path lists | Its two path lists | Its two path lists, two more `image-paths`, `image-ignore-file`, `sarif-upload = false`, `scorecard = false` |
| `review` | Two more `generated`; today's paths | One more `generated`; today's paths | Today's paths |
| `smoke` | "Verify flows", `--only main` | "Control smoke", 20 minutes | "Control smoke", 20 minutes, two packages |
| `docs` | Empty | `docs-site`, two lockfiles, `chromium`, four more paths | None |
| `screenshots` | There | There | There, so the file is new |
| `ios` | Nine `bundle-files` | `npm`, `PrivacyInfo.xcprivacy`, one `build-settings` | None |

### What changes in the files an app has today

Compared as parsed YAML, without comments. Anything else a comparison shows is a mistake in a template.

| File | Difference |
| --- | --- |
| `agent-review`, `agent-task`, `mining-tasks`, `review-mining`, `fleet-sync`, `merge-gate-threads` | None: the three apps' files are the same today |
| Every caller | No `defaults: run: shell: bash`, which a file that only calls workflows doesn't need |
| `deep-scan-due` | One day for all, the 2nd (Runway's is the 3rd). New in Darkroom, which has the labels and the `AGENTS.md` section |
| `merge-gate` | The order of the names. Waypoint also listens to "iOS phone backend". Darkroom loses the two CodeQL expressions and `auto-ready: true`, which is the default, and ignores "Screenshot diff" |
| `cancel-on-close` | The groups of every generated file that has one per pull request |
| `security` | The same paths as a regex in one form. Darkroom's second call is folded into the first |
| `verify.yml`, `control-smoke.yml` | Become `smoke.yml`, in the group `smoke-<number>`. The workflow keeps its name |
| `screenshot-diff`, `tidy-releases`, `docs` | None. The first two are new in Darkroom (5.1 and 5.4a) |
| `docker`, `ios`, Darkroom's `ci` | Replaced: plan 2's [What covers each app's jobs](2026-12-25-unified-pipelines-2-shared-workflows.md#what-covers-each-apps-jobs) |

The long comments in today's callers say why the owner chose a value. Each 5.x pull request moves the ones still true into `pyproject.toml`, above the setting.

### What stays the app's, and why

| App | Kept | Why |
| --- | --- | --- |
| Runway | `preview.yml` | Only Runway has previews |
| | `ios-testflight.yml`, until decision 1 | fleet's doesn't exist yet |
| Waypoint | `ios-phone.yml` | Puts Python and the app's backend inside the iPhone app and tests that. No other app has it |
| | `ios-testflight.yml` | Departure 6 |
| | `.github/actions/setup-node-app` | Those two use it. `setup-python-poetry` goes in 5.2 |
| Darkroom | `image-checks.yml`, from 5.4a | The seven `single` legs, the sandbox start and the version check test Darkroom's browser, leases and Syncthing. `tools/ci_changes.py` stays as its path filter |
| Each | `dependabot.yml`, `CODEOWNERS`, `.pre-commit-config.yaml` | They differ for a reason (#161). Dependabot's fleet group is what moves the generated files' pins |

During the move, a file that hasn't had its turn is in `own` too: `docker.yml` and `ios.yml`, and Darkroom's `ci.yml`.

## The gate while an app moves over

The three rulesets require one status, "Merge gate", and the gate counts **workflow** names. (Darkroom's also asks for CodeQL's results, which no file here touches.) So job and status names may change, and these three things must not:

| What | How it holds |
| --- | --- |
| The gate requires `Docker image`, `Security scans` and `CodeQL` in every app, plus `gate-required` | Constants in the template, which don't depend on which files are generated |
| The gate wakes for every workflow a pull request starts | The list comes from the `name:` and `on:` of every file in `.github/workflows/`, generated or in `own`, sorted by name. Moving `docker.yml` or `ios.yml` from `own` to generated leaves `merge-gate.yml` byte for byte as it was, since both keep their names (task 3 has the test) |
| The gate runs from `main`, so a pull request can't delete a workflow `main` still requires | `fleet workflows` refuses a required name that no file has, or whose file has a path filter. That catches a list that disagrees with the files. The order over several merges is the design's: 5.4a keeps a "CI" that passes, 5.4b drops it from `gate-required`, 5.4c deletes the file |

`iOS` changes its status from `iOS build and tests` to `iOS build and tests / Build and test`. Nothing names that status.

## Review Focus

- Dependabot moves only the pins while the content is a release behind: `fleet drift` passes, and a hand edit in the same file still fails (task 2).
- A pull request puts `${{ secrets.X }}` or a line break into a setting: refused, and no file is written (task 1).
- `docker.yml` moves from `own` to generated: neither of the gate's lists changes (task 3).
- The App has no Workflows permission when a release changes a template: the sync's run fails and says what to do, and opens no half-updated pull request (task 6).
- Darkroom's own image checks fail on `main`, or never run: nothing is published (task 7).

---

### Task 1: `fleet workflows`

**Files:**
- Create: `fleet_tools/callers.py`, `fleet_tools/caller_settings.py`, `fleet_tools/workflow_templates/` (`agent-task`, `deep-scan-due`, `fleet-sync`, `merge-gate-threads`, `mining-tasks`, `review-mining`, each `.yml`), `tests/test_callers.py`, `tests/test_caller_settings.py`, `tests/fixtures/callers/{runway,waypoint,darkroom}/` (`pyproject.toml`, the app's own workflow files cut down to a name, triggers and one job, and the rendered files)
- Modify: `fleet_tools/cli.py`, `AGENTS.md` (the layout, one line), `docs/adopting.md`

**Interfaces, produced:**

```
fleet workflows [--root DIR]           write the generated files; print each change
fleet workflows --check [--root DIR]   write nothing; exit 1 naming each file that differs
```

- `callers.py`: `Pin(commit: str, version: str)`; `render(root: Path, conf: config.Config, pin: Pin) -> dict[Path, str]`; `plan(root: Path, pin: Pin) -> dict[Path, str | None]`, where `None` deletes; `write(root: Path, planned: dict[Path, str | None]) -> list[str]`; `check(root: Path) -> list[str]`; `CALLERS`, one entry per template: the file, the table it needs (`None` for the core) and the group a closed pull request cancels.
- `caller_settings.py`: one frozen dataclass per table, `load(conf: config.Config) -> Settings`.
- **`--check`'s arguments, exit codes and one line per problem never change,** because a newer fleet runs an older one's (task 2).

**Behaviour to pin:**
- The note, the first line of every generated file: ``# generated by `fleet workflows` from [tool.fleet] in pyproject.toml; change the settings there or the template in fleet, not this file: `fleet drift` fails on any change``
- A template has three constructs and no others: `%%name%%` inside a line; a line that is only `%%name%%`, which becomes that setting's lines at its indentation; and `%%if name%%` to `%%end%%` on lines of their own.
- **The pin:** writing takes the one pin in the app's workflows, and `.fleet/version` where there is none. Pins that disagree are refused, in `sync-plan`'s words. `--check` instead takes each file's own pin, which must be one within the file.
- **A file is written** over whatever is there, unless it is in `own`. **A file is deleted** only if it starts with the note and is no longer generated.
- **A problem:** an `own` entry with no file; an `own` file that still starts with the note; a file that is neither generated nor in `own`.
- Everything is rendered before anything is written.
- **`runner-variable`** becomes the expression the docs' callers pass as `runs-on`, with that name in place of `RUNS_ON`, in every call of a workflow that takes `runs-on` except `screenshot-diff`, as Waypoint has it today. None of these six takes it, but every later template does, so the setting and its test come first.
- No template names a third-party action. `deep-scan-due` uses Waypoint's schedule.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_callers` | `test_an_app_without_the_table_gets_nothing` | Exit 0, one line saying so, the tree unchanged, `--check` too |
| | `test_the_fixtures_are_what_the_templates_render` | `--check` passes on all three |
| | `test_each_call_fits_the_workflow_it_calls` | For every job in the fixtures: each input is one the called file declares, each required one is there, each secret is declared and passed by name, and the grant covers what every job in the called file asks for |
| | `test_every_call_is_fleets_or_the_apps_own` | `uses:` is fleet's at the one pin with the version after three spaces, as Dependabot writes it, or `./.github/workflows/<a file in own>` |
| | `test_the_files_pass_every_workflow_check` | `fleet checks --only workflows`, pinned actionlint and zizmor (`--offline`) over each fixture, copied into a repository of its own so that actionlint finds the local call |
| | `test_the_pin` | The app's own; `.fleet/version`'s without one; two versions, two commits or a tag refused |
| | `test_the_runner_variable_reaches_every_call_that_takes_it` | Read from the called files' inputs, so it holds each later template too; without the setting no `runs-on` is written |
| | `test_own_files_are_left_alone` | Byte for byte, with the three problems above, each naming the file |
| | `test_a_file_no_setting_asks_for_goes` | With the note deleted, without it reported |
| | `test_a_bad_setting_writes_nothing` | The tree is as it was |
| | `test_the_templates_are_in_the_wheel` | Each is in `poetry build -f wheel`'s list |
| `test_caller_settings` | `test_no_value_reaches_yaml_as_anything_but_itself` | For every string key of every table: a line break, `${{ github.token }}`, a quote, a leading `-` or `&`, and `é` are refused, exit 2, naming the table and the key |
| | `test_an_unknown_key_or_type_is_refused` | `own = "preview.yml"`, `ownn = []` |

- [ ] **Step 2: Run both modules.** Expected: they fail, no such module.
- [ ] **Step 3: Implement,** and write the fixtures with `poetry run fleet workflows --root tests/fixtures/callers/<app>`. Their pins are `release.FIXTURE_COMMIT` at v5.0.0, like the fixture consumers', which don't change.
- [ ] **Step 4: Run both modules, `test_cli`, `test_release` and `make lint self-check workflows plugin`.** Expected: pass. Commit.
- [ ] **Step 5: Compare with the real files.** In a scratch copy of each app's `origin/main`, add the table, run the command, and compare each new file with the one it replaced, both through `self_check.parse`. Expected: only what [the table](#what-changes-in-the-files-an-app-has-today) lists. Put the result in the description. Tasks 3, 4, 5, 7 and 8 do the same for their files.

### Task 2: Drift and sync

**Files:**
- Modify: `fleet_tools/drift.py`, `fleet_tools/sync.py`, `docs/adopting.md`
- Test: `tests/test_drift.py`, `tests/test_sync_vendor.py`, `tests/test_callers.py`

**Interfaces:**
- Consumes: `callers.plan`, `write` and `check` (task 1).
- Produces: `callers.check_at(root: Path, version: str) -> list[str] | None`, for content at another version than the running fleet's.

**Behaviour to pin:**
- `fleet sync --to vX.Y.Z` writes the workflows at the version and commit it syncs to, so a file that is new in that release gets the same pin. It plans them before it writes anything, like the blocks. With no pin in the app, the tag's commit is used, as `.fleet/version` gets it now: that is a new app's first sync.
- `fleet drift` runs `callers.check` when the content is at the running fleet's commit. Otherwise it takes `fleet_tools` from the content version's tag with `git archive` into a temporary directory and runs that fleet's `workflows --check` on the app, as a subprocess with the standard library first. That is code fleet released, from a tag that can't move, in a job with `contents: read` and no secret. Measured on a partial clone like `checks.yml`'s: 0.6 seconds for the archive.
- A tag without the command: `fleet vA.B.C has no fleet workflows: sync the content to a newer fleet first`. A fleet with no history that can't read the tag says what it says for the vendored files.
- `drift`'s last line counts the generated workflows, and doesn't mention them where there are none.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_drift` | `test_a_pin_bump_passes_while_the_content_trails` | Every pin moved to a newer version and commit, as Dependabot does it: no problem |
| | `test_an_edit_fails_even_in_a_bump` | The same, and one permission changed: that file is named |
| | `test_older_content_is_checked_by_its_own_fleet` | A tagged fleet whose template and code both differ from the running one's: its rendering passes, the running one's fails |
| | `test_a_tag_without_the_command_says_what_to_do` | The message above |
| | `test_a_changed_setting_fails_until_it_is_rendered` | `own` gains a file: fails; after `fleet workflows`, passes |
| | `test_a_workflow_nobody_declared_fails` | A new hand-written file |
| | `test_an_app_without_the_table_is_checked_as_before` | Problems and last line equal today's, for both fixture consumers |
| `test_sync_vendor` | `test_a_sync_writes_the_workflows_at_its_version` | Changed, new and retired files, with the pins of `--to` |
| | `test_a_bad_setting_stops_the_sync_before_it_writes` | `AGENTS.md` and `.fleet/version` unchanged |
| | `test_a_new_apps_first_sync` | No workflow at all before; afterwards `fleet drift` passes |

- [ ] **Step 2: Run the three modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** then run them, `test_sync_workflow` and `test_sync_agents` (neither changes) and `make lint self-check`. Expected: pass. Commit.

### Task 3: The gate and cancel-on-close

**Files:**
- Create: `merge-gate.yml` and `cancel-on-close.yml` in `fleet_tools/workflow_templates/`
- Modify: `fleet_tools/callers.py`, `caller_settings.py` (`gate-required`, `gate-ignored`, `cancel-groups`), the fixtures, `docs/adopting.md`
- Test: `tests/test_callers.py`

**Interfaces:**
- Consumes: `self_check.parse` and `checks.workflows.events`, to read an `own` file's `name:` and triggers.
- Produces: `callers.started(root: Path, rendered: dict[Path, str]) -> list[Started]`, each with its name, its file and whether it has a path filter.

**Behaviour to pin:**
- Both templates are the documented callers, with what all three apps pass as constants: `require-codex-review: true`, `automerge-fleet-bumps: true`, `after-merge-workflows: docker.yml security.yml fleet-sync.yml`. No `auto-ready`, no `required-statuses`: the defaults.
- **Listened to:** every file with `pull_request` among its triggers, by its `name:`, sorted, less `gate-ignored`, "Screenshot diff" and the two the gate always leaves out. Not `CodeQL` (departure 3).
- **Ignored:** `gate-ignored`, and "Screenshot diff" where that file is generated.
- A name is letters, digits, spaces, `-` and `_`, because it goes into a regex. An `own` file with no `name:`, another name or an `on:` that can't be read stops the command, naming the file.
- **Cancelled groups:** each generated file's, from `CALLERS`, and `cancel-groups`, each once, sorted.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_moving_a_file_out_of_own_leaves_the_gate_as_it_was` | For every entry of `CALLERS` that a pull request starts, and for a made-up one so that the test says something before tasks 4 to 8 add theirs: in `own` with its group in `cancel-groups`, then generated. `merge-gate.yml` and `cancel-on-close.yml` are the same bytes |
| `test_the_listened_to_and_required_names_of_each_app` | Six literal lists. Waypoint's has "iOS phone backend"; Darkroom's with `ci.yml` in `own` and `gate-required = ["CI"]` has CI in both |
| `test_a_required_name_that_would_never_come_is_refused` | No file has it; its file has `paths:`; its file has no `pull_request` |
| `test_an_own_file_that_cant_be_read_stops_it` | The three cases above |
| `test_the_ignored_names` | Runway's `Preview\|Screenshot diff`; without screenshots and `gate-ignored`, no such input |
| `test_each_group_is_the_one_its_file_has` | For every entry of `CALLERS`: its file's `group:` with a pull request's ref and number put in is the pattern with the number put in |

- [ ] **Step 2: Run the module.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** regenerate the fixtures, then run it with `test_merge_gate` and `make lint self-check`. Expected: pass. Commit. Do task 1's step 5 for these two files.

### Task 4: The review and the scans

**Files:**
- Create: `agent-review.yml` and `security.yml` in `fleet_tools/workflow_templates/`
- Modify: `fleet_tools/callers.py`, `caller_settings.py` (`review`, `security`), the fixtures, `docs/adopting.md`
- Test: `tests/test_callers.py`, `tests/test_security_changes.py`

**Behaviour to pin:**
- `agent-review.yml` is the documented caller, its `if:`, group and permissions byte for byte. `generated` starts with the three files every app has (`docs/openapi.json`, `frontend/src/lib/api-types.ts`, `docs/feature-map.json`). `verification: true` is written when the app has `[tool.fleet.verification]`. There is no `second-review-always`, so a generated file always gets the second review.
- `security.yml`: paths become one extended regular expression for `grep -E`, `^(runway/|with_secrets\.py$|…)`. Only dots need escaping, since a path is letters, digits and `._/-`. `image-paths` starts with `Dockerfile`, `.dockerignore`, `pyproject.toml` and `poetry.lock`. `web-dirs` is `frontend`.
- `image-ignore-file` becomes `trivy-image-ignore-file`. The three switches are written only where the app sets them.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_scans_run_for_the_paths_they_run_for_today` | 40 made-up paths for each app, among them `runway.py`, `frontend/srcs/x`, `xrun.py` and `run.py.md`: `security-changes.sh` answers the same with the app's regex of today and the generated one |
| `test_darkrooms_scans_are_one_call` | One job, with the accepted findings and the two extra image paths |
| `test_either_answer_on_scan_findings_is_a_setting` | `sarif-upload = false` alone; `fail-on-findings = true` alone; none of the three, none written |
| `test_the_review_is_the_documented_one` | Its `if:` and `concurrency:` equal the docs' example, which `DocumentedCallerTest` holds |
| `test_the_review_reads_the_record_where_the_app_keeps_one` | With and without the verification table |
| `test_a_glob_is_checked` | `darkroom/server/mcp_*.py`, `.semgrep/**` and `!docs/**` pass; `a b` and a line break don't |

- [ ] **Step 2: Run both modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** regenerate, run them with `test_agent_review_workflow` and `make lint self-check`. Expected: pass. Commit. Do task 1's step 5.

### Task 5: Smoke, docs, screenshots, tidy

**Files:**
- Create: `smoke.yml`, `docs.yml`, `screenshot-diff.yml` and `tidy-releases.yml` in `fleet_tools/workflow_templates/`
- Modify: `fleet_tools/callers.py`, `caller_settings.py` (`smoke`, `docs`, `image`'s `name`), `fleet_tools/ci_changes.py` (the keys `python` and `node-version-file`), the fixtures, `docs/adopting.md`
- Test: `tests/test_callers.py`, `tests/test_ci_changes.py`

**Behaviour to pin:**
- `smoke.yml` calls `verify.yml` and takes its name and its job's name from the setting. Python and the Node version file come from `[tool.fleet.ci]` where that is set, so an app names its Python once.
- A trigger's paths are the setting's, a directory as `<dir>/**`, then the file's own path. `docs.yml` starts with `docs/**` and `Makefile`, as both apps have.
- `screenshot-diff.yml` runs on every pull request, with no path filter.
- `tidy-releases.yml` is in the group `docker-image-refs/heads/main`, which is the generated `docker.yml`'s on `main`.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_smoke_run_of_each_app` | Name, target, paths, Python, minutes and packages of the three |
| `test_a_change_to_the_caller_runs_it` | Its own file is among the paths of both triggers, in `smoke.yml` and `docs.yml` |
| `test_a_path_is_a_directory_or_a_file` | `frontend/` is `frontend/**`; `Makefile` is itself; `frontend/*` and `/x` are refused, as in `[tool.fleet.ci]` |
| `test_tidying_waits_for_a_release` | Its group and the image template's agree, here against the literal |
| `test_ci_changes_takes_the_callers_keys` (`test_ci_changes`) | Every `[tool.fleet.ci]` key that `caller_settings` reads is accepted, and a mistyped one still isn't |

- [ ] **Step 2: Run both modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** regenerate, run them and `make lint self-check`. Expected: pass. Commit. Do task 1's step 5.

### Task 6: The content sync writes workflows

**Files:**
- Modify: `.github/workflows/sync.yml`, `fleet_tools/sync_workflow.py`, `fleet_tools/workflow_templates/fleet-sync.yml`, `caller_settings.py` (`sync-environment`), `tests/sync_fixture.py`, `.github/workflows/self-test.yml`, `docs/adopting.md`
- Test: `tests/test_sync_workflow.py`, `tests/test_merge_gate.py`

**Interfaces, produced:** input `environment` (string, default `""`), the job's `environment:`; `fleet sync-plan --changed FILE`; step outputs `workflows` (`true` or `false`) on "Sync the content".

**Behaviour to pin:**
- **"Sync the content"** fails on a change under `.github/workflows/` unless the file carries the generated note: as staged, or before the sync for one that is deleted. It then sets `workflows`.
- **The App's token** is asked for with `permission-workflows: write` only when `workflows` is `true`, in a step of its own. Otherwise the step is today's. So an app whose App lacks the permission still gets every content pull request that changes no workflow.
- **When that step is refused,** the job fails before anything is pushed, and the next step says why: `The fleet-bot App may not change workflow files in this repository. Give it "Workflows: read and write" and accept it, or sync by hand: <command>`. The command is the migration issue's.
- **The body** is written after the sync, not before, and lists the workflow files that changed. Where none did, it is byte for byte today's.
- **Nothing merges it.** `merge-gate.sh` doesn't change.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_a_generated_workflow_may_change_and_no_other` | The step's script: a generated file changed, added and deleted passes with `workflows=true`; an app's own one changed exits 1 naming it; no workflow changed gives `false` |
| `test_the_permission_is_asked_for_only_when_a_workflow_changed` | The two steps' `if:` and `with:`; the private key is in those two and nowhere else; the push step takes whichever token there is |
| `test_a_refused_permission_says_what_to_do` | The step runs only after that failure; its text names the permission and the command |
| `test_the_body_lists_the_workflows_that_changed` | Two files; and without any, equal to today's text |
| `test_an_app_without_the_table_syncs_as_before` | The commit holds exactly what it holds now |
| `test_the_environment_is_the_callers` | `environment: ${{ inputs.environment }}`, empty by default; the template passes it only with `sync-environment` |
| `test_the_bots_pull_request_is_never_merged` (`test_merge_gate`) | Author `fleet-bot[bot]`, everything green, `automerge-fleet-bumps` on: no merge call |

- [ ] **Step 2: Run both modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement.** `sync_fixture.py`'s spec gains `workflows=stale`: the fixture consumer with `[tool.fleet.workflows]` and one generated file a line short.
- [ ] **Step 4: Self-test.** A case `sync-workflows` with that spec. Its `changed` output lists the file and its body names it. The three cases there now don't change.
- [ ] **Step 5: Run both modules and `make lint self-check workflows plugin`.** Expected: pass, no new zizmor ignore. Commit.
- [ ] **Step 6: Say what isn't verified:** that GitHub grants the permission, and that an environment's key reaches the called job. Only an app's first such sync shows both.

### Task 7: The image pipeline's caller

**Files:**
- Create: `docker.yml` in `fleet_tools/workflow_templates/`
- Modify: `fleet_tools/callers.py`, `caller_settings.py` and `fleet_tools/ci_changes.py` (the rest of `ci` and `image`), the fixtures (Darkroom's gets an `image-checks.yml`), `docs/adopting.md`
- Test: `tests/test_callers.py`, `tests/test_ci_changes.py`

**The file:** name "Docker image"; push to `main`, pull request, and a manual run with the `timings` switch; the group `docker-image-${{ github.ref }}`, cancelled except on `main`; `permissions: {}`.

| Job | Calls | Notes |
| --- | --- | --- |
| `ci` | `app-ci.yml`, once | `CODECOV_TOKEN` is passed only with `codecov` |
| `fleet-checks` | `checks.yml` | As today, not in the way of a release |
| `build` | `docker.yml` | Only on `main`, unless `on-pull-requests` |
| `image-checks` | `./.github/workflows/<checks>` | Only with `checks`. Granted `contents: read` and `pull-requests: read` |
| `publish` | `docker.yml`, `publish: true` | Needs all but `fleet-checks` |

`publish` runs on `!cancelled() && github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && needs.ci.outputs.ok == 'true' && needs.build.result == 'success' && needs.build.outputs.skip != 'true'`, and with `checks` also `needs.image-checks.result == 'success'`. It never uses `needs.ci.result`.

**Behaviour to pin:**
- `postgres` and `postgres-options` are left out when `postgres-shards` is 0 or unset: `app-ci.yml` refuses them there.
- `semgrep-rules` and `apt-packages` are lists in the settings and a single line in the file, with spaces between. `postgres-options`, `smoke-env`, `compose-env` and `audit-ignore` get one line per entry.
- `image`, `platforms` and `runs-on` are the same in both image calls.
- `[tool.fleet.image]` without `[tool.fleet.ci]`'s `python` is refused, unless `docker.yml` is in `own`. `checks` must name a file in `own` with a `workflow_call` trigger.

- [ ] **Step 1: Write the failing tests**

| Test | Asserts |
| --- | --- |
| `test_the_called_workflows_accept_each_apps_values` | The scripts of `app-ci.yml`'s and `docker.yml`'s "Check the inputs" steps, run with each fixture's values: exit 0 |
| `test_postgres_is_left_out_without_its_shards` | `postgres = "16"` with 0 shards: neither line |
| `test_lists_become_one_line_or_many` | Darkroom's five `semgrep-rules` on one line; its eight `postgres-options` on eight |
| `test_nothing_is_published_unless_everything_passed` | `publish`'s `needs` and `if:` for Runway and Darkroom, literally |
| `test_both_image_calls_agree` | The three inputs above, for each app |
| `test_the_tests_are_called_once` | One job calls `app-ci.yml`: its artifacts are named per run |
| `test_an_image_on_pull_requests` | Darkroom's `build` has no `if:`, Runway's has today's |
| `test_the_apps_own_checks_must_be_there` | `checks` not in `own`; in it without `workflow_call` |
| `test_the_token_goes_only_where_codecov_is_on` | Darkroom's file names no secret |

- [ ] **Step 2: Run both modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** regenerate (the gate's files don't change), run them with `test_app_ci_workflow` and `test_docker_workflow`, then `make lint self-check workflows plugin`. Expected: pass. Commit.
- [ ] **Step 4: Check every job has a home.** For each job in plan 2's three tables, name in the description the generated job that covers it, at the apps' newest commits. A job with none is a finding, not something to leave out.
- [ ] **Step 5: In `docs/adopting.md`,** two things no check can see: `linux/amd64` alone needs an Intel or AMD runner, which matters with `runner-variable`; and a test threshold for one file needs `web-shards = 1`.

### Task 8: The iOS caller

**Files:**
- Create: `ios.yml` in `fleet_tools/workflow_templates/`
- Modify: `.github/workflows/ios.yml`, `.github/workflows/self-test-ios.yml`, `tests/fixtures/ios/`, `fleet_tools/callers.py`, `caller_settings.py` (`ios`), the callers' fixtures, `docs/adopting.md`
- Test: `tests/test_ios_workflow.py`, `tests/test_callers.py`

**Interfaces, produced:** `ios.yml` gains the input `build-settings` (string, default none): one `NAME=value` per line, each `^[A-Z][A-Z0-9_]*=[A-Za-z0-9._-]+$`, added after fleet's own settings in `xcodebuild test`. A name starting `CODE_SIGN` is refused: this workflow never signs.

**Behaviour to pin:** the workflow is "iOS", its job `iOS build and tests`. Its paths are `ios/**`, not `ios/**/*.md`, the `icon` and its own file. The last one means each fleet bump runs it on a Mac, which it doesn't today: that run is the test of the new fleet, and Macs are free for these public repositories.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_ios_workflow` | `test_a_build_setting_reaches_xcodebuild_after_fleets_own` | The step's script with a fake `xcodebuild`; without the input its arguments are today's |
| | `test_a_bad_build_setting_is_refused` | `CODE_SIGNING_ALLOWED=YES`, `X=a b`, `-scheme`: exit 1, naming the line |
| `test_callers` | `test_the_ios_run_of_each_app` | Runway's nine files; Waypoint's `npm`, file and setting |

- [ ] **Step 2: Run both modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement.** The fixture app gets a test that only compiles with a flag, and the self-test passes the setting that turns it on.
- [ ] **Step 4: Run both modules and `make lint self-check workflows plugin`.** Expected: pass. Commit.
- [ ] **Step 5: On the pull request,** "Self-test iOS" passes with that test in its log. Link the run.

### Task 9: Adopting fleet through settings

**Files:**
- Modify: `docs/adopting.md`, `docs/drift.md`, `README.md` where it names the callers
- Test: the modules that read a caller from the docs (`test_agent_review_workflow`, `test_merge_gate_threads_caller`, `test_deep_scan_due`, `test_checks_workflows`), `test_callers.py`

- The steps become: settings, `fleet sync --to vX.Y.Z`, then the hook, labels, secrets, ruleset and Dependabot. Each section keeps its table of inputs, since a file in `own` may still call fleet by hand, and its caller becomes the settings that make it, with a link to a fixture's file.
- One section on changing settings: edit `pyproject.toml`, run `tools/fleet workflows`, commit both. One on `own`: how to take a file over, and that the note's line goes.

- [ ] **Step 1: Write the failing test** `test_every_settings_key_is_documented`: each key of each table in `caller_settings.py` is in a table of `docs/adopting.md`.
- [ ] **Step 2: Point the tests that read a documented caller at the rendered fixtures,** with the same assertions. No assertion goes.
- [ ] **Step 3: Rewrite, then run the modules and `make self-check`.** Expected: pass. Commit.

### Task 10: The TestFlight caller

**Blocked until** plan 2's task 9 is released, which waits for its task 1, which waits for the environment `testflight-self-test`. Don't start it on [decision 1](#decisions-for-the-owner)'s recommended answer.

**Files:**
- Create: `ios-testflight.yml` in `fleet_tools/workflow_templates/`
- Modify: `fleet_tools/callers.py`, the fixtures, `docs/adopting.md`
- Test: `tests/test_callers.py`

**Behaviour to pin:** it comes with `[tool.fleet.ios]`, so Runway's file is in `own` until 5.5, and Waypoint's stays there. The prefix is `project` in capitals. Each secret is passed by name. The paths of its push to `main` leave out its own file, unlike today: otherwise a merged pin bump would ask the owner to approve an upload of an unchanged app.

- [ ] **Step 1: Write the failing tests:** `test_an_upload_starts_only_from_main_or_by_hand` (no `pull_request`), `test_a_pin_bump_asks_for_no_upload`, `test_the_secrets_are_the_ones_the_workflow_declares` (task 1's test covers it once the template is there).
- [ ] **Step 2: Run the module.** Expected: the new tests fail.
- [ ] **Step 3: Implement,** regenerate, run it and `make lint self-check`. Expected: pass. Commit.

---

## What the owner does

Nothing here waits for the owner except task 10. The Workflows permission is needed by exactly one thing: **`sync.yml`'s push, in an app that has done 5.1, when a new fleet release changes one of its generated files.** Everything before that works without it: all ten tasks, every 5.x pull request (a session pushes those), Dependabot's bumps, and content pull requests that change no workflow. Without it, that one run fails and says so, and the sync is done by hand.

| When | Step |
| --- | --- |
| Before 5.1 | Answer the design's open question on scan findings. Either answer is three settings |
| After an app's 5.1, in this order | 1. Make an environment that only `main` can use, with `FLEET_BOT_PRIVATE_KEY` in it. 2. Merge the pull request that sets `sync-environment` to its name. 3. Delete the repository secret. The next sync that has something to write shows that the environment's key reaches it: if it says the App isn't configured, put the secret back and report it in fleet |
| Then | Give the fleet-bot App **Workflows: read and write**, and accept it for the app |
| Always | Merge each `chore: fleet content vX.Y.Z` |

The order matters. With the permission, whoever reads that key can push a workflow that reads the app's other secrets, and a repository secret can be read from any branch.

## Decisions for the owner

1. **Is TestFlight worth sharing now?** Waypoint's upload has become its own (departure 6), so fleet's would serve Runway alone, and the design says a need only one app has stays that app's. Recommended: hold task 10 and plan 2's tasks 1 and 9 until Waypoint's hidden test builds are gone. Then the environment `testflight-self-test` isn't needed yet. The cost is that a new Xcode is changed by hand in three files. The alternative is to build it for Runway now.
2. **Are two new files in Darkroom welcome?** The design marks them as its own calls: the quarterly "Deep security scan due" issue and the screenshot comment on pull requests, both with 5.1. Recommended: yes. A no needs one more key, a list of generated files an app goes without, so say it before task 1 starts.

Still open from plan 2, and not needed here: moving Runway's and Waypoint's tests to Python 3.15 before 5.2 and 5.3.

## Afterwards

What this plan can't show: nothing in fleet runs a generated file, because its pins name a released fleet. The tests hold that each call fits the workflow it calls, and Waypoint's 5.1 pull request is the first real run.

What each 5.x pull request finds, beyond the design's list:

| Task | |
| --- | --- |
| 5.1, all | `own` starts with the files that wait their turn, and `cancel-groups` with their groups (Runway and Waypoint `docker-image-refs/pull/{0}/merge`; Darkroom `docker-refs/pull/{0}/merge` and `ci-refs/pull/{0}/merge`). Each app's tests over its callers (`test_agent_review_*`, `test_agent_task_caller`, Darkroom's `test_fleet_callers` and `test_merge_gate_caller`) pass on the generated files or go, each with its `Removes-Test:` |
| 5.1, Darkroom | No `[tool.fleet.image]` yet (departure 5) |
| 5.4a, Darkroom | The `check` script becomes the type check alone, since `app-ci.yml` runs the rest in jobs of their own. Six Postgres shards from the first call: on 30 December those tests took 29 of their 30 minutes |
| 5.5, Waypoint | `tests/test_ios_phone_backend.py` and `test_ios_model_test.py` read steps out of `ios.yml`, which will have none |
