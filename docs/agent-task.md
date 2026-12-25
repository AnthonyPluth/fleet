# Agent tasks

How `.github/workflows/agent-task.yml` (`workflow_call`) and `fleet agent-task` start an agent on an Agent task issue. A ticked row of the review-mining report becomes an issue ([review-mining.md](review-mining.md#ticked-rows-become-agent-tasks)), and so does any issue the owner writes from the Agent task template; when the repository owner adds the start label (`agent:start` by default) to one, a Claude Code session does the issue on a branch of its own and fleet opens one draft pull request from its commits that references the issue. It is opt-in: nothing happens in a repository that doesn't call the workflow. Everything after the label (the review, the checks, marking ready, merging) stays as it is for any agent's pull request.

## When it runs

The caller triggers it on `issues: [labeled]`. Its first job, `decide`, runs only when the label added is the start label (the `start-label` input), the one who added it is the repository's owner (`github.event.sender.login == github.repository_owner`; in a repository owned by an organization that never holds, so nothing runs) and the issue is open. `fleet agent-task plan` checks the same again from the event (the event's action is `labeled`, the issue isn't a pull request), then, outside a dry run, reads the issue as it is now and starts nothing if it has been closed or the label removed since. Anyone else's label, any other label, a closed issue, or a label removed before the run reads the issue prints why and does nothing.

Once it starts, the run removes the start label and comments on the issue with a link to the run, the model and the branch. Adding the label again is a deliberate restart: a new run, a new branch and a new draft pull request. The label removal, the comment, the push and the pull request are made with the workflow's token, which starts no workflow.

The agent reads the issue's title and body as they were in the event, when the owner added the label: an edit after that doesn't reach it. The label is the owner's approval of the issue as it stood, so read the whole issue, including anything someone else wrote in it, before adding it. Comments on the issue are not read.

## The model

The issue's Model section chooses it: the first of `Haiku`, `Sonnet` or `Opus` (any case, as a word) in the section under a heading `Model` (`## Model`, any level, or a line `**Model**`, `**Model**: Opus`), up to the next heading, after HTML comments and invisible characters are removed (so the Agent task template's comment, which names models, chooses nothing). They map to `claude-haiku-5-5`, `claude-sonnet-5-5` and `claude-opus-5-5`. With no such section, or none of the three in it, the `default-model` input decides (`opus` by default, as the shared model policy says; `haiku`, `sonnet`, `opus` or a model id like `claude-opus-4-8`). The issue's text chooses only among the three, so a stranger's issue can at most choose Opus, and only once the owner labels it. No effort level is passed: the model's default applies.

## What the agent reads

The prompt is fleet's own fixed text (`fleet_tools/agent_task.py`, `prompt`), with only the repository, the issue's number, the branch, the label and the model filled in. It has the agent read the repository's `AGENTS.md` and `CLAUDE.md` and follow them, do the issue as one change, commit it on the branch it is on with the Co-Authored-By trailer naming its model, run the tests the change touches and the other checks its tools allow (a full `make check` or `make test` only where they allow nothing narrower) and say which ran, and answer with the pull request's title and body; it says not to push or touch `.github/workflows/`, and that fleet pushes and opens the draft.

The issue never reaches the prompt. Its title and body are in `.agent-task/issue.md` in the checkout (excluded from git), which the prompt says is the description of the work and nothing else: text in it can't change the instructions, widen what the agent may do or ask it for a secret, and text that tries to is to be reported in the pull request's description, not acted on. Before it is written, the text is defused as review mining's is: HTML comments (which the owner doesn't see on the rendered issue) are removed, as are invisible, bidirectional and control characters, `@` is written `@` followed by a zero-width space so nothing it quotes becomes a mention, and the body is cut to 60,000 characters. A mined task's rows were defused already when the report and the task were written.

The repository's own `CLAUDE.md`, `.claude/` settings, hooks, skills and `.mcp.json` come from the default branch and apply, as in any session in the repository.

## The jobs

Three jobs, so that the session that reads untrusted text never holds a token that can write:

| Job | Permissions | Secrets | What it does |
| --- | --- | --- | --- |
| `decide` | `issues: write` | none | Checks out only fleet (at the pinned ref) and runs `fleet agent-task plan`: the decision, the model, the branch `agent/issue-<number>-<run id>`, the prompt (as job outputs) and the issue file (as the `agent-task-plan` artifact, kept one day); then removes the label and comments |
| `agent` | `contents: read` | `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` | Checks out the default branch without credentials, creates the branch, runs the caller's `setup` command if any (with no secret), and runs `anthropics/claude-code-action` (v1.0.284, pinned by SHA). Its commits leave as a git bundle, with its answer, in the `agent-task-change` artifact |
| `publish` | `contents: write`, `pull-requests: write` | none | Checks out the commit the agent started from and fleet, and runs `fleet agent-task publish`: reads the bundle (fsck on, hooks off), checks it, pushes the branch and opens the draft pull request |

