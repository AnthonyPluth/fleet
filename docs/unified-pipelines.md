# Unified pipelines

The design for running Darkroom, Waypoint and Runway on one set of GitHub Actions pipelines and one set of agent rules, with each app holding settings instead of workflows. Nothing here is built yet; the [tasks](#tasks) say in what order. It continues [drift.md](drift.md), which records what fleet has already taken over.

Read from the apps' `main` on 2026-12-22 (Runway `08487dd`, Waypoint `9e5c8f9`, Darkroom `a9c567d`) and fleet `05c264f`. Items marked **(call)** were chosen while writing this and can be changed.

## Why

A fix to one app's pipeline should reach the others without anyone porting it, and an agent moving between the apps should find the same rules. fleet already does that for the reviews, the merge gate, the scans and the vendored skills. It doesn't for the largest part:

| | Runway | Waypoint | Darkroom |
| --- | --- | --- | --- |
| Lines in workflows with steps of their own | 673 | 750 | 476 |
| Lines in callers of fleet | 404 | 370 | 296 |

(Blank lines and comments left out.) The first row is the test, web, iOS and image pipelines. The second is written by hand three times, and differs in small ways nobody decided.

**Goals**

- An app's `.github/workflows/` is generated from its `[tool.fleet]` settings, except files it declares as its own.
- One implementation of change detection, sharded tests, coverage, lint, web checks, image builds and iOS.
- The rules every app repeats live in fleet's blocks; an app's `AGENTS.md` holds only what is true of that app.
- Drift fails CI, for workflows as it already does for skills and blocks.

**Non-goals**

- The browser verify toolkit (#163), and moving `tools/feature_map.py`, `tools/api_contract.py` and `tools/user_feature_map.py`.
- Making the apps' test suites, Python versions or databases the same.
- Letting the content sync cross a major version. It keeps opening a migration issue.

**Anti-goals:** a settings table that is a second workflow language (a need only one app has becomes an app-owned workflow, not a setting); fewer tests run than today; a release that publishes something different from today's.

## Constraints

| Constraint | Consequence |
| --- | --- |
| A called workflow can't declare the caller's triggers, path filters or `pull_request_target` | Each app still needs one file per trigger, so those files are generated |
| A called workflow's token can only be narrowed, never raised | The generated job states the most any job inside needs |
| `cancel-in-progress` with one group in both caller and called workflow cancels the caller | Groups live in the generated caller only, never in `app-ci.yml` |
| Workflows nest up to 10 levels, with 50 called workflows per caller | Not a limit here: at most 3 levels |
| `env` doesn't reach a called workflow, and secrets reach only the one called directly | Everything is an input; secrets are passed by name |
| The caller's job can't set `environment`; the called job can, and then gets that environment's secret if the caller passed the name | TestFlight can move to fleet; the caller names each secret, though it can't read them |
| The merge gate matches **workflow** names, not job names | "Docker image", "Security scans" and "CodeQL" keep their names; jobs inside can be renamed |
| Pushing a change under `.github/workflows/` needs the App's Workflows permission | An owner step, below |
| The agent that `agent-task.yml` starts can't change workflow files | A task that changes `[tool.fleet]` workflow settings runs in an ordinary session |

Sources: GitHub's [reusable workflows reference](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations) and [how-to](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows). Whether `vars` inside a called job reads the environment's variables isn't stated there, so the iOS task tests it first.

## Approaches

| | A. Hand-written thin callers | B. Generated, fleet's bot opens the pull request | C. Generated, synced by hand |
| --- | --- | --- | --- |
| How | Today's model, with more of the body moved into fleet | `fleet sync` renders the callers; `sync.yml` opens the pull request; the owner merges | As B, but an agent or the owner runs the sync |
| Drift | Comes back: nothing compares three copies | Fails CI | Fails CI |
| A changed trigger, permission or input | Three hand edits | One fleet release, three pull requests opened for you | One fleet release, three syncs to remember |
| New permission | None | Workflows, for the fleet-bot App | None |

**Picked: B** (owner, 2026-12-22), with those pull requests never merging by themselves. A leaves the problem in place. C is the fallback if the App's permission is ever withdrawn: the renderer and the drift check are the same.

## How generation works

**Rendering.** A new command, `fleet workflows`, writes the files from `[tool.fleet]` and the templates in `fleet_tools/workflow_templates/`. It is standard library only: plain text templates with typed settings, not a YAML writer. `fleet sync` runs it too. It does nothing until the app has a `[tool.fleet.workflows]` table, so shipping it breaks no one.

**Rules for a generated file**

- It starts with the note vendored files carry (`generated by fleet vX.Y.Z from [tool.fleet]; change the settings or fleet, not this file`).
- Every `uses:` in it is fleet's, or a workflow of the app's own by local path. No third-party action appears, so Dependabot only ever changes fleet's pins there.
- Values from settings are checked against a pattern before they are written, as `docker.yml` checks its inputs. A setting can't add a step, a trigger or a permission.

**Who owns the pin: Dependabot.** `sync-plan` reads the version from the pins and `sync` never chooses one. That stays:

1. Dependabot bumps every fleet pin in one pull request, changing only `uses:` lines. `fleet drift` renders at the version in `.fleet/version`, puts in the pins it finds in the file, and compares; so this pull request passes, as the content may trail the pins today.
2. The gate merges it (`automerge-fleet-bumps`), and `after-merge-workflows` starts `fleet-sync.yml`.
3. `sync.yml` runs `fleet sync --to <pin>`, which writes the blocks, the vendored files, `.fleet/version` and now the workflows, all at the pin it read. A workflow new in that release gets the same pin.
4. The bot opens `chore: fleet content vX.Y.Z`. The owner merges it.

Between 2 and 4 an app runs the old callers against the new release. That is safe within a major, because changing an input is a breaking change here. For a new major `fleet drift` fails Dependabot's pull request, and an agent runs `fleet sync` on it by hand, as now; generated callers just make that a command instead of an edit.

**When an app changes its own settings,** the same pull request runs `tools/fleet workflows` and commits the result. `fleet drift` fails until it does. The change touches `.github/`, so it always gets the second review.

**What changes in fleet's code**

| Where | Today | Becomes |
| --- | --- | --- |
| `sync.yml`, "Sync the content" | Fails if anything under `.github/workflows/` changed | Fails if anything there changed that isn't a generated file |
| `sync.yml`, the App's token | `contents` and `pull-requests` | Also `workflows: write`, asked for only when a workflow changed, so an app whose App lacks it still gets its other content |
| `sync.yml`, the job | No environment | An optional `environment` input, so the App's key can sit where only `main` can read it |
| `sync_workflow.py`, the body | "nothing under `.github/workflows/` changes" | Lists the workflow files that changed |
| `vendor.py`, `drift.py` | Compare vendored files byte for byte | Also compare generated workflows, with the pins put in; a workflow that is neither generated nor in `own` fails |
| `merge-gate.sh` | Merges only `dependabot[bot]`'s pull requests, and only when every commit is Dependabot's | Unchanged; a test holds that the bot's pull request is never merged, whatever `automerge-fleet-bumps` says |

## Settings

One table per concern, next to today's keys. A workflow exists because its table does; the core set needs only `[tool.fleet.workflows]`. Anything equal to fleet's default is left out.

```toml
# Runway
[tool.fleet.workflows]
own = ["preview.yml"]                 # this app's own workflow files; any other file fails drift
gate-ignored = ["Preview"]            # also gate-required and cancel-groups, for an app's own files

[tool.fleet.ci]
python = "3.14"
sqlite-shards = 1                     # 0, the default, runs no SQLite job
postgres = "16"
postgres-shards = 3
coverage-from = "sqlite"
codecov = true
backend-only = ["runway/", "tests/", "pyproject.toml", "poetry.lock"]
web-also = ["runway/static/"]         # backend paths the web app's checks read
web-tests-all = ["frontend/src/test/", "ios/Runway/StoreEngine/", "ios/Tests/StoreURLCases.json"]
audit-ignore = [{ id = "CVE-2026-137940", package = "pillow", version = "13.0.0" }]

[tool.fleet.image]
name = "runway"
smoke-env = ["RUNWAY_ALLOW_NO_AUTH=1", "RUNWAY_NO_SYNC=1"]

[tool.fleet.ios]
project = "Runway"
icon = "runway/static/ios-icon-1024.png"
bundle-files = ["StoreEngine/engine.html", "StoreEngine/engine.js"]   # and the importers

[tool.fleet.security]
code-paths = ["runway/", "frontend/src/", "ios/Runway/StoreEngine/", ".semgrep/"]
semgrep-paths = ["runway", "run.py", "frontend/src", "ios/Runway/StoreEngine"]

[tool.fleet.review]
generated = ["tests/fixtures/forecast_golden.json"]   # added to the contract and the feature map
second-review-paths = ["runway/oidc.py", "runway/money.py"]   # and the rest of today's list

[tool.fleet.smoke]
name = "Verify flows"
make-target = "verify-flows"
poetry-install-args = "--only main"
paths = ["frontend/", "runway/verify.py", "tests/fakes/"]   # and the rest of today's list
```

```toml
# Waypoint, where it differs
[tool.fleet.workflows]
runner-variable = "RUNS_ON"           # the repository variable that names its runners

[tool.fleet.ci]
python = "3.14"
postgres = "16"
postgres-shards = 6
coverage-from = "postgres"
codecov = true
web-shards = 3
backend-only = ["waypoint/", "tests/", "pyproject.toml", "poetry.lock"]
web-also = ["waypoint/static/"]

[tool.fleet.image]
name = "waypoint"
smoke-postgres = "postgres:16"
smoke-env = ["WAYPOINT_ALLOW_NO_AUTH=1", "DATABASE_URL=postgresql://smoke:smoke@smoke-db:5432/smoke"]

[tool.fleet.ios]
project = "Waypoint"
icon = "waypoint/static/ios-icon-1024.png"
npm = true
extensions = ["share", "widgets"]
```

```toml
# Darkroom, where it differs
[tool.fleet.ci]
python = "3.15"
sqlite-shards = 4
postgres = "17"
postgres-shards = 6
database-url-variable = "TEST_DATABASE_URL"
coverage-from = "sqlite"
apt-packages = ["libimage-exiftool-perl", "libheif1", "libfaketime", "novnc"]
node-version-file = "frontend/.nvmrc"
web-browser = "chromium"
docs-tests = true                     # a docs-only change runs the tests that read the docs

[tool.fleet.image]
name = "darkroom"
smoke-port = 8000
platforms = ["linux/amd64"]
on-pull-requests = true
checks = "image-checks.yml"           # an app-owned workflow that publishing waits for

[tool.fleet.security]
code-paths = ["darkroom/", "darkroom_browser/", "darkroom_init/", "frontend/src/", ".semgrep/", "run.py"]
semgrep-paths = ["darkroom", "darkroom_browser", "darkroom_init", "run.py", "frontend/src"]
image-paths = ["deploy/single/requirements.txt", "deploy/browser/smoke.sh"]   # added to the Dockerfile and lockfiles
image-ignore-file = ".trivyignore.yaml"   # the findings the owner has accepted, each with an expiry date
```

`[tool.fleet.screenshots]` already holds the directory `screenshot-diff.yml` needs, and `[tool.fleet.coverage]` the floors.

## Generated files

| File | In | Notes |
| --- | --- | --- |
| `docker.yml` ("Docker image") | all | Calls `app-ci.yml`, `checks.yml`, `docker.yml` twice, and `image.checks` when set. Darkroom's `ci.yml` goes |
| `security.yml` | all | Darkroom's second call folds into the first, which takes its `image-paths` and `image-ignore-file` |
| `agent-review.yml` | all | With Runway's label filter and concurrency (#166) |
| `merge-gate.yml`, `merge-gate-threads.yml` | all | See [The gate's lists](#the-gates-lists) |
| `cancel-on-close.yml` | all | The groups come from the generated files, plus `cancel-groups` for an app's own |
| `agent-task.yml`, `mining-tasks.yml`, `review-mining.yml`, `fleet-sync.yml` | all | `default-model: opus` |
| `deep-scan-due.yml`, `tidy-releases.yml` | all | New in Darkroom **(call)** |
| `ios.yml`, `ios-testflight.yml` | `[tool.fleet.ios]` | |
| `docs.yml` | `[tool.fleet.docs]` | Runway, Waypoint |
| `screenshot-diff.yml` | `[tool.fleet.screenshots]` | New in Darkroom **(call)** |
| `smoke.yml` | `[tool.fleet.smoke]` | Replaces `verify.yml` and `control-smoke.yml`; each app keeps its workflow name |

### The gate's lists

The gate must see an app's hand-written workflows too, during the move and after it, so no list depends on which files are generated **(call)**:

- **Required:** `Docker image`, `Security scans` and `CodeQL` in every app, plus the names in `gate-required`.
- **Listened to:** `CodeQL`, and every workflow in `.github/workflows/` that runs on `pull_request`, generated or in `own`, by the `name:` in its file, less `gate-ignored` and the ones the gate always ignores. The renderer reads two things from an `own` file, its `name:` and whether it has that trigger, and fails if it can't.
- **`CodeQL`** is GitHub's default setup, not a file. Darkroom's handling becomes everyone's: its `if:` clause for `dynamic` runs, and leaving `CodeQL` out for a fork's pull request, which it doesn't scan.

A required workflow that never starts leaves the gate pending, and the gate runs from `main`. So a pull request can't delete a workflow that `main` requires; task 5.4 has the order that avoids it.

**What stays the app's**

| App | Kept | Why |
| --- | --- | --- |
| Runway | `preview.yml` | Only Runway has previews. A second app wanting one is the moment to move it |
| Darkroom | `image-checks.yml`: the seven `single` legs, plus the sandbox start and version checks now in its `build` job | They test Darkroom's browser, leases and Syncthing. It keeps its own path filter (`tools/ci_changes.py`) |
| Each | `dependabot.yml`, `CODEOWNERS`, `.pre-commit-config.yaml` | They differ for a reason (#161) |
| Each | The app's section of `AGENTS.md`, its verify skill, `fleet.conf` | About that app |

The apps' `.github/actions/setup-python-poetry` (the same but for a name and a default version) and `setup-node-app` (identical) become fleet's, and their copies go.

## `app-ci.yml`

The app's checks on every pull request and push. Called by the generated `docker.yml`, which passes the `[tool.fleet.ci]` settings as inputs.

| Job | Runs when | Does |
| --- | --- | --- |
| `changes` | always | `fleet ci-changes` on the pull request's file list |
| `lint` | backend | pip-audit, ruff, mypy, import-linter, `fleet no-comments`; each runs even if an earlier one failed |
| `sqlite`, `postgres` | backend, one runner per shard | `fleet shard-tests run`, with coverage on the kind `coverage-from` names |
| `coverage` | after that kind | Proves every test ran in exactly one shard, combines, checks `fleet coverage-floor`, uploads to Codecov if on |
| `generated` | always | `make feature-map-check` and `make api-contract-check` |
| `docs-tests` | a docs-only change, if on | The test modules that read documentation |
| `web` | web | Type check, lint, the tests a change can affect, build |
| `web-test`, `web-coverage` | web, when all tests must run | Vitest in `web-shards` shards, then the merged report and its thresholds |

- **Permissions:** `contents: read`, and `pull-requests: read` for `changes`. **Secret:** `CODECOV_TOKEN`, optional.
- **Output:** `ok`, true only when no job failed and none that should have run was skipped. Publishing waits for it, so a cancelled shard can't let a release through.
- **Dispatch input:** `timings`, as Runway and Waypoint have.

**How today's differences are settled**

| | Runway | Waypoint | Darkroom | Shared version |
| --- | --- | --- | --- | --- |
| Databases | SQLite; Postgres 16 | Postgres 16 | SQLite; Postgres 17 | Setting |
| Python shards | 1 + 3 | 6 | 1 + 1 today; 4 + 6 in Darkroom#855 | Setting |
| Postgres start | After setup, fixed port, Google's mirror | In the background during setup, random port | After setup, fixed port | Waypoint's start, from Runway's mirror **(call)** |
| Coverage | SQLite; Codecov; no floor | Every shard combined; floor; Codecov | SQLite; floor | Combined, whichever kind; floor where configured |
| Change detection | Bash, backend and web | Bash, the same but for paths | Python, docs-only or everything, read from the base commit | `fleet ci-changes`, settings read from the base commit |
| Web tests on a small change | Only affected | Only affected | All | Affected when only `frontend/src/` files changed **(call)** |
| Web shards | 1 | 3 | 1 | Setting |
| Lint after a failure | Stops | Carries on | Stops | Carries on |
| No-comments in CI | Not used | Only in `make` | Yes | Wherever it is configured, so Waypoint gains it |
| pip-audit exception | One, for one locked version | None | None | Setting, tied to a version so it expires by itself |
| Own Semgrep rules | In "Security scans" | In "Security scans" | There, and again in `ci.yml` | "Security scans" only; Darkroom's `semgrep-rules` goes |
| System packages, browser | None | None | exiftool, noVNC and others; Chromium | Settings |

**Change detection keeps Darkroom's safety:** a change under `.github/`, one that changes `[tool.fleet]` in `pyproject.toml`, or a list too long to read runs everything, whatever `backend-only` says. Any other `pyproject.toml` change follows the settings: backend only in Runway and Waypoint, as today, and the settings come from the base commit, so a pull request can't switch off its own tests. Darkroom sets no `backend-only`, so only a docs-only change skips anything there, as today. `fleet ci-changes` refuses a key of `[tool.fleet.ci]` that it doesn't know, so the task that puts the other settings of this design in that table adds them to its list (`fleet_tools/ci_changes.py`) in the same release.

**Sharding: Waypoint's `tools/shard_tests.py`, as `fleet shard-tests`.**

| | Runway `tests/shard.py` | Waypoint `tools/shard_tests.py` | Darkroom#855 `tools/ci_shard.py` |
| --- | --- | --- | --- |
| Splits by | Module, on file size | Class, on measured seconds | Class, in turn; classes of 50 tests or more, test by test |
| Proof that every test runs once | A unit test of the module list | In CI, from the tests each shard really found and chose | A test in the app's suite |
| Upkeep | None | A weights file, optional | None |

Only Waypoint's checks the run itself, so a shard that finds fewer tests fails instead of passing quietly. fleet's version adds Darkroom's splitting of big classes (`split-classes-from`, default 50) and works without a weights file. It runs in the app's own environment, as `unittest-parallel` is there, and `fleet_tools` itself still imports only the standard library. The JUnit and timing result classes that Runway and Waypoint each keep in `tests/` move with it.

## Image builds

fleet's `docker.yml` already builds and publishes for Runway and Waypoint. Darkroom#785 says what it publishes must not change, and the two differ:

| | fleet's `docker.yml` | Darkroom today | Do |
| --- | --- | --- | --- |
| Platforms | amd64 and arm64, fixed | amd64, the one its checks run on | A `platforms` input, defaulting to both |
| Build arguments | `VERSION` | `DARKROOM_VERSION`, `DARKROOM_COMMIT` | fleet also passes `COMMIT`; Darkroom's Dockerfile takes the two standard names |
| Sandbox start, version check, compose check | Compose only | All three | Compose through `compose-file`; the others move to `image-checks.yml` |
| Cleanup of untagged images | Yes | No | Yes: tagged versions stay |
| Tags, release title | The same | The same | Nothing |

## iOS

Two workflows, because their triggers, permissions and secrets differ, over one composite action, `setup-ios` (Xcode and its SDK check, XcodeGen, `npm ci` when `npm` is set, the generated project).

| | `ios.yml` | `ios-testflight.yml` |
| --- | --- | --- |
| Inputs | `project`, `npm`, `bundle-files` | `project`, `npm`, `extensions` |
| Does | Simulator tests, then checks the bundle holds what the app needs at launch | Checks the secrets, signs, archives, uploads, deletes the keychain |
| Secrets, from the `testflight` environment | None | Today's six, and `IOS_SHARE_PROFILE_BASE64` and `IOS_WIDGETS_PROFILE_BASE64`, needed only when `extensions` names them |

Secret and variable names stay as they are, so the owner re-enters nothing. Runway's Xcode project changes once, to read `RUNWAY_PROFILE_NAME` as Waypoint's reads `WAYPOINT_PROFILE_NAME`. The bundle check always covers `public/index.html` and `capacitor.config.json`.

## Agent rules

The backlog covers this; the design adds only the order.

| Rule | Issue |
| --- | --- |
| One model policy: Opus by default, Sonnet for mechanical edits | #159 |
| Private data in logs, personal data in the repository, time zones, tests that share the database | #160 |
| Pull request and issue templates | #161 |
| The deep-scan skill | #162 |
| fleet's own sessions load fleet's skills | #164 |

Each app then deletes its copies (Runway#657, Waypoint#1021, Darkroom#786). After that, a rule belongs in fleet's block when two apps would word it the same way, and in the app's section otherwise.

## Tasks

Each row is one session and one pull request. All use Opus.

**1. Protect fleet.** Do this first: the apps merge fleet's pin bumps by themselves, so a bad release reaches all three.

| # | Repository | Task | After |
| --- | --- | --- | --- |
| 1.1 | owner | Let `pull_request_target` run in fleet (#121). Every "Agent review" run here since 2026-12-04 has ended in `startup_failure`, 33 of them. GitHub's default block of that event, from 2026-12-02, is the likely cause | |
| 1.2 | fleet | fleet's own merge gate (#165) | 1.1 |
| 1.3 | Infrastructure | Require a pull request and the gate on fleet's `main` (Infrastructure#31) | 1.2 |

**2. Agent rules.** Can run beside part 3.

| # | Repository | Task | After |
| --- | --- | --- | --- |
| 2.1 | fleet | #159, then #160 (they share files) | 1.2 |
| 2.2 | fleet | #161, then #164 (they share files) | 1.2 |
| 2.3 | fleet | #158 (ask Codex on the bot's pull requests), #162, #166 | 1.2 |
| 2.4 | each app | Runway#653, Waypoint#1019, Darkroom#780, then Runway#657, Waypoint#1021, Darkroom#786. Runway#622 looks finished: close it | 2.1 to 2.3 released |

**3. Shared pipelines.** New issues, except where numbered.

| # | Repository | Task | After |
| --- | --- | --- | --- |
| 3.1 | fleet | Composite actions `setup-python-poetry` and `setup-node-app`, used by `verify.yml` first | 1.2 |
| 3.2 | fleet | `fleet shard-tests`, with Waypoint's tests and the result classes | 1.2 |
| 3.3 | fleet | `fleet ci-changes` | 1.2 |
| 3.4 | fleet | `app-ci.yml`, with a fixture app in the Self-test for each kind of database | 3.1 to 3.3 |
| 3.5 | fleet | `docker.yml`: `platforms` and `COMMIT` | 1.2 |
| 3.6 | fleet | `setup-ios`, `ios.yml`, `ios-testflight.yml`; first a throwaway run that shows a called job reads the environment's secrets and variables | 1.2 |

**4. Generated workflows**

| # | Repository | Task | After |
| --- | --- | --- | --- |
| 4.1 | fleet | `fleet workflows` and the settings, for the small callers; `fleet drift` checks them | #166 |
| 4.2 | fleet | `sync.yml`: the permission, the `environment` input, the file check, the body, the gate test | 4.1 |
| 4.3 | fleet | Templates for `docker.yml` and the iOS pair; `docs/adopting.md` rewritten around settings | 3.4 to 3.6, 4.1 |

**5. Move the apps**

| # | Repository | Task | After |
| --- | --- | --- | --- |
| 5.1 | Waypoint, then Runway, then Darkroom | The small callers, generated. `docker.yml`, the iOS pair and Darkroom's `ci.yml` go in `own` until their own task, with Darkroom's `gate-required = ["CI"]`. The pull request shows the gate's required and listened-to lists before and after | 4.2 |
| 5.2 | Waypoint | `docker.yml` on `app-ci.yml`. First, because the shared version is closest to its own | 4.3, 5.1 |
| 5.3 | Runway | The same | 5.2 released a version |
| 5.4a | Darkroom | Darkroom#785, widened: `ci.yml`'s jobs move into `docker.yml`, and `image-checks.yml` appears. `ci.yml` stays as one job that passes, still named "CI", because `main`'s gate requires it. Darkroom#855 can merge before; this removes its `tools/ci_shard.py` | 5.3 |
| 5.4b | Darkroom | `gate-required` loses "CI". The tests are required through "Docker image" by then | 5.4a |
| 5.4c | Darkroom | Delete `ci.yml` | 5.4b |
| 5.5 | Waypoint, then Runway | iOS | 4.3 |

## Rollout and rollback

- **Each 5.x pull request shows** the number of tests before and after for each database, the coverage percentage, and the jobs that ran. Fewer tests stops it. 5.4 also carries the side-by-side list of what is published that Darkroom#785 asks for.
- **An app can't be half moved.** `docker.yml` changes in one pull request, so reverting that pull request restores the old pipeline. In Darkroom that holds until 5.4b; after it, revert 5.4c, 5.4b and 5.4a in that order.
- **A bad fleet release** is reverted in fleet, which is the next patch. Dependabot's three-day cooldown means most bad releases never reach an app. An app that already took one reverts its bump and its content pull request together.
- **If a generated file is wrong in one app,** list it in `own` and edit it by hand while fleet is fixed. Drift stays green, and the entry shows it is temporary.

## The owner's steps

| When | Step |
| --- | --- |
| Now | fleet: Settings, Actions, Policies: allow `pull_request_target` as #121 describes |
| With 1.3 | Apply the Infrastructure change to fleet's ruleset |
| With 2.3 | Create `CODEX_TRIGGER_TOKEN` in each app |
| Before 5.1 | Give the fleet-bot App **Workflows: read and write**, and accept it for the three apps |
| Before 5.1 | Move `FLEET_BOT_PRIVATE_KEY` into an environment only `main` can use |
| Always | Merge each `chore: fleet content vX.Y.Z` |

Moving the key matters. With Workflows permission, whoever holds that key can push a branch whose workflow reads the repository's secrets. As a repository secret, any branch's workflow can read it.

## A new app

1. Add `[tool.fleet.workflows]`, `[tool.fleet.ci]`, `[tool.fleet.image]` and `[tool.fleet.security]`, and the make targets they name.
2. Run `fleet sync --to vX.Y.Z` from that release. It writes the workflows, pinned to its own commit since there are no pins to read, with the blocks, the vendored files and `.fleet/version`.
3. Do steps 5 to 9 of [Adopting, step by step](adopting.md#adopting-step-by-step): the hook, labels, secrets, ruleset and Dependabot's fleet group.

## Open question

**Should every app upload its scan results and still fail on findings?** Today the apps differ:

| | Uploads to code scanning | A Semgrep or Trivy finding fails "Security scans" |
| --- | --- | --- |
| Runway, Waypoint | Yes | No. GitHub's code scanning checks fail only on a new finding above its threshold |
| Darkroom | No, until its ruleset lists those tools or fleet keeps failing the jobs | Yes |

Recommended: `sarif-upload`, `fail-on-findings` and `scorecard` on in all three. Darkroom stays as strict as it is and gains the Security tab, and the runbook's condition is met by fleet's `fail-on-findings`. Runway and Waypoint become stricter: findings already open there would fail their gate, so 5.1 lists them first and fixes or suppresses each one. The alternative is to keep each app as it is, as settings in `[tool.fleet.security]`.
