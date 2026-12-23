# Unified Pipelines 1: fleet Foundations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** fleet's own pull requests go through fleet's merge gate, and the rules, templates and skills the apps repeat ship from fleet.

**Architecture:** Two new caller workflows put fleet behind its own reusable gate. `fleet sync` learns two things: a block can live in `CLAUDE.md`, and vendoring can write into fleet's own tree and into `.github/`. Everything else is content those two carry.

**Tech Stack:** Python 3.11 standard library, `unittest`, GitHub Actions, bash.

**Spec:** [docs/unified-pipelines.md](../../unified-pipelines.md), tasks 1.2 and 2.1 to 2.3. Each task implements one issue. The issue holds the scope and acceptance criteria; the task holds only what the issue leaves open or gets wrong. Read both.

## Global Constraints

- One task, one issue, one pull request, one worktree from a fresh `origin/main`. The description says `Closes #<issue>`.
- Model: Opus at `xhigh` effort for every task (#159's policy; each touches a workflow, a secret, or rules agents follow).
- `fleet_tools` imports only the standard library. No comments or docstrings in Python. Python 3.11 syntax.
- After changing anything a sync ships: `poetry run fleet sync --self`, and commit what it writes.
- Locally, run the test modules the task names (`PYTHONPATH=tests poetry run python -m unittest <modules>`), `poetry run fleet self-check`, and `make lint self-check workflows plugin` once before pushing: that is `make check` without its full test run, which the owner leaves to CI.
- Every pull request adds `changelog.d/<name>.md`. **Only task 5 is `kind: breaking`, with `!` in its title**, as `AGENTS.md` requires for a change to an existing block and as #168 did. It lands last, so the apps meet one major, by hand, together with their clean-up. A second breaking one is a mistake. Check with `poetry run fleet release check --base origin/main --title "<title>"`.
- Draft first, `@codex review` after every push, ready once green.

## Order

| # | Task | Issue | Title (decides the release) | Kind | Starts after | Merges after |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | fleet's merge gate | #165 | `ci: put fleet's pull requests through its own merge gate` | changed, patch | now | the owner's #121 step |
| 2 | Codex on the content pull request | #158 | `feat: ask Codex to review the content pull request` | added, minor | now | 1 |
| 3 | Review caller example | #166 | `docs: show the agent review caller with its label filter and concurrency` | changed, patch | now | 1 |
| 4 | Model policy in `CLAUDE.md` | #159 | `feat: sync one model policy into CLAUDE.md` | added, minor | 2 | 2, and the three app pull requests below |
| 6 | fleet carries its own skills | #164 | `feat: vendor fleet's skills and agents into its own tree` | added, minor | 4 | 4 |
| 7 | Templates | #161 | `feat: vendor the pull request and issue templates` | added, minor | 6 | 6 |
| 8 | Deep-scan skill | #162 | `feat: add the deep-scan skill` | added, minor | 7 | 7 |
| 5 | Shared rules | #160 | `feat!: carry four more shared rules in the mistakes block` | breaking, major | 8 | 8, and its release after 8's |

- **Tasks 1, 2 and 3 can be written in parallel.** They share only `docs/adopting.md`, in different sections.
- **Tasks 4, 6, 7, 8 and 5 run one at a time, in that order.** Each rewrites the fixture consumers through `sync --self`, so two in parallel conflict, or merge cleanly and break `main`. Task 6 comes before task 7, the reverse of the design's 2.2, because task 7 uses the self-vendoring task 6 builds.
- **"After" means merged, not released.** No task reads a released fleet. The `Release` workflow runs one at a time and covers every merge since the last tag, so quick merges may ship as one version. That is fine for all but task 5: merge it only once task 8's release is out, so the earlier ones reach the apps as a minor.

### Why task 1 waits for #121

Every "Agent review" run in fleet ends in `startup_failure`, so no "Second review" status is posted. The gate requires that status on everything but Dependabot's pull requests. Merged today, the gate would hold every pull request at "Waiting for: Second review (not started)" and never mark one ready. `main` has no ruleset yet, so nothing would be locked, only stuck in draft. Dropping the required status to get past this would remove the point of the gate. Write and review the task now; merge it once one "Agent review" run on a fleet pull request starts.

### What the apps see

1. Dependabot offers a release once it is three days old, and each app's gate merges the bump. The callers don't change, and no task here adds a required input or secret.
2. The content sync then opens or rewrites one pull request, `chore: fleet content vX.Y.Z`. The owner merges it. Until an app's own caller passes `CODEX_TRIGGER_TOKEN` (task 2), someone still comments `@codex review` there.

| Task | In that content pull request | Until the app's clean-up (Runway#657, Waypoint#1021, Darkroom#786) |
| --- | --- | --- |
| 4 | The policy, added at the end of `## Model routing` in `CLAUDE.md` | **Conflicts with the app's own text** in Runway ("cheapest model") and Waypoint ("Sonnet wherever it can") |
| 7 | The app's three templates, replaced | `AGENTS.md` may name a section of the old template |
| 8 | `fleet-deep-scan` | Waypoint has two deep-scan skills that agree |
| 5 | None: it is a major, so `sync.yml` opens a migration issue instead | Nothing changes. The clean-up runs `fleet sync --to <the major>` and removes the app's own copies in the same pull request, so no rule is ever said twice |

**The conflict in task 4 is avoided by order.** Runway#653, Waypoint#1019 and Darkroom#780 replace each app's section with the exact words of the block and depend on nothing. Merge all three before task 4 merges. The block then repeats the same words until the clean-up removes the app's copy. They are Sonnet tasks by their own issues, and the only app work this plan needs; the clean-ups come with task 5's major.

## What the issues get wrong today

| Issue | Stale or impossible | Do instead |
| --- | --- | --- |
| #159 | "`agent-task` SKILL.md: the same two bullets, and a test". Since #168 the skill says the app's `CLAUDE.md` decides the model | Leave the skill alone. Skip that scope item and its test |
| #160 | `kind: added`. It adds rules to a block every app has, which `AGENTS.md` calls breaking, and Darkroom has no rule of its own about tests that share the database | `kind: breaking`, and `feat!:` |
| #160 | "`tests/test_sync_agents.py` as it stands". It pins the item list | Extend `SHARED_MISTAKES` |
| #161 | #168 made the skill follow the repository's template, its own list being the fallback. The template and that list must still match | As the issue says |
| #161 | `tests/test_sync_workflow.py` holds that a sync writes nothing under `.github/` | Narrow it to `.github/workflows/` (task 7) |
| #162 | "Linked at fleet's repository". `test_the_skills_hold_nothing_personal_or_app_specific` forbids `https://` and the owner's name in a skill | Name the runbook as fleet's `docs/deep-scan.md`, "linked from the reminder issue and from this repository's `AGENTS.md`" |
| #165 | "zizmor adds no ignore beyond the local path's". `workflow_run` and `issue_comment` need the ignores the documented callers carry | Those two ignores, word for word, and no other |
| #165 | Proof by a `workflow_dispatch` run before merging. GitHub dispatches only a workflow that is on `main` | Prove it on the next pull request (task 1, last step) |
| #158 | "When the head didn't change, it comments nothing". Every run makes a new commit, so the head always changes | Don't push when the result is the same (task 2) |

## Review Focus

- The Codex token has expired or lacks access: the content pull request is still opened and the job stays green, with a warning (task 2).
- The weekly sync runs while an unchanged content pull request is open: no push, no comment, no second review (task 2).
- `CLAUDE.md` holds a broken fleet marker: `fleet sync` stops before writing any file, `AGENTS.md` included (task 4).
- Content synced by an older fleet, which had no `CLAUDE.md` block: `fleet drift` stays green on Dependabot's bump (task 4).
- A skill is deleted from fleet's plugin: `sync --self` removes fleet's own copy, and `self-check` fails until it does (task 6).

---

### Task 1: fleet's merge gate (#165)

**Files:**
- Create: `.github/workflows/merge-gate-caller.yml`, `.github/workflows/merge-gate-threads-caller.yml`
- Modify: `.github/workflows/agent-review-caller.yml`, `fleet_tools/self_check.py`, `AGENTS.md`, `docs/release.md`
- Test: `tests/test_agent_review_workflow.py`, `tests/test_merge_gate_threads_caller.py`, `tests/test_self_check.py`, `tests/test_sync_agents.py`

**Interfaces:**
- Produces: workflow names `Merge gate` and `Merge gate threads`; in `self_check.py`, `RISKY_CALLERS = ("agent-review-caller.yml", "merge-gate-caller.yml", "merge-gate-threads-caller.yml")` and `check_risky_callers(source: str) -> list[str]`.

Both callers are the documented ones in `docs/adopting.md` ("Merge gate", and the second snippet of "Open review threads") with `uses: ./.github/workflows/…` and the local-path ignore `agent-review-caller.yml` carries. The gate's `workflow_run` list is `[fleet CI, Release check, Self-test]`. Its inputs beyond `sha` and `pr` are the issue's three. `auto-ready` stays unset. The threads caller passes `merge-gate-workflow: merge-gate-caller.yml` in both jobs.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_agent_review_workflow.py, CallerTest
def test_the_review_starts_fleets_own_merge_gate(self) -> None:
    job = mapping(mapping(mapping(self_check.parse(CALLER.read_text(encoding="utf-8")))["jobs"])["review"])
    self.assertEqual(mapping(job["with"])["merge-gate-workflow"], "merge-gate-caller.yml")

def test_the_gate_requires_fleets_three_workflows_and_codex_and_merges_nothing(self) -> None:
    text = (WORKFLOWS / "merge-gate-caller.yml").read_text(encoding="utf-8")
    workflow = mapping(self_check.parse(text))
    self.assertEqual(workflow["name"], "Merge gate")
    self.assertEqual(mapping(mapping(workflow["on"])["workflow_run"])["workflows"], "[fleet CI, Release check, Self-test]")
    self.assertIn("      required-workflows: |\n        fleet CI\n        Release check\n        Self-test\n", text)
    inputs = mapping(mapping(mapping(workflow["jobs"])["gate"])["with"])
    self.assertEqual((inputs["require-codex-review"], inputs["automerge-dependabot"]), ("true", "false"))
    self.assertEqual(set(inputs), {"sha", "pr", "required-workflows", "require-codex-review", "automerge-dependabot"})

# tests/test_self_check.py
def test_each_caller_with_a_write_token_must_be_always_risky(self) -> None:
    source = (ROOT / ".github/workflows/agent-review-caller.yml").read_text(encoding="utf-8")
    self.assertEqual(self_check.check_risky_callers(source), [])
    for caller in self_check.RISKY_CALLERS:
        without = source.replace(f"        .github/workflows/{caller}\n", "")
        self.assertEqual(len(self_check.check_risky_callers(without)), 1, caller)
        self.assertIn(caller, self_check.check_risky_callers(without)[0])
```

Also: the threads caller names the gate caller in both jobs (`tests/test_merge_gate_threads_caller.py`, which already checks every `issue_comment` workflow for the missing group), and run `run_zizmor` over both new files there, expecting exit 0.

- [ ] **Step 2: Run them.** `PYTHONPATH=tests poetry run python -m unittest test_agent_review_workflow test_merge_gate_threads_caller test_self_check`. Expected: the new tests fail.
- [ ] **Step 3: Add the two callers, and both to `second-review-always`.** `test_the_exempt_workflows_are_fleets_own_ci_only` must keep passing unchanged. Remove the caller comment that says fleet has no gate.
- [ ] **Step 4: Implement `check_risky_callers`.** Read the block with a regular expression, as `always_risky_in_caller()` in the tests does: `parse` drops a block scalar's text. Call it from `check()` when `agent-review-caller.yml` exists.
- [ ] **Step 5: `AGENTS.md`, outside the blocks.** One bullet replaces "fleet has no merge gate": the gate requires "fleet CI", "Release check", "Self-test", "Second review" and Codex, it marks a passing draft ready, and Dependabot's pull requests are the owner's to merge. Match `docs/release.md`. In `tests/test_sync_agents.py`, rename the test at "mark ready by hand while fleet has no merge gate" to `test_fleets_own_agents_md_says_which_workflows_its_gate_requires`, and assert the five names and that "fleet has no merge gate" is gone.
- [ ] **Step 6: Run the four modules and `fleet self-check`.** Expected: pass. Commit.
- [ ] **Step 7: Before the owner merges,** confirm a fleet "Agent review" run has started since the #121 step: `gh api "repos/AnthonyPluth/fleet/actions/workflows/agent-review-caller.yml/runs?per_page=1" --jq '.workflow_runs[0].conclusion'` is not `startup_failure`. This pull request has no gate of its own, so its agent marks it ready by hand.
- [ ] **Step 8: Prove it on task 2's or task 3's pull request:** its head shows "Merge gate", pending until Codex and "Second review" are in, then success and marked ready. Link it on #165. Then Infrastructure#31 can require it.

### Task 2: Ask Codex on the content pull request (#158)

**Files:**
- Modify: `.github/workflows/sync.yml`, `.github/workflows/self-test.yml`, `docs/adopting.md`
- Test: `tests/test_sync_workflow.py`

**Interfaces:**
- Produces: secret `CODEX_TRIGGER_TOKEN` (optional); the push step gains `id: push` and outputs `number` and `moved` (`true` or `false`); a new step named `Ask Codex to review the pull request`.

**When not to push.** After committing, the push step reads the branch's current head from `repos/$REPO/git/ref/heads/$BRANCH` (a 404 means there is none). It skips the push and sets `moved=false` when a pull request is open, that commit's tree equals the new commit's (`git rev-parse HEAD^{tree}`) and its only parent is the new commit's parent. Otherwise it pushes as today and sets `moved=true`. The title and body are updated either way. A new base commit therefore still rebuilds the branch.

- [ ] **Step 1: Write the failing tests** in `SyncWorkflow` and a new class `CodexRequest`, which runs the two steps' scripts with `script_of`, a local bare repository for `git push`, and a stub `gh` that records its arguments and its `GH_TOKEN`:

| Test | Asserts |
| --- | --- |
| `test_only_the_codex_token_reaches_the_codex_step` | The step's `env` is `CODEX_TRIGGER_TOKEN`, `REPO`, `NUMBER`; no `steps.token` or `github.token` in it; `CODEX_TRIGGER_TOKEN` appears in no other step |
| `test_a_moved_head_is_asked_for_once` | One recorded call: `api -X POST repos/o/r/issues/7/comments -f body=@codex review`, with the Codex token |
| `test_without_the_secret_it_says_so_and_posts_nothing` | Exit 0, no call, stdout starts `::notice::` and names `CODEX_TRIGGER_TOKEN` |
| `test_a_refused_comment_is_a_warning` | The stub exits 1; the step exits 0 and prints `::warning::` |
| `test_the_same_content_is_not_pushed_again` | Same tree and parent with an open pull request: no push, `moved=false`, title and body still updated |
| `test_a_new_base_or_a_new_tree_is_pushed` | `moved=true` for each |

- [ ] **Step 2: Run them.** `PYTHONPATH=tests poetry run python -m unittest test_sync_workflow`. Expected: the new tests fail.
- [ ] **Step 3: Implement.** The new step runs `if: steps.push.outputs.moved == 'true'`. The existing "Dry run" step also prints `(dry run) would comment on the pull request: @codex review` for `sync`. It reads no token.
- [ ] **Step 4: Self-test.** The `sync-minor` case already runs in dry run and shows the line in its log. A case without the secret can't run there, since a fixture never reaches the push; the unit test above covers it. Say so in the pull request.
- [ ] **Step 5: `docs/adopting.md`** as the issue says, naming the token's owner (a person Codex answers), its scope (the one repository, pull requests read and write) and that it expires.
- [ ] **Step 6: Run the module, zizmor on `sync.yml` and `fleet self-check`.** Expected: pass, no new ignore. Commit.

### Task 3: The review caller example (#166)

**Files:**
- Modify: `docs/adopting.md` ("Agent review")
- Test: `tests/test_agent_review_workflow.py`

No file under `tests/fixtures/` holds this caller, and the Self-test calls the reusable workflow directly, so only the document changes. The example's `if:`, `concurrency:` and permissions are Runway's (`.github/workflows/agent-review.yml` there, at `08487dd`), byte for byte without its comments.

- [ ] **Step 1: Write the failing test**

```python
class DocumentedCallerTest(unittest.TestCase):
    def test_only_a_trigger_label_or_removing_keep_draft_starts_the_job(self) -> None:
        self.assertEqual(self.condition(), (
            "!contains(fromJSON('[\"labeled\", \"unlabeled\"]'), github.event.action) || "
            "(github.event.action == 'unlabeled' && github.event.label.name == 'keep-draft') || "
            "(contains(fromJSON('[\"security\", \"safety-critical\"]'), github.event.label.name) && "
            "(github.event.action == 'labeled' || github.event.sender.login == github.repository_owner))"))

    def test_a_label_event_never_cancels(self) -> None:
        self.assertEqual(self.concurrency()["cancel-in-progress"],
                         "${{ !contains(fromJSON('[\"labeled\", \"unlabeled\"]'), github.event.action) }}")
        for part in ("github.event.pull_request.number", "'keep-draft'", "'label'", "'push'"):
            self.assertIn(part, self.concurrency()["group"])
```

`condition()` reads the folded `if:` from the snippet's source (`snippets()` in `test_checks_workflows`) and joins its lines with single spaces. `concurrency()` is the parsed mapping.

- [ ] **Step 2: Run it.** `PYTHONPATH=tests poetry run python -m unittest test_agent_review_workflow`. Expected: fails, the example has neither key.
- [ ] **Step 3: Update the example,** with two sentences after it: a label event for any other label starts nothing; a push cancels the review of the push before it, while a label run is never cancelled, so the review a label asked for always finishes.
- [ ] **Step 4: Run the module and `fleet self-check`.** Expected: pass. Commit.

### Task 4: One model policy in `CLAUDE.md` (#159)

**Files:**
- Create: `agents-md/sections/model-routing.md`
- Modify: `fleet_tools/agents_md.py`, `sync.py`, `drift.py`, `release.py` (`agents_errors`), `sync_workflow.py` (both bodies), `.github/workflows/sync.yml` (the commit message), `tests/sync_fixture.py` (`expected`), `CLAUDE.md`, `docs/adopting.md`
- Test: `tests/test_sync_agents.py`, `test_drift.py`, `test_self_check.py`, `test_sync_workflow.py`

**Interfaces, in `agents_md.py`:**
- `CLAUDE = "CLAUDE.md"`, `FILES = (AGENTS, CLAUDE)`; `ORDER` ends with `"model-routing"`.
- `Section` gains `file: str = AGENTS`. `parse_section` reads the optional field `file` and raises `MarkerError` naming the section for a value not in `FILES`.
- `in_file(shipped: dict[str, Section], file: str) -> dict[str, Section]`.
- `blocks`, `outside` and `sync` gain a last parameter `file: str = AGENTS`, used in their errors. Callers pass `sync` only that file's sections, so a block in the wrong file is "ships no … block".
- `drift.check_blocks` gains the same parameter.

**Behaviour to pin:**
- `sync()` and `sync_self()` render both files before writing either. `sync_self`'s snapshot covers `CLAUDE.md`.
- `drift` finds a missing `CLAUDE.md` block from `.fleet/version`, since a file with no block has no marker to read a version from. A version whose sections have no `CLAUDE.md` block asks for none.
- One version across the markers of both files and `.fleet/version`.
- `drift`'s summary reads `4 AGENTS.md blocks, 1 CLAUDE.md block, …`, leaving the second part out at zero.
- `release.agents_errors` checks fleet's own `CLAUDE.md` the same way, and `HELP` in `self_check.py` says so.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_sync_agents` | `test_the_model_policy_is_the_owners_text_in_claude_md` | `SHIPPED["model-routing"]` has `file == "CLAUDE.md"`, `heading == "Model routing"` and the issue's text exactly, `>` marks removed |
| | `test_a_section_for_any_other_file_is_refused` | `file: README.md` raises `MarkerError` naming the section |
| | `test_sync_inserts_the_policy_under_its_heading_and_keeps_the_rest` | Text before and after is byte for byte the same |
| | `test_sync_without_a_claude_md_creates_one` | The file is `## Model routing`, a blank line and the block |
| | `test_a_broken_marker_in_claude_md_writes_nothing` | Exit 2, `CLAUDE.md` named, `AGENTS.md` and `.fleet/version` unchanged |
| `test_drift` | `test_an_edited_or_missing_model_policy_fails` | Each problem starts `CLAUDE.md:` |
| | `test_content_from_before_the_policy_needs_no_claude_md` | Content at a tag without the section: no problem |
| | `test_a_block_in_the_wrong_file_fails` | The policy in `AGENTS.md` is a problem |
| `test_self_check` | `test_fleets_own_claude_md_must_equal_the_section` | One edited character fails |

- [ ] **Step 2: Run the four modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement** the interfaces and behaviour above. Update the tests that count blocks or list headings and `drift`'s summary line.
- [ ] **Step 4: Remove fleet's own wording** under `## Model routing` in `CLAUDE.md`, then run `poetry run fleet sync --self`. Run it again. Expected: "already; nothing changed".
- [ ] **Step 5: Bodies, commit message and `HELP` texts** say "the `AGENTS.md` and `CLAUDE.md` blocks". `docs/adopting.md`: the `file` field, the block, and `default-model: opus` in the Agent tasks example. The input's own default stays `sonnet`.
- [ ] **Step 6: Run the four modules and `fleet self-check`.** Expected: pass. Commit.
- [ ] **Step 7: Before the owner merges,** check that Runway#653, Waypoint#1019 and Darkroom#780 are closed by merged pull requests. If not, add `keep-draft` and say which it waits for.

### Task 5: Four shared rules (#160)

**Files:**
- Modify: `agents-md/sections/mistakes.md`, `docs/adopting.md`, and what `sync --self` writes
- Test: `tests/test_sync_agents.py`

- [ ] **Step 1: Extend `SHARED_MISTAKES`** with `"Private data in logs"`, `"Personal data in the repository"`, `"Time zones"`, `"Tests that share the database"`, in that order. Run the module. Expected: `test_mistakes_lists_the_shared_items_each_with_its_parenthesis` fails.
- [ ] **Step 2: Add the four items** after "Verification that doesn't cover the change", in the issue's words. `test_nothing_app_specific_in_the_blocks` forbids "Postgres" and app names, so keep them out. Each parenthesis starts `human-judged: ` or `partly checked: `.
- [ ] **Step 3: `poetry run fleet sync --self`,** then update the block's list in `docs/adopting.md`.
- [ ] **Step 4: The fragment** is `kind: breaking` and says what an app does: move its pins to this major, run `fleet sync --to vX.Y.Z`, then trim its own copies as Runway#657, Waypoint#1021 and Darkroom#786 describe.
- [ ] **Step 5: Run the module, `fleet self-check` and `fleet release check` with the title.** Expected: pass. Commit.

### Task 6: fleet carries its own skills and agents (#164)

**Files:**
- Modify: `fleet_tools/vendor.py`, `sync.py` (`sync_self`), `self_check.py`, `AGENTS.md`
- Create (written by the command): `.claude/skills/fleet-*/`, `.claude/agents/fleet-*.md`
- Test: `tests/test_sync_vendor.py`, `tests/test_self_check.py`

**Interfaces, in `vendor.py`:**
- `note(text, version: str | None, source)`, `render(sources, version: str | None)` and `sync(root, version: str | None, shipped)`. With `None` the line is ``vendored from fleet ({source}) by `fleet sync --self`; edit the source, not here: `fleet self-check` fails on any change``.
- `NOTED` matches both forms, so a retired copy is recognised and removed. `SKILL_NOTE` keeps requiring a version: in an app, a skill without one is not vendored.
- `NOT_IN_FLEET = {Path(".claude/hooks/fleet-session-start.sh"), Path("tools/fleet")}` and `own(root: Path) -> dict[Path, Vendored]`: the working tree rendered with `None`, less `NOT_IN_FLEET`.
- `own_errors(root: Path) -> list[str]`, called by `self_check.check`: a missing copy, a differing copy, and a `fleet-*` file under `.claude/skills` or `.claude/agents` with no source.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_sync_vendor` | `test_fleets_own_tree_carries_every_skill_and_agent_with_no_version` | One `fleet-<name>` directory per plugin skill and both agents; no `v\d` in the note line; neither the hook nor `tools/fleet` exists |
| | `test_self_sync_is_idempotent_and_drops_a_retired_skill` | A second run changes nothing; after deleting a source skill its copy goes |
| | `test_a_failed_self_sync_restores_a_retired_copy` | With a source skill deleted and a fixture consumer that fails to sync, fleet's `.claude/` is as it was |
| | `test_an_unversioned_skill_is_not_vendored_in_an_app` | `is_vendored_skill` is false for fleet's own copy |
| `test_self_check` | `test_an_edited_missing_or_stray_copy_fails` | One error for each, naming the file |

- [ ] **Step 2: Run both modules.** Expected: the new tests fail.
- [ ] **Step 3: Implement.** `sync_self` adds `own(root)`'s targets and every file `vendor.reserved(root)` finds to its snapshot, so a failure later in the run removes the new copies and puts back the retired ones.
- [ ] **Step 4: `poetry run fleet sync --self`,** then the two `AGENTS.md` lines the issue names. The fixture consumers must not change.
- [ ] **Step 5: Run both modules and `fleet self-check`.** Expected: pass. Commit.

### Task 7: The pull request and issue templates (#161)

**Files:**
- Create: `templates/github/pull_request_template.md`, `templates/github/ISSUE_TEMPLATE/agent-task.md`, `templates/github/ISSUE_TEMPLATE/config.yml`
- Modify: `fleet_tools/vendor.py`, `pyproject.toml` (`[tool.poetry].include` gains `templates/github/**/*`, in the sdist and the wheel), `.github/workflows/sync.yml` (the sparse checkout gains `templates`), `docs/adopting.md`, `AGENTS.md`, and what `sync --self` writes
- Test: `tests/test_sync_vendor.py`, `test_sync_workflow.py`, `test_agent_task.py`, `test_drift.py`

**Interfaces:**
- Consumes: `vendor.own` and `own_errors` (task 6). The three templates are not in `NOT_IN_FLEET`, so fleet gets them too.
- Produces: three entries in `vendor.FILES`, from `templates/github/<path>` to `.github/<path>`.

The vendored line is a YAML comment in `config.yml` and in `agent-task.md`'s front matter, and an HTML comment at the top of the pull request template. A person writing a pull request in the browser sees that line in the box, but it doesn't show once posted.

- [ ] **Step 1: Write the failing tests**

| Module | Test | Asserts |
| --- | --- | --- |
| `test_sync_vendor` | `test_the_templates_replace_an_apps_own` | Different files at the three targets become fleet's |
| | `test_every_vendored_source_is_in_the_package` | Every source `vendor.working_tree(ROOT)` finds matches a path in `[tool.poetry].include`, for both formats. `working_tree` skips a missing source without a word, so an installed fleet would sync no templates and report success |
| | `test_the_issue_template_and_the_skill_list_the_same_sections` | The template's bold headings equal the skill's fallback list, in order: Context, Scope, Out of scope, Acceptance criteria, Tests, Depends on, Model |
| | `test_the_pull_request_template_keeps_the_verification_markers` | Both `fleet-verification` marker lines are there |
| `test_agent_task` | `test_the_model_is_read_from_an_issue_written_from_the_template` | The template with `Sonnet: a rename.` under Model gives `claude-sonnet-5-5`; unfilled, it gives `None` |
| `test_sync_workflow` | `test_nothing_a_sync_writes_is_a_workflow` | Replaces `test_nothing_a_sync_writes_lives_under_github`: no target starts with `.github/workflows/`, and those under `.github/` are exactly the three |

In `SyncWritesNoWorkflow`, `changed_by_a_sync` and its two callers compare `.github/workflows`, not `.github`.

- [ ] **Step 2: Run the four modules.** Expected: the new tests fail.
- [ ] **Step 3: Write the templates** as the issue describes. The pull request template is fleet's current one.
- [ ] **Step 4: Add the entries, the package paths and the sparse path,** then `poetry run fleet sync --self`. Build the wheel once (`poetry build -f wheel -o "$(mktemp -d)"`) and check that it lists the three templates. `FixtureMode` fails if the sparse checkout misses a file the sync needs.
- [ ] **Step 5: `docs/adopting.md` and `AGENTS.md`** as the issue says, and one sentence: an app that wants another template asks fleet, since its own is replaced.
- [ ] **Step 6: Run the four modules and `fleet self-check`.** Expected: pass. Commit.

### Task 8: The deep-scan skill (#162)

**Files:**
- Create: `plugins/fleet/skills/deep-scan/SKILL.md`
- Modify: `docs/deep-scan.md`, `docs/adopting.md`, `docs/drift.md` (the Skills row), `.claude-plugin/marketplace.json`, and what `sync --self` writes
- Test: `tests/test_sync_vendor.py`

- [ ] **Step 1: Write the failing test** `test_the_deep_scan_skill_keeps_a_finding_private`: the skill holds the phrases "never goes into a public issue", "draft security advisory", "Deep security scan due", "`verification.status`", "the report directory is never committed" and "## Deep security scans", and its description names the "Deep security scan due" issue.
- [ ] **Step 2: Run the module.** Expected: fails, no such skill.
- [ ] **Step 3: Write the skill** from the issue's list, with the runbook named as the table above says. A repository whose `AGENTS.md` has no "Deep security scans" section: ask the owner for the settings rather than choosing.
- [ ] **Step 4: Name `deep-scan`** in the marketplace's description, `docs/adopting.md`'s skill list and `docs/drift.md`'s Skills row (`test_every_skill_is_named_where_the_skills_are_listed` checks all three), then `poetry run fleet sync --self`.
- [ ] **Step 5: Run the module, `claude plugin validate --strict plugins/fleet/skills` and `fleet self-check`.** Expected: pass. Commit.

---

## Afterwards

The apps: merge the content pull requests for tasks 4, 6, 7 and 8. Then one pull request per app moves it to task 5's major, syncs, and does its clean-up: Runway#657, Waypoint#1021, Darkroom#786. The next plan covers tasks 3.1 to 3.6 of the design.