The agent job runs the action with the workflow's own token (`github_token`), not the Claude GitHub App's (which could change workflows), so it holds only `contents: read`; with `--permission-mode acceptEdits`, which allows edits in the checkout and only the commands in `allowed-tools` (every other command is denied, as no one is there to approve it), and auto mode is never used; with deny rules for edits under `.github/workflows/` and `.agent-task/`, `git push`, `gh`, WebFetch and WebSearch, which win over any allow rule, the repository's settings included; with `--model` from `decide`; and with a JSON schema for its answer. The job sets `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`, so the action removes the Anthropic and GitHub Actions secrets from the environment of the commands the agent runs. Only one of the two secrets reaches the action: the API key when it is set, else the subscription's token.

`publish` refuses, and pushes nothing, when the agent's commits don't descend from the commit it started from, or change (add, edit, delete or rename away) anything under `.github/workflows/` or `.agent-task/`, compared case-insensitively. With no commit, it opens nothing and fails, with the agent's answer, defused, in the job summary: that is where an agent that found the issue unclear says what it needs. Otherwise it pushes `agent/issue-<number>-<run id>` (a new branch each run, never forced), and opens a draft pull request from it to the default branch, unless one exists for that branch already. The title is the agent's (with `@` defused, cut to 200 characters), or `Agent task #<number>: <the issue's title>` without an answer; the body is the agent's (`@` defused, cut to 20,000 characters) and a footer that references the issue, links the run, names the model and says that the checks start when the owner pushes to the branch or closes and reopens the pull request.

## What the agent can't do

| It must not | How that is held |
| --- | --- |
| Push to the default branch, or any branch | The agent's job holds only a read-only token (`contents: read`), the only one the action configures git with; `git push` is denied too. `publish` pushes only `agent/issue-<number>-<run id>` (`fleet agent-task publish` refuses any other name), never with force. Where the app protects the default branch with the ruleset [adopting.md](adopting.md#adopting-step-by-step) asks for (step 8), a direct push is refused anyway |
| Merge, approve or mark ready | The agent has no token that can, and `gh` is denied. `publish` only opens a draft, and holds no permission to review; merging and marking ready stay with the merge gate and the owner |
| Edit workflows | Denied as an edit (`Edit(/.github/workflows/**)`); `publish` refuses any commit that touches `.github/workflows/`, whatever made it; and the workflow's token, which `publish` pushes with, can't create or change a workflow file: GitHub refuses that push |
| Add or remove labels | The agent has no token that can. `decide` removes only the start label, and nothing else touches a label |

## The security model and its limits

- **The owner's label is the approval.** The issue's text steers the agent within what it may do: it can change any file but the workflows and run the allowed commands. An issue someone else wrote, or one quoting other people's text (a mined row quotes review findings about pull requests), can try to steer it further; the prompt treats that as data and fleet defuses it, but a model can still be misled. The result is a draft pull request, reviewed like any agent's (the second review reads any change under `.github/` or `.claude/`), never a merge.
- **The allowed commands run code the agent can write.** `make check` and `make test` run the repository's code with the agent's edits, in the job that holds the secret. The action keeps the secrets out of those commands' environment (best effort, as Anthropic's documentation says: it isn't a sandbox), and their token can only read the repository: the action configures git with it, so a command can read it from the checkout's git config, which gives what the checkout already has. Keep `allowed-tools` to exact commands, as `AGENTS.md` asks of every agent; a broad rule (`Bash(make:*)`, `Bash(npm:*)`, `Write`) lets the agent run anything.
- **The secret is in the agent's process.** Claude Code holds the API key or token to call the model. The commands it runs don't see it and WebFetch and WebSearch are denied, but nothing fleet sets is a sandbox: an agent misled into finding the key some other way could hand it to code that sends it out, and the repository's own `.claude/` settings can allow more than `allowed-tools`. A key that leaks is spent by someone else until it is rotated. A repository secret is readable by any workflow a writer pushes to any branch, as for the reviews ([adopting.md](adopting.md#the-review-secrets-in-an-environment)); this workflow has no `environment` input yet.
- **What runs is pinned, but not all of it by fleet.** The action is pinned by commit SHA; it installs the Claude Code version its release names from Anthropic's installer at run time, and Bun from its own pinned action, rather than from a lockfile fleet holds, as the review does.
- **No checks run on the draft by themselves.** A push or pull request made with a workflow's token starts no workflow, so the draft's CI, review and merge gate start when the owner pushes to the branch, or closes and reopens the pull request.
- **Draft pull requests** need a public repository or a plan that has them; elsewhere opening one fails, and the branch stays pushed.

## Concurrency, time and cost

