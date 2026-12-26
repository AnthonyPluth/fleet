# fleet

Shared agent build safeguards for Darkroom, Waypoint and Runway.

Waypoint and Runway each carry their own copy of the same automation: the independent agent review, the merge gate, the security scans, the fleet checks, the session-start hook and the shared parts of `AGENTS.md`. fleet holds one copy of it. The apps use it by pinned reference only: they call fleet's reusable workflows pinned by commit SHA with a `# vX.Y.Z` comment, and run its tools at the same tag.

## The pieces

- `fleet_tools/`: the `fleet` command. Standard library only (Python 3.11 or newer), so a runner's or a cloud container's system `python3` runs it without Poetry (`fleet screenshot-diff` alone needs Pillow, the optional extra `fleet[images]`). A consumer configures it in a `[tool.fleet]` table in its own `pyproject.toml`.
- `.github/workflows/`: fleet's own CI (`ci.yml`, "fleet CI"; `release-check.yml`, "Release check"; `release.yml`, "Release", which releases every merge to `main`), the self-test of the reusable workflows (`self-test.yml`, "Self-test"; `self-test-ios.yml`, "Self-test iOS", for the one that needs a Mac), and the reusable workflows the apps call.
- `.github/agent-review/`, `.github/scripts/`, `.github/actions/`: the review prompts, the scripts and the setup steps the reusable workflows run.
- `.claude-plugin/`, `plugins/fleet/`: the Claude Code plugin (skills, the reviewer and dev agents, the session-start hook), vendored into each app by `fleet sync` with `shim/fleet` as the app's `tools/fleet` ([adopting](docs/adopting.md#claude-code-plugin)).
- `agents-md/sections/`: the `AGENTS.md` and `CLAUDE.md` blocks the apps share.
- `templates/github/`: the pull request and issue templates the apps share, vendored into each app's `.github/` by `fleet sync` ([adopting](docs/adopting.md#claude-code-plugin)).
- `docs/`: [adopting fleet](docs/adopting.md), [where the apps differed](docs/drift.md), [the design for unified pipelines](docs/unified-pipelines.md), [the agent review](docs/agent-review.md), [review mining](docs/review-mining.md), [agent tasks](docs/agent-task.md), [loop stats](docs/loop-stats.md), [where skills live](docs/skills.md), the owner's [deep-scan runbook](docs/deep-scan.md) and [releasing](docs/release.md).

Most of these arrive in later issues; this repository starts with the scaffold.

## The fleet-ref convention

A called workflow learns its own commit from `job.workflow_sha`: the commit of the reusable workflow's own file, which is the commit the caller pins. `github.workflow_ref` and `github.workflow_sha` describe the caller. Every reusable workflow (`on: workflow_call`) has an optional `fleet-ref` input. A workflow that runs fleet's own files checks out `AnthonyPluth/fleet` at `inputs.fleet-ref || job.workflow_sha` into `.fleet/` (sparse, `persist-credentials: false`). The checkout comes after the caller's own checkout (which would delete `.fleet/`) and before the first step that uses a fleet file, and after a `Check fleet's commit` step that fails rather than let an empty value check out fleet's default branch. That checkout is where the workflow's scripts, prompts and tools come from; a workflow that runs none has no such step. No workflow carries a `FLEET_REF` any more: every merge to `main` is a release ([releasing](docs/release.md)), and nothing in fleet's tree names fleet's version. `fleet self-check` holds all of this. It fails when a workflow sets or reads `FLEET_REF`, checks out `AnthonyPluth/fleet` at any other ref or without the guard step, and when `self-test.yml` or `self-test-ios.yml` calls a reusable workflow without `fleet-ref: ${{ github.sha }}` (all but `checks-own-commit`, which runs the default).

## Working on fleet

```sh
make setup   # Poetry's environment, the pinned actionlint and the locked Claude Code
make check   # what "fleet CI" runs: ruff, mypy, the tests, fleet self-check, actionlint, zizmor and claude plugin validate
```

Read [AGENTS.md](AGENTS.md) first: it says which part of `make check` to run before a push. Adopting fleet in an app: [docs/adopting.md](docs/adopting.md).

## License

AGPL-3.0, see [LICENSE](LICENSE). Two skills are adapted from MIT-licensed ones and keep that notice in a `LICENSE` of their own (`plugins/fleet/skills/agent-instructions/`, `plugins/fleet/skills/ios-appstore-preflight/`).