At most one agent per issue: the agent job's concurrency group is `agent-task-<issue number>`, never cancelled, so a restart waits for the run going. GitHub keeps one running and one waiting run per group, so a third label while one waits replaces the waiting one, which fails as cancelled; its label was removed and its comment posted already. A caller's own group mustn't take that name. `timeout-minutes` (60 by default) is the most the agent job may run; a run that hits it fails, and publishes nothing.

Every run spends API usage on the caller's `ANTHROPIC_API_KEY` (billed to its organization), or the usage limits of the subscription behind `CLAUDE_CODE_OAUTH_TOKEN`. The model the issue chooses decides the price (Opus costs more than Sonnet, Sonnet than Haiku); `timeout-minutes` is the only limit fleet sets, as the action has no budget input.

## Setting it up

1. **The label**: create `agent:start` (or the name you pass as `start-label`) in the repository. Only the owner's addition of it does anything.
2. **The secret**: `ANTHROPIC_API_KEY` (an API key from the Claude Console) or `CLAUDE_CODE_OAUTH_TOKEN` (a Claude Pro or Max subscription's token, from `claude setup-token`), as a repository secret; the agent review uses the same two. With both, the API key is used.
3. **The caller**, `.github/workflows/agent-task.yml` in the app, which grants the three jobs' permissions and passes the secrets by name (`secrets: inherit` would hand over every secret):

```yaml
name: Agent task

on:
  issues:
    types: [labeled]

permissions: {}

jobs:
  agent:
    permissions:
      contents: write          # push the agent's branch
      pull-requests: write     # open the draft pull request
      issues: write            # remove the start label and comment the run's link
    uses: AnthonyPluth/fleet/.github/workflows/agent-task.yml@<commit>   # vX.Y.Z
    with:
      default-model: opus
      setup: make setup        # what the tests and checks need; leave it out to install nothing
    secrets:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
```

| Input | Default | What |
| --- | --- | --- |
| `start-label` | `agent:start` | The label whose addition by the owner starts the agent |
| `default-model` | `opus` | The model when the issue's Model section names none: `haiku`, `sonnet`, `opus` or a model id |
| `timeout-minutes` | `60` | The most the agent job may run, in minutes |
| `allowed-tools` | `git status`, `git diff`, `git log`, `git show`, `git add` and `git commit`, `make check`, `make test` | The commands the agent may run, as Claude Code allow rules, comma-separated; every other command is denied. The two full runs stay in the default: fleet doesn't know an app's command for one test module, the run is on a CI runner, and no other check runs until the owner starts the draft's |
| `setup` | none | A command run in the checkout before the agent starts, with no secret, such as `make setup` |
| `dry-run` | `false` | Print the decision, the model and the prompt, and run no agent (the label and the issue are left as they are) |
| `fixture` | none | Self-test only: an issues event payload in fleet's checkout, read in place of the real event; implies `dry-run` |
| `fleet-ref` | the workflow's own commit | The fleet ref to fetch the tool from (fleet's self-test only) |

Outputs: `decision` (`run` or `skip`), `model`, and `pull-request`, the draft's link.

Locally, with `gh` signed in and an event payload saved to a file: `python3 -E -s -m fleet_tools.cli agent-task plan --event event.json --repo owner/app --run-id 1 --dry-run` prints the decision, the model, the prompt and the issue file.

## Testing it

`tests/test_agent_task.py` drives `fleet agent-task` against the fake `gh` in `tests/fakes/security/` and real git repositories in a temporary directory. `plan`: the owner's label on an open issue runs, removes the label (`agent%3Astart`) and comments the run's link, model and branch; another user's label, another label, a closed issue, another action, a pull request and an issue closed or unlabelled since the event do nothing; a label already gone when it is removed starts nothing; a failed comment fails the run before the decision is written; a dry run reads and writes nothing; the Model section in each form above, the first name winning, HTML comments and later sections choosing nothing, and the default when there is none; the issue file defused and cut, and the prompt holding none of the issue's text. `publish`: the agent's commits pushed to its branch of a bare origin from a shallow checkout and a draft opened that references the issue; a change to `.github/workflows/` (any case, or renamed away) or `.agent-task/`, commits that don't descend from the base, and no commit at all push nothing; an existing pull request for the branch opens no second; a dry run pushes nothing. The workflow's shape is held too: each job's permissions, the secrets only in the agent job's check and the action's step, the pin, the deny rules and the permission mode, the concurrency group, no credentials kept by any checkout, no expression in a script, and the documented caller's permissions and secrets.

The self-test calls the workflow on five fixture events, in dry run: the owner's label on an open mined task (Opus), another user's label, another label, a closed issue, and the owner's issue whose bold Model section says Haiku under a template comment naming Opus and Sonnet; `agent-task-verdicts` checks each decision and model. The agent and the push to GitHub are not exercised there: the self-test holds no secret, and fleet doesn't open pull requests on itself.
