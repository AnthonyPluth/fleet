# Adopting fleet

How an app calls fleet's reusable workflows, configures `[tool.fleet]` in its `pyproject.toml` and syncs fleet's content. The steps below take an app from nothing to every piece; the sections after them hold each piece's caller and inputs.

The snippets name the release as `vX.Y.Z`: every merge to fleet's `main` is a release ([release.md](release.md)), so nothing in fleet names a version, and `fleet self-check` fails on a snippet that names any but that placeholder. Take the newest release from [fleet's releases](https://github.com/AnthonyPluth/fleet/releases). `<commit>` is the full SHA its tag points at (`git ls-remote https://github.com/AnthonyPluth/fleet vX.Y.Z`); Dependabot moves both from then on. What a version number promises is in [release.md](release.md#what-a-version-number-promises).

## Adopting, step by step

1. **Pick a release** and pin every fleet workflow at its commit, with the tag in the comment (`uses: AnthonyPluth/fleet/.github/workflows/<name>.yml@<commit>   # vX.Y.Z`). All the pins move together: `sync.yml` fails when they disagree.
2. **Write the callers** you want, one file each in `.github/workflows/`, from the sections below: [Security scans](#security-scans), [Deep-scan reminder](#deep-scan-reminder), [Agent review](#agent-review), [Review mining](#review-mining) and [its tasks caller](#ticked-rows-become-agent-tasks), [Agent tasks](#agent-tasks), [Merge gate](#merge-gate) and [its threads caller](#open-review-threads), [Checks](#checks), [Content sync](#content-sync-two-pins-two-bots), [Verify](#verify-control-smoke-verify-flows), [Docs](#docs), [Screenshot diff](#screenshot-diff), [Cancel runs on close](#cancel-runs-on-close), [App checks](#app-checks), [Docker image](#docker-image) and [Tidy releases](#tidy-releases). A caller passes each secret by name (`secrets: inherit` would hand over every secret the repository has) and grants exactly the permissions its section lists.
3. **Set `[tool.fleet]`** in `pyproject.toml` ([`[tool.fleet]`](#toolfleet)), key by key: a check runs only where its key is set. Add `[tool.fleet.verification]` (with `guides` once the app has [verification guides](#verification-guides)) when the pull requests carry a [verification record](#verification-records).
4. **Sync fleet's content** once by hand, from fleet at the pins' commit: `fleet sync` writes the `AGENTS.md` and `CLAUDE.md` blocks, the vendored `.claude/` files, the shim `tools/fleet`, the pull request and issue templates in `.github/` (replacing the app's own) and `.fleet/version` (the release on line 1, and on line 2 the commit the pins name, which `tools/fleet` runs fleet at, so a moved tag can't change what runs). Put the empty markers in `AGENTS.md` first ([AGENTS.md and CLAUDE.md blocks](#agentsmd-and-claudemd-blocks)); from then on `sync.yml` opens the sync pull requests.

   ```sh
   uvx --from "git+https://github.com/AnthonyPluth/fleet@<commit>" fleet sync --to vX.Y.Z
   tools/fleet drift
   git add .fleet/version tools/fleet AGENTS.md CLAUDE.md .claude/ .github/pull_request_template.md .github/ISSUE_TEMPLATE/
   ```

5. **Point `.claude/settings.json`** at the vendored hook and declare fleet's marketplace at the same tag ([Claude Code plugin](#claude-code-plugin)), and add `.claude/hooks/fleet.conf`. Add `.github/agent-review/context.md` (and `invariants.md` with `second-review-paths`) for the reviews.
6. **Create the labels** the workflows use: `safety-critical` and `security` (they make a pull request risky for the second review; `security` also marks the "Deep security scan due" issue), `manual` (the "Deep security scan due" issue), `review-mining` (the "Repeated review findings" issue) and, with the agent task caller, `agent:start` (its start label). An issue opened with a label that doesn't exist fails.
7. **Add the secrets and variables**: `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` (the reviews and the agent task, as repository secrets or in an environment only the default branch can use: [The review secrets in an environment](#the-review-secrets-in-an-environment)), the variable `FLEET_BOT_APP_ID` and the secret `FLEET_BOT_PRIVATE_KEY` (the content sync's App), the secret `CODEX_TRIGGER_TOKEN` where the merge gate has `require-codex-review: true` (a person's token, so the content's pull request gets its Codex review: [Content sync](#content-sync-two-pins-two-bots)), and optionally the variables `RUNS_ON`, `AGENT_REVIEW_BUDGET_USD` and `AGENT_REVIEW_MAX_TURNS`.
8. **Protect `main` with a ruleset** (Settings, Rules, Rulesets, a branch ruleset targeting the default branch): require a pull request before merging, block force pushes and deletions, and require one status check, **Merge gate**, and nothing else. The gate already waits for every workflow, check run and status the pull request started, and for the required ones; requiring them again in the ruleset would keep a pull request whose path filters skip a workflow from ever merging. Don't allow bypass for bots: Dependabot's merges go through the gate.
9. **Let Dependabot bump the pins**, in one group so every fleet workflow moves at once, a few days after a release:

   ```yaml
   - package-ecosystem: github-actions
     directory: /
     schedule: { interval: daily }
     cooldown: { default-days: 3 }
     groups:
       fleet:
         patterns: ["AnthonyPluth/fleet", "AnthonyPluth/fleet/*"]
   ```

   Dependabot takes one entry per ecosystem and directory: an app that already has a `github-actions` entry for `/` adds the `fleet` group to it, first in its `groups` (a dependency joins the first group whose patterns match), makes that entry daily with a 3-day cooldown for every action, fleet's pins included, and lists both fleet names in the group's `patterns` (Dependabot may name a reusable workflow by its repository alone, which `AnthonyPluth/fleet/*` doesn't match). The cooldown counts from the release date, so a daily entry opens the bump on its first run once the release is 3 days old: a Tuesday release is bumped on the Friday. A weekly Monday entry waits for the first Monday after that, up to about 10 days. The cooldown stays for fleet too because the bump pull request's CI runs the new fleet code as soon as it opens, and it leaves a few days to catch a bad release. By default the merge gate passes a fleet bump but leaves it for the owner to merge, and merging it by hand starts `sync.yml`, which opens the content's pull request. With `automerge-fleet-bumps: true` ([Merge gate](#merge-gate)) the gate merges it once it passes, like any other Dependabot pull request (the tests and the security scans still run on it); that merge, made with the workflow's token, starts no `push` workflow, so also list the content sync's caller in `after-merge-workflows` (`docker.yml security.yml fleet-sync.yml`), or the content's pull request waits for the sync's weekly run. Step 8 doesn't ask for a Code Owner review; a ruleset that adds one (optional, with a `CODEOWNERS` entry covering `.github/`) keeps every action bump, fleet's included, waiting for that review whatever the gate's inputs, since the gate's merge is refused until it is given.

## Security scans

`.github/workflows/security.yml` (`workflow_call`) runs Semgrep (the registry packs `p/python`, `p/security-audit`, `p/owasp-top-ten` and `p/javascript`, plus every rules file in the app's `.semgrep/`, after `python3 .semgrep/check_examples.py pipx run semgrep==<pinned>` when that file exists), `npm audit` in each web directory, Trivy over the files (always) and over the image, zizmor over the workflows, and OpenSSF Scorecard on pushes and scheduled runs. A pull request, and a push to `main`, runs only the scans its change can affect (`.github/scripts/security-changes.sh`); a scheduled or manual run scans everything; a change under `.github/` runs everything. The scripts come from fleet at the pinned ref.

The caller keeps the triggers and the concurrency group. It grants the permissions the called jobs ask for, `security-events: write` included even with `sarif-upload: false` (a called job can't ask for more than its caller has).

```yaml
name: Security scans

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
  schedule:
    - cron: "17 5 * * 1"
  workflow_dispatch:

permissions: {}

concurrency:
  group: security-${{ github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  scans:
    permissions:
      contents: read
      pull-requests: read      # the pull request's changed files
      security-events: write   # the SARIF uploads
      actions: read            # Scorecard
      id-token: write          # Scorecard publishes its results
    uses: AnthonyPluth/fleet/.github/workflows/security.yml@<commit>   # vX.Y.Z
    with:
      code-paths: ^(waypoint|frontend/src|\.semgrep)/
      semgrep-paths: waypoint run.py frontend/src
      web-dirs: frontend
      image-paths: ^(Dockerfile|\.dockerignore|pyproject\.toml|poetry\.lock)$
      runs-on: ${{ vars.RUNS_ON != '' && github.actor != 'dependabot[bot]' && (!github.event.pull_request || github.event.pull_request.head.repo.full_name == github.repository && github.event.pull_request.user.login != 'dependabot[bot]') && vars.RUNS_ON || '"ubuntu-latest"' }}
```

A private repository on a personal account has no code scanning: pass `sarif-upload: false` (Semgrep, Trivy and zizmor then fail their job on findings, which the merge gate sees) and `scorecard: false`, and don't require CodeQL in its merge gate.

With `sarif-upload: true` (the default) Semgrep and Trivy pass their jobs with findings, which reach the merge gate only through code scanning's check runs (such as "Code scanning results / Semgrep OSS"). Those are weaker than a failing job: they fail only at the repository's code scanning failure threshold (GitHub's default: security alerts High or higher, other alerts Error), only for alerts the pull request introduces, and nothing requires them, since a check run is neither a workflow nor a status in `required-workflows`; the gate counts them when they are there. To upload and keep the gate as strict as without SARIF, pass `fail-on-findings: true`: after its upload, the Semgrep job fails on any finding in its SARIF (less those suppressed in source with `nosemgrep`), as `--error` does, and each Trivy job on a CRITICAL or HIGH one (SARIF level `error`; Trivy's SARIF carries every severity), as `exit-code: 1` does. The job's log lists the findings, and the Security tab still gets them. zizmor and `npm audit` fail their job on findings in either mode.

| Input | Default | What |
| --- | --- | --- |
| `code-paths` | required | Regex of the paths whose change runs Semgrep |
| `semgrep-paths` | `.` | What Semgrep scans, space-separated |
| `semgrep-examples` | run `.semgrep/check_examples.py` when present | The command that checks the app's own rules against their examples |
| `web-dirs` | none | Directories with a `package-lock.json` to `npm audit`, one per line; a change to their `package.json` or `package-lock.json` runs it |
| `image-paths` | none | Regex of the paths whose change rebuilds and scans the image (none: no image scan) |
| `dockerfile` | `Dockerfile` | The image's Dockerfile |
| `trivy-image-ignore-file` | none | The caller's Trivy YAML ignore file (`.trivyignore.yaml`) listing the findings the owner accepted for the image scan, read from the default branch ([Accepted image findings](#accepted-image-findings)); none accepts nothing (the scans never read the checkout's own `.trivyignore`: [Trivy's settings files in the checkout](#trivys-settings-files-in-the-checkout)) |
| `zizmor-paths` | `.` | What zizmor audits (space-separated paths); the whole tree by default |
| `sarif-upload` | `true` | Upload findings to the Security tab; `false` fails the job on findings instead |
| `fail-on-findings` | `false` | With `sarif-upload`, also fail the Semgrep and Trivy jobs after the upload when they found findings (Semgrep any, Trivy CRITICAL or HIGH); `false` leaves them to code scanning's check runs. No effect with `sarif-upload: false` |
| `scorecard` | `true` | Run OpenSSF Scorecard (public repositories only) |
| `runs-on` | `"ubuntu-latest"` | The runner for every job but Scorecard's, as JSON |
| `fleet-ref` | the workflow's own commit | The fleet ref to fetch scripts from (fleet's self-test only) |

### Accepted image findings

The image scan reports every CRITICAL or HIGH vulnerability that has a fix (`ignore-unfixed: true`). When one can't be fixed yet and doesn't apply (a binary the image ships embeds a vulnerable module whose affected package isn't linked in, and upstream has no fixed release), the owner can accept it for a limited time: pass `trivy-image-ignore-file: .trivyignore.yaml` and list the finding in that file, in [Trivy's YAML format](https://trivy.dev/latest/docs/configuration/filtering/#trivyignoreyaml):

```yaml
vulnerabilities:
  - id: CVE-2026-0001
    paths:
      - usr/local/bin/example
    statement: "The affected package isn't linked into this binary, and upstream has no fixed release yet (#123)."
    expired_at: 2027-01-31
```

Every entry needs all four:

- `id`: the finding's id as Trivy reports it.
- `paths`: the exact targets it is accepted for, as Trivy's report names them (`usr/local/bin/example`, no leading slash), one per line. No wildcards: the same CVE anywhere else in the image is still reported. `purls` may narrow an entry further and can't replace `paths`; each is `pkg:<type>/<name>` with an optional namespace and `@<version>` (`pkg:golang/golang.org/x/net`), without qualifiers, a subpath or percent-encoding, since Trivy refuses the whole list over one purl it can't parse. Five types carry rules of their own in Trivy's purl parser, and the check holds a purl to them, naming the rule it broke: `cpan`, `swift` and `vscode-extension` need a namespace (`cpan`'s in capitals), `otp` takes none, and `julia` needs a `uuid` qualifier, so no `julia` purl is accepted.
- `statement`: why it is accepted, on one line.
- `expired_at`: `YYYY-MM-DD`, at most 180 days away. From that day (UTC) the entry stops counting and the finding is reported again, with a warning naming the entry; renewing it is a new decision and a new pull request.

Only `vulnerabilities:` is accepted (no `misconfigurations:`, `secrets:` or `licenses:`), and the file is plain block YAML as above: one `key: value` per line, comments allowed, no anchors, flow lists or multi-line strings. A file that breaks any of this fails the image scan with the line and the reason, rather than scanning with a list nobody checked.

**Where the list is read from, and who approves an entry.** The image job never reads the file from its checkout. On a pull request the checkout is the pull request's own merge commit, which its author controls, from a fork or not, so a list read from there would let a change accept its own findings. The job asks GitHub's API for the file at the tip of the repository's default branch instead, on every event, checks it (`.github/scripts/trivy_ignore.py`), and hands Trivy a copy written from what the check understood, kept outside the workspace. So an entry counts only once it is on the default branch: the owner approves it by merging the pull request that adds it, and that pull request's own scan doesn't use it. To accept a finding a change introduces, merge the entry first (it matches nothing until the change lands), then re-run the change's scan. Adding `.trivyignore.yaml` to the caller's `second-review-paths` gives every change to the list the second review, and a `CODEOWNERS` entry with a ruleset that requires Code Owner review keeps anyone else's merge from adding one. A file that isn't on the default branch accepts nothing. The file scan's job, which runs on every pull request, checks the checkout's own copy by the same rules without using it, so an entry the image job would refuse fails the pull request that adds it, not every later one that rebuilds the image. The list is a regular file of at most 64 KiB: a symbolic link fails that check.

The list is the only thing that accepts an image finding, with the input set or not: neither Trivy job reads Trivy's own settings files from the checkout ([Trivy's settings files in the checkout](#trivys-settings-files-in-the-checkout)). The file scan (`Trivy (files)`) never uses the list to accept anything.

### Trivy's settings files in the checkout

Neither Trivy job (`Trivy (files)`, `Trivy (image)`) reads Trivy's settings from the caller's checkout, on every event and whatever the inputs. Trivy by itself reads three files from its working directory when they exist, which in both jobs is the checkout, and on a pull request that is the pull request's own merge commit, so a pull request that added one could drop its own findings:

| File | What Trivy would take from it |
| --- | --- |
| `.trivyignore` | Ids of findings to drop, for every scanner (`--ignorefile`) |
| `trivy.yaml` | Any option (`--config`): files and directories to skip, another ignore file, severities, scanners |
| `trivy-secret.yaml` | Secret rules to disable and paths to allow (`--secret-config`) |

Before each scan, the job points Trivy at empty ones it wrote outside the workspace (`TRIVY_CONFIG`, `TRIVY_IGNOREFILE` and `TRIVY_SECRET_CONFIG` on the scan step; `.github/scripts/security-trivy-settings.sh`), so Trivy doesn't look for them in the checkout at all. A checkout that has one gets a warning on the run naming it: delete the file. Only those three names at the repository's root count: Trivy reads nothing of the kind from a subdirectory, nor a `.trivyignore.yaml` unless it is named, which the scans do only for the image's list.

The file scan leaves the checkout's three where they are and scans them like any other file, so a secret committed in one is reported (a registry password in `trivy.yaml`, say): they are not settings to it, only files. (The empty secret settings are a file named `.git` for that: Trivy's secret scan skips the one file at the repository's root that has its secret settings' name, and no file a repository tracks can be named `.git`.) The image job, whose scan reads the built image and nothing in the checkout, also removes them once the image is built.

Trivy's vulnerability database is not taken from the checkout either: both scans pass `cache-dir` under the runner's temporary directory, where `trivy-action` otherwise keeps it in the workspace (`.cache/trivy`), which a pull request could fill with a database of its own. The first run after this change downloads the database again, since the cache is saved for the new path.

What this means for a repository that had one:

- **`.trivyignore`**: its findings are reported again. One in the image goes in the list `trivy-image-ignore-file` names, with a statement and an expiry ([Accepted image findings](#accepted-image-findings)). The file scan has no such list: fix the finding, or, with `sarif-upload: true` and without `fail-on-findings`, dismiss its alert in the Security tab.
- **`trivy.yaml`**: the scans' options are the ones `security.yml` sets (`scanners`, `severity`, `ignore-unfixed`), which the workflow's inputs already overrode. What it could add and the scans now lack is a skip list (`skip-files`, `skip-dirs`), a timeout or a database mirror. There is no input for those: one read from the checkout would be the pull request's, and a skip list hides whatever is under it. A repository that needs one asks for an input in fleet.
- **`trivy-secret.yaml`**: no built-in secret rule is disabled and no path or pattern of the repository's is allowed. Trivy's own built-in rules and exclusions apply, the same to every file the scan reads, these three among them; a made-up secret in a test fixture that Trivy reports is changed so no rule matches it (put together at run time, say).

It is the same on a push to `main` and on the weekly run, where the checkout is the default branch's: a scan of `main` reads what a pull request's scan reads, so nothing works on `main` that a pull request can't check for itself. Comments in the scanned files that Trivy honours for a misconfiguration (`#trivy:ignore:<id>` beside the line, in the formats Trivy supports them in) still work: they sit beside what they silence, in the diff the review reads.

### Trivy's version

On Linux X64 and ARM64 runners, both Trivy jobs install Trivy themselves (`.github/scripts/security-trivy-install.sh`) and pass `skip-setup-trivy: true` to `aquasecurity/trivy-action`, whose own install (`aquasecurity/setup-trivy`) downloads from `get.trivy.dev`, which stopped resolving. The script downloads the Linux release tarball for the runner from `https://github.com/aquasecurity/trivy/releases/download/`, checks it against the SHA-256 that `security.yml` pins, and puts `trivy` on the `PATH`; the tarball is cached outside the workspace (`actions/cache`, keyed on the version, the platform and the checksum) and checked again on every run, cached or not, so a cache that doesn't match is downloaded again. The file scan saves the cache; the image job only restores it. On a pinned platform, a failed download or a checksum that doesn't match fails the job; it never falls back. A runner with no pinned checksum (macOS, Windows, 32-bit Linux) gets a warning and keeps trivy-action's own install, at the same `TRIVY_VERSION`, as before, so it still depends on `get.trivy.dev`.

Dependabot bumps `trivy-action`'s pin but can't bump Trivy itself, whose version and checksums are three values at the top of `security.yml`: `TRIVY_VERSION`, `TRIVY_SHA256_X64` and `TRIVY_SHA256_ARM64`. To move to a new Trivy, a fleet pull request changes all three together, taking the checksums of `trivy_<version>_Linux-64bit.tar.gz` and `trivy_<version>_Linux-ARM64.tar.gz` from the release's `trivy_<version>_checksums.txt`, and confirms them independently: `sha256sum` over the downloaded tarballs, and their Sigstore bundles (`<tarball>.sigstore.json` on the release) with `sigstore verify github --bundle <tarball>.sigstore.json --repository aquasecurity/trivy --ref refs/tags/<version> <tarball>`. A `trivy-action` bump whose default `version` moves is the reminder to do it. The same pull request proves the accepted findings' purl rules again: `trivy_ignore.py` names the Trivy and the `packageurl-go` its rules were read from (`PURL_RULES_FROM`), and a test fails while that Trivy isn't `TRIVY_VERSION`. Find `packageurl-go`'s version in the new Trivy's `go.mod`, read `validCustomRules` in its `packageurl.go`, bring `PURL_TYPE_RULES` and `tests/fixtures/security/purls.txt` in line, then set `PURL_RULES_FROM`; the Self-test's `accepted-finding` job hands the new Trivy every purl of that fixture (every form the check accepts of each type, which a test holds it to) and fails if it refuses one, or if it scans with the control list, whose one purl the parser must refuse. The apps change nothing but the pin.

## Deep-scan reminder

`.github/workflows/deep-scan-due.yml` (`workflow_call`) opens one issue, "Deep security scan due" (labels `manual`, `security`), unless one is open, with the link to fleet's [deep-scan runbook](deep-scan.md) at the pinned ref, the revision of the last scan (read from the last closed issue with that title) and the number of commits on the default branch since. The caller schedules it and grants `issues: write` (the issues it reads and the one it opens) and `contents: read` (the comparison of the last scan's revision with the default branch, which counts the commits); no secrets. A called job can't ask for more than its caller grants, so a caller with `issues: write` alone fails to start. Both labels must exist in the repository.

```yaml
name: Deep scan due

on:
  schedule:
    - cron: "23 6 1 1,4,7,10 *"   # quarterly
  workflow_dispatch:

permissions: {}

jobs:
  remind:
    permissions:
      contents: read   # count the commits since the last scan
      issues: write    # read the earlier issues and open the reminder
    uses: AnthonyPluth/fleet/.github/workflows/deep-scan-due.yml@<commit>   # vX.Y.Z
```

Inputs: `dry-run` (default `false`; print the issue instead of opening it) and `fleet-ref`.

The app's own deep-scan settings live in its repository, not in an open issue: add a `## Deep security scans` section to `AGENTS.md`, outside the `fleet:begin`/`fleet:end` blocks, with the four things the runbook's [Per-app settings](deep-scan.md#per-app-settings) lists (when it scans, where findings go, the model and effort where they differ, where the first scan is tracked). The vendored `fleet-deep-scan` skill reads that section and carries the rules that are the same in every app. The section of a public repository still says in one line that a confirmed finding goes into a draft security advisory and never into a public issue or pull request text that describes the exploit, because Codex and fleet's own reviews read `AGENTS.md` and load no skill. Then open one first-run issue for the first scan, which closes once the scan record is written in it. Retitle it to exactly "Deep security scan due" before closing it (or open and close one with that title carrying the record): the reminder reads the last scan's revision only from a closed issue with that title. The reminder issues take over from there.


## Agent review

`.github/workflows/agent-review.yml` (`workflow_call`) runs fleet's Claude reviews. By default (the owner's policy: Codex reviews every pull request, the Claude review only security-sensitive ones) it runs only the second review; with `first-review: true` it also runs the independent first review of every agent's pull request: a fresh Claude Code session on Sonnet reads the change against main's `AGENTS.md` and the app's `.github/agent-review/context.md`, posts one comment and sets the "Agent review" status, which the merge gate then requires when the app lists it in `required-statuses`. The second review runs on `claude-opus-5-5` at `xhigh` effort, on risky pull requests (labelled `safety-critical` or `security`, or changing anything under `.github/` or `.claude/` but a skill's reference documents, the root `.mcp.json`, or the paths in `second-review-paths`), as its own comment and "Second review" status; a pull request that isn't risky gets a passing "Second review" saying so, so the gate can require it on every pull request. When a push and a trigger label both start a second review of the same head, the run that started last decides its "Second review" and its comment, whichever finishes first, and a complete review's blocking verdict stands over a later pass; this lives in the reusable workflow (which needs the caller's `actions: write`, already granted, to look the runs up), so the caller keeps its concurrency groups and only moves its pin. The design, the re-review, the carried-forward verdict, the second review and the reviewer's isolation are in [agent-review.md](agent-review.md).

The caller keeps the triggers and passes the secrets by name (`secrets: inherit` would hand over every secret). It runs from main's copy (`pull_request_target`), so a pull request can't change how it is reviewed, and grants the permissions the called jobs ask for.

```yaml
name: Agent review

on:  # zizmor: ignore[dangerous-triggers] -- runs main's workflow; the pull request's code is only read, never run
  pull_request_target:
    branches: [main]
    types: [opened, synchronize, reopened, ready_for_review, labeled, unlabeled]

permissions: {}

jobs:
  review:
    if: >-
      !contains(fromJSON('["labeled", "unlabeled"]'), github.event.action) ||
      (github.event.action == 'unlabeled' && github.event.label.name == 'keep-draft') ||
      (contains(fromJSON('["security", "safety-critical"]'), github.event.label.name) &&
       (github.event.action == 'labeled' || github.event.sender.login == github.repository_owner))
    concurrency:
      group: agent-review-pr-${{ github.event.pull_request.number }}-${{ github.event.action == 'unlabeled' && github.event.label.name == 'keep-draft' && 'keep-draft' || contains(fromJSON('["labeled", "unlabeled"]'), github.event.action) && 'label' || 'push' }}
      cancel-in-progress: ${{ !contains(fromJSON('["labeled", "unlabeled"]'), github.event.action) }}
    permissions:
      contents: read           # main's instructions and the pull request's code
      pull-requests: write     # the comment
      statuses: write          # the "Second review" status ("Agent review" too, with first-review: true)
      actions: write           # start the merge gate, and look up the runs that set "Second review"
    uses: AnthonyPluth/fleet/.github/workflows/agent-review.yml@<commit>   # vX.Y.Z
    with:
      generated: |
        docs/openapi.json
        frontend/src/lib/api-types.ts
        docs/feature-map.json
        docs/src/content/docs/contributing/feature-map.md
      budget-usd: ${{ vars.AGENT_REVIEW_BUDGET_USD || '3' }}
      max-turns: ${{ vars.AGENT_REVIEW_MAX_TURNS || '60' }}
      second-review-paths: |
        app/photos/**
        app/library/**
    secrets:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
```

The job's `if:` lets a label event through only for a trigger label (`security` or `safety-critical`; removing one, only when the repository owner does it) or for removing `keep-draft`, which starts the merge gate again: any other label starts nothing, so an app that sets `second-review-labels` names the same labels here. The `concurrency:` group is per pull request and per kind of event: a push cancels the review of the push before it, while a label run is never cancelled once it is running (a newer label event waits for it), so the review a label asked for always finishes.

An app that sets `second-review-paths` also adds `.github/agent-review/invariants.md`: a numbered list of the app's invariants, each with the test or rule that holds it (fleet's own is the example). Without it, a risky pull request's second review is an `error` status naming the file. The labels `safety-critical` and `security` must exist in the repository.

Every finding carries an id (`` `f:1a2b3c4d` `` after its title), and the comment records what became of each: fixed by a later push, or dismissed by the repository owner with a conversation comment `/fleet dismiss f:<id> <reason>` (ten characters of reason at least; anyone else's is ignored). A dismissal is a record for improving the reviewer, not an override: it doesn't pass the review or change the merge gate ([agent-review.md](agent-review.md)).

The app adds `.github/agent-review/context.md` (what the app is, what private data looks like in its repository and where it would land, which files are generated and what checks cover them, which `AGENTS.md` sections matter most; without it every review is an `error` status naming the file) and drops its own `agent-review.yml` body, `.github/agent-review/`, `.github/scripts/agent-review-run.sh`, `.github/scripts/agent_review.py`, `tests/test_agent_review.py` and the Dependabot entry for `/.github/agent-review`: fleet locks the Claude Code version for everyone. Its `AGENTS.md` "Mistakes that keep coming back" items keep bold titles, which findings cite as their `kind`.

| Input | Default | What |
| --- | --- | --- |
| `generated` | none | Paths left out of `diff.patch` (still listed for the reviewer), one per line. An entry wins over the rule that fixtures, demo and sample data are always read (Runway lists `tests/fixtures/forecast_golden.json`) |
| `first-review` | `false` | `true` turns the independent first review back on: the "Agent review" status and comment on every agent's pull request (list `Agent review` in the merge gate's `required-statuses` too). `false`, the default, runs no first review and posts no status or comment for it; the second review runs either way |
| `verification` | `false` | `true` gives the reviews the description's [verification record](#verification-records) as `verification.md`, to judge against the change: every changed behaviour a dimension, every `verified` row's evidence real, every gap explained ([agent-review.md](agent-review.md#the-verification-record)). An app that sets `[tool.fleet.verification]` passes it |
| `budget-usd` | `3` | The most a review may spend, in US dollars as Claude Code estimates it |
| `max-turns` | `60` | The most round trips to the model a review may take |
| `second-review-labels` | `safety-critical,security` | Labels that make a pull request risky, comma-separated |
| `second-review-paths` | none | Changed paths that make a pull request risky, one glob per line (`**` spans directories; `!` starts an exception within this list), on top of `second-review-always`'s. Setting it requires `.github/agent-review/invariants.md` |
| `second-review-always` | `.github/**`, `.claude/**`, `.mcp.json` and `!.claude/skills/*/references/**/*.md` | Changed paths that always make a pull request risky, one glob per line, matched whatever their case; a line starting with `!` is an exception, matched exactly ([Which paths are always risky](#which-paths-are-always-risky)). The default is everything under `.github/` and `.claude/` but a skill's reference documents, and the root `.mcp.json`. A caller that wants the second review on fewer paths lists them; fleet's own caller lists every reusable workflow, its own callers of the review and the merge gate, `release.yml` and `release-check.yml`, everything under `fleet_tools/` (`release.yml` runs `fleet_tools/cli.py`, which imports every module), the scripts and agent-review files, CODEOWNERS, `.claude/**` (with no exception), `plugins/**` and `shim/**` (tests keep new reusable workflows and the release's files in the list) |
| `second-review-budget-usd` | `10` | The most the second review may spend, in US dollars |
| `second-review-max-turns` | `120` | The most round trips to the model the second review may take |
| `environment` | none | The GitHub environment that holds the secrets: the `review` and `second-review` jobs run in it, for a pull request from the repository's own branches only ([below](#the-review-secrets-in-an-environment)). Empty runs them in none, as before |
| `merge-gate-workflow` | `merge-gate.yml` | The caller's merge gate workflow file to start once the status is set; empty starts none |
| `dry-run` | `false` | Self-test only: the reviews never carry a verdict forward, and the report jobs print the comment and the status instead of posting them |
| `fake-review` | none | Self-test only: the answer fleet's stub reviewer gives in place of Claude Code (`pass`, `advisory`, `blocking`, `verification`, `malformed`) |
| `fake-event` | none | Self-test only, with `fake-review`: the event the second review decides on (`action=… sender=… label=… labels=a,b files=x,y`) |
| `fleet-ref` | the workflow's own commit | The fleet ref to fetch the prompt, scripts and tools from (fleet's self-test only) |

Secrets, both optional and passed by name: `ANTHROPIC_API_KEY` (an API key, which wins when both are set) or `CLAUDE_CODE_OAUTH_TOKEN` (a Claude Pro or Max subscription's token from `claude setup-token`); both reviews use them, each in its own job, from the repository's secrets or, with `environment`, the environment's. Outputs: `verdict` (`pass`, `blocking`, `error`, `skip`) and `description` for the first review, `second-verdict` and `second-description` for the second. The models are `sonnet` (first) and `claude-opus-5-5` (second) and not inputs: changing either is a fleet pull request.

### Which paths are always risky

By default a pull request that changes the root `.mcp.json` (the project's MCP servers) or anything under `.github/` or `.claude/` gets the second review, except one whose `.claude/` changes are all a skill's reference documents: `.md` files under `.claude/skills/<name>/references/`, such as a verify skill's regenerated `references/feature-map.md`. Everything else under `.claude/` stays risky: the settings, hooks, agents, commands, rules, `CLAUDE.md`, a skill's `SKILL.md` and its scripts, a file named `SKILL.md`, `CLAUDE.md`, `AGENTS.md` or `AGENTS.override.md` even inside `references/`, a nested `.claude/` (or any other part starting with `.`) inside it, and any spelling that isn't the plain lowercase one (`.claude/skills/x/References/a.md`, a `..` part, a quoted name). A rename counts its old path, so moving a script or a `SKILL.md` into `references/` is risky. [agent-review.md](agent-review.md#the-always-risky-paths) has the threat model: a reference is a document an agent reads while it uses the skill, and Claude Code loads, runs and grants nothing from it by itself.

An app that wants its references reviewed a second time anyway has two ways. The simpler, which restores the old behaviour exactly, is passing `second-review-always` as `.github/**`, `.claude/**` and `.mcp.json`, without the exception. The other is listing them in `second-review-paths` (`.claude/skills/**`, or one skill's `references/**`), but setting `second-review-paths` requires the app's `.github/agent-review/invariants.md`: without it, every risky pull request gets an `error` status. An app whose caller's comments say `.claude/**` always counts updates them.

### The review secrets in an environment

A repository secret can be read by any workflow on any branch a writer pushes, so an app can keep the review secrets in a GitHub environment that only the default branch can use instead, and pass its name as `environment`. The `review` and `second-review` jobs, the only ones that read the secrets, then run in it, for a pull request from the repository's own branches only (a fork's gets its verdict with no job in the environment); without the input they run in none, as before. The app's settings:

1. **An environment** (Settings, Environments, New environment), named as the `environment` input passes it, for example `agent-review`.
2. **No required reviewers and no wait timer**: either would hold every review (and the merge gate waiting on it) until someone acted.
3. **Deployment branches and tags: Selected branches and tags**, with one rule, the default branch (`main`). The caller runs on `pull_request_target`, whose ref is always the default branch, so its reviews pass the rule; a workflow pushed to another branch doesn't. Not "Protected branches only": in a repository with no branch protection rule, that lets every branch in.
4. **The secret added to the environment**: `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` (whichever the app uses), as an environment secret. Keep the repository secret for now.
5. **The caller** adds `environment: agent-review` under `with:` and keeps its `secrets:` block exactly as above: GitHub still needs each secret passed by name, and the job in the environment gets the environment's value. Merge it; its own review runs main's copy of the caller, which still reads the repository secret.
6. **The repository secret deleted, then checked**: delete the repository secret of that name (it would otherwise stay readable from every branch), then open or push to an agent's pull request from a branch of the repository that the second review reviews (label it `security` if it changes nothing risky). Its "Second review" must be a review, with its comment, and not the error "No CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY secret to review with". If it is that error, the environment's secret didn't reach the job: add the repository secret back (the reviews then work as before) and report it in fleet. The move is done once that review ran, since how the environment's secrets reach a called workflow comes from GitHub's documentation and fleet's own self-test can't hold a secret ([agent-review.md](agent-review.md#the-secrets-environment)).

Each review job then records a deployment of the default branch to that environment, as GitHub does for any job that names one. What was tested and what comes from GitHub's documentation is in [agent-review.md](agent-review.md#the-secrets-environment).

## Review mining

`.github/workflows/review-mining.yml` (`workflow_call`) keeps one issue per repository, "Repeated review findings" (label `review-mining`, which must exist), rewritten each run: the kinds of review finding that came back on two or more pull requests in the window, with the check each should become, read from the reviews' hidden findings records and `AGENTS.md`'s "Mistakes that keep coming back" states; the kinds mostly dismissed, the findings open at merge and, where `[tool.fleet.verification]` is set, the areas that keep going unverified; at its top, "Loop health", whether review, verification and the report are improving the harness, beside last run's numbers, also in the job summary and the `loop-stats.json` artifact ([loop-stats.md](loop-stats.md)); no model, no secrets. Each row ends with a checkbox, "becomes an Agent task", that keeps its tick across rewrites. The report and its rules are in [review-mining.md](review-mining.md). The caller schedules it monthly, or weekly (`"17 6 * * 1"`): the issue is rewritten either way.

Opt-in, an app that sets `[tool.fleet.verification]` can also have a verification gap that keeps coming back opened as an issue of its own, with no tick: the same `not verified` reason, or a folder no verification guide covers, on `pulls` (default 3) pull requests merged in the last `days` (default 60) opens one "Verification gap: <what>" issue (label `review-mining`, at most 3 a run, never a second for the same gap, open or closed), whose first lines are `Area:`, `Gap:`, `Evidence:` and `Would make it verifiable:`. The bot's issue isn't a task until the owner labels it. The caller changes nothing: the table on the default branch is the switch, and without it nothing changes ([review-mining.md](review-mining.md#recurring-verification-gaps-become-issues)).

```toml
[tool.fleet.verification.gap-issues]
pulls = 3   # default 3, from 2 to 100
days = 60   # default 60, at most review-mining.yml's `days`
```

```yaml
name: Review mining

on:
  schedule:
    - cron: "17 6 1 * *"   # monthly; weekly instead: "17 6 * * 1"
  workflow_dispatch:

permissions: {}

jobs:
  mine:
    permissions:
      contents: read           # AGENTS.md, and the default branch's commits for the loop stats
      issues: write            # the one issue
      pull-requests: read      # the pull requests in the window
    uses: AnthonyPluth/fleet/.github/workflows/review-mining.yml@<commit>   # vX.Y.Z
```

| Input | Default | What |
| --- | --- | --- |
| `days` | `90` | The window, in days before the run, a pull request must have been updated in |
| `loop-stats-days` | `30` | The loop stats' window, in days before the run |
| `dry-run` | `false` | Print the issue instead of opening or rewriting it, and any verification gap issues instead of opening them (the job summary and the loop-stats artifact are still produced) |
| `fleet-ref` | the workflow's own commit | The fleet ref to fetch the tool from (fleet's self-test only) |

### Ticked rows become Agent tasks

`.github/workflows/mining-tasks.yml` (`workflow_call`) opens one Agent task issue, once, per row of the report that is ticked and links no issue yet, on each edit of the report by the owner, and writes ` → #N` back on the row; nothing runs for anyone else's edit, or for any other issue. No secrets, `issues: write` only. The rules are in [review-mining.md](review-mining.md#ticked-rows-become-agent-tasks).

```yaml
name: Mining tasks

on:
  issues:
    types: [edited]

permissions: {}

jobs:
  tasks:
    permissions:
      issues: write            # open the task issues and link the report's rows
    uses: AnthonyPluth/fleet/.github/workflows/mining-tasks.yml@<commit>   # vX.Y.Z
```

| Input | Default | What |
| --- | --- | --- |
| `dry-run` | `false` | Print the issues and links instead of writing them |
| `fixture` | none | Self-test only: an issues event payload in fleet's checkout, read in place of the real event; implies `dry-run` |
| `fleet-ref` | the workflow's own commit | The fleet ref to fetch the tool from (fleet's self-test only) |

### Agent tasks

`.github/workflows/agent-task.yml` (`workflow_call`) has an agent start work on an Agent task issue, a ticked row's or one the owner wrote, when the repository owner adds the start label (`agent:start` by default) to it while it is open; anyone else's label, or any other label, does nothing. The run removes the label (adding it again is a deliberate restart), comments its link on the issue, runs one Claude Code session (`anthropics/claude-code-action`, on the model the issue's Model section names, else `default-model`) with the issue as data and a read-only token, and opens one draft pull request from the agent's commits that references the issue. The agent can't push, merge, approve, mark ready, edit workflows or set labels; one runs per issue at a time, for at most `timeout-minutes`, on the caller's key. Opt-in: the caller is the switch. The rules, the security model and its limits are in [agent-task.md](agent-task.md).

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
    secrets:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
```

| Input | Default | What |
| --- | --- | --- |
| `start-label` | `agent:start` | The label whose addition by the owner starts the agent |
| `default-model` | `opus` | The model when the issue's Model section names none: `haiku`, `sonnet`, `opus` or a model id |
| `timeout-minutes` | `60` | The most the agent job may run, in minutes |
| `allowed-tools` | `git status`, `git diff`, `git log`, `git show`, `git add` and `git commit`, `make check`, `make test` | The commands the agent may run, as Claude Code allow rules, comma-separated; every other command is denied |
| `setup` | none | A command run in the checkout before the agent starts, with no secret, such as `make setup` |
| `dry-run` | `false` | Print the decision, the model and the prompt, and run no agent |
| `fixture` | none | Self-test only: an issues event payload in fleet's checkout, read in place of the real event; implies `dry-run` |
| `fleet-ref` | the workflow's own commit | The fleet ref to fetch the tool from (fleet's self-test only) |

Secrets, both optional and passed by name: `ANTHROPIC_API_KEY` (wins when both are set) or `CLAUDE_CODE_OAUTH_TOKEN`; a run without either fails before the agent starts. Every run spends API usage on that key, or the subscription's usage limits.

## The `fleet` command

`fleet_tools` is standard library only (Python 3.11 or newer), so a runner's system `python3` runs it from a checkout of fleet with nothing installed:

```sh
python3 -E -s -m fleet_tools.cli checks --root /path/to/app --commits origin/main..HEAD
```

Each command finds the app's root as the nearest `pyproject.toml` up from the working directory, unless `--root` names it.

| Command | What it does | Exit codes |
| --- | --- | --- |
| `fleet checks [--commits BASE..HEAD] [--pr-event PATH] [--only CHECK]` | Every check the app's `[tool.fleet]` configures (with `--only`, repeatable, just the named ones: the merge gate runs `--only verification` before marking a draft ready). With `--commits` (a pull request's range; BASE is merged with HEAD to find where the branch left), also the commit trailers, removed or skipped tests and committed images. With `--pr-event` (a pull request event payload, `$GITHUB_EVENT_PATH` on Actions) and `[tool.fleet.verification]`, also the description's [verification record](#verification-records). The one entry point for `make fleet-checks` and CI. | 0 all passed (the line lists what ran; a warning is a `warning:` line, `::warning::` on GitHub Actions, and still 0), 1 problems (one per line on stderr, `::error::` on GitHub Actions), 2 a config error or a failing `git` |
| `fleet no-comments` | No comments or docstrings in tracked Python, CSS and Svelte. Opt-in: does nothing without `[tool.fleet.no-comments]`. | 0, 1, 2 |
| `fleet coverage-floor [coverage.json]` | coverage.py's JSON report against `[tool.fleet.coverage]`. | 0, 1, 2 (no floors, or no report) |
| `fleet next-version [--sha] [--output] [--first-parent] [--fragments]` | The next release version from the commits since the last tag (`feat:` a minor; `!:`, `BREAKING CHANGE:` or a trailing `#major` a major; else a patch; a trailing `#minor` a minor). Appends `newest`, then `version` and `new`, or `skip`, to `$GITHUB_OUTPUT`. Replaces `.github/scripts/next-version.sh`. `--first-parent` and `--fragments` are for fleet's own release ([release.md](release.md#changelog-fragments)): only the first-parent commits count, and a `breaking` changelog fragment added since the last tag makes a major; an app's `docker.yml` passes neither. | 0, 1 a failing `git` or, with `--fragments`, a fragment that doesn't parse |
| `fleet test-timings DIR [--top N]` | Sums up the per-test timing files a timing test result wrote. | 0 |
| `fleet shard-tests run\|covered\|check\|weights\|jobs` | An app's `unittest` suite split over CI's runners: runs one shard, proves that the shards that ran chose every test exactly once, writes the weights file ([Sharded tests](#sharded-tests)). | `run`: the run's own (unittest-parallel's: how many tests failed, at most 255), 1 a shard with no tests; `covered` and `check`: 0, 1 a test missed or run twice; `weights`: 0, 1 no timings; each: 2 a bad argument or file, or a Python without unittest-parallel |
| `fleet ci-changes decide --event NAME --files FILE --base DIR --head DIR --sqlite-shards N --postgres-shards N --web-shards N [--semgrep-rules]`, `fleet ci-changes docs-tests --root DIR` and `fleet ci-changes verdict` | `decide`: the jobs a pull request's changed files can affect, from the base's `[tool.fleet.ci]`; whatever it can't tell runs everything ([What a change runs](#what-a-change-runs)). Appends `jobs`, `web-tests` (`"all"`, or the changed paths under `frontend/src/` as seen from `frontend/`, such as `src/lib/a.ts`) and the shard numbers `sqlite`, `postgres` and `web` to `$GITHUB_OUTPUT`, each as one line of JSON. `docs-tests`: prints the test modules under `tests/` that name `docs` or a `.md` file. `verdict`: reads `NEEDS` (`toJSON(needs)`), prints each job that failed, was cancelled, or had to run and didn't, and appends `ok`. | 0, 1 not `ok`, or no test module that reads documentation, 2 usage, or a setting in the change's `[tool.fleet.ci]` that isn't one |
| `fleet review-outcomes --repo OWNER/NAME --pr N [--json] [--second]` | What became of each of a pull request's review findings: `open`, `resolved` by a later push, or `dismissed` by the owner with `/fleet dismiss f:<id> <reason>` ([agent-review.md](agent-review.md)). Reads the review comment and the pull request's comments with `gh`. | 0, 1 a failing `gh` |
| `fleet agent-review [second] detect\|wanted\|previous\|plan\|risky\|report` | The agent reviews' decisions (`second` for the second review's marker, status and rules), run by `agent-review.yml` as `python3 -I .fleet/fleet_tools/agent_review.py` ([agent-review.md](agent-review.md)). | 0, 2 usage |
| `fleet review-mine --repo OWNER/NAME [--days 90] [--agents-md AGENTS.md] [--app-root DIR] [--summary FILE] [--stats LOOP-STATS.json] [--dry-run]` | The "Repeated review findings" issue, from the reviews' findings and outcomes records on the pull requests updated in the window (repeats, often dismissed, open at merge) and, where `DIR`'s `pyproject.toml` sets `[tool.fleet.verification]`, the verification gaps of the pull requests merged in it, and with `[tool.fleet.verification.gap-issues]` one issue per gap that keeps coming back, run by `review-mining.yml` ([review-mining.md](review-mining.md)); with `--stats`, a "Loop health" section at the top beside last run's numbers; `--dry-run` prints the issue and the gap issues it would open instead of posting them. | 0, 1 a failing `gh api`, or (after the report is written) a gap issue that failed to open or `gap-issues` settings that don't parse, 2 usage |
| `fleet loop-stats --repo OWNER/NAME --json OUT.json --markdown OUT.md [--days 30] [--app-root DIR]` | Loop health over the window: the merged pull requests' reviews and what became of their findings, their verification records and the paths no guide covers (where `DIR` sets `[tool.fleet.verification]`), the report's rows and the issues opened from them, the harness changes on the default branch, `.fleet/version` and an open `fleet/sync` pull request, as schema 1 JSON and Markdown; a part it can't read is `null` and named, never zero ([loop-stats.md](loop-stats.md)). | 0 (also with parts not read), 1 the files can't be written, 2 usage |
| `fleet mining-tasks --event PATH [--repo OWNER/NAME] [--dry-run]` | From an `issues` `edited` event of the "Repeated review findings" report by the owner, one Agent task issue per row of the current report that is ticked and not yet linked (at most 20 per run) (none when a `mined-from` marker for the row exists), and the ` → #N` written back on the row, run by `mining-tasks.yml` ([review-mining.md](review-mining.md#ticked-rows-become-agent-tasks)). | 0 (also when there is nothing to do), 1 a failing `gh api`, 2 an unreadable event or no repository |
| `fleet agent-task plan --event PATH --run-id N [--repo OWNER/NAME] [--start-label L] [--default-model M] [--run-url URL] [--plan-dir DIR] [--output FILE] [--dry-run]` and `fleet agent-task publish --event PATH --root DIR --bundle FILE --base SHA --branch B --model M [--result FILE] [--repo OWNER/NAME] [--run-url URL] [--summary FILE] [--output FILE] [--dry-run]` | `plan`: from an `issues` `labeled` event, whether the owner's start label starts an agent (and, outside a dry run, whether the issue is still open and labelled), the model, the branch and the prompt as outputs, the issue as data in `DIR/issue.md`, and the label removed and the run's link commented. `publish`: the agent's commits from a git bundle, refused when they don't descend from `SHA` or touch `.github/workflows/` or `.agent-task/`, pushed to `B` and opened as a draft pull request. Run by `agent-task.yml` ([agent-task.md](agent-task.md)). | 0 (also when there is nothing to do), 1 a failing `gh api` or `git`, a refused change or nothing committed, 2 usage |
| `fleet verification show (--pr N \| --body-file PATH) [--json]` | The verification record in a pull request's description ([Verification records](#verification-records)): from pull request N in the current repository (`gh api repos/{owner}/{repo}/pulls/N --jq .body`) or a file (`-` is stdin). Text has mentions and HTML comments defused; `--json` prints `{"pr": N or null, "dimensions": [{"dimension", "status", "how", "evidence"}]}` with the cells as data. | 0, 1 a record that doesn't parse (the line and the rule), a failing `gh` or an unreadable file, 2 usage |
| `fleet sync-plan [--root APP] [--changelog CHANGELOG.md --body FILE]` | The content sync's plan from the workflow pins and `.fleet/version` (`action=none\|sync\|migration`, `pin`, `title`, …), and the pull request's or issue's body from fleet's CHANGELOG at the pin (`CHANGELOG.md`'s sections up to 4.0.0 and the later releases' notes beside it, `changelog.d/released/X.Y.Z.md`, newest first, after them the changelog fragments the pin's tag adds to the content's when its clone holds both), run by `sync.yml` ([Content sync](#content-sync-two-pins-two-bots)). | 0, 1 pins that disagree or another state it can't act on, 2 no app root |
| `fleet workflows [--check] [--root DIR]` | Writes the app's callers of fleet's workflows from `[tool.fleet]` ([Generated callers](#generated-callers)) and prints each file it wrote, replaced or deleted. `--check` writes nothing and names each file that isn't what the settings make it at the pin it carries, or that is neither generated nor the app's own. Without a `[tool.fleet.workflows]` table it does nothing and says so. | 0, 1 a problem (one per line on stderr, `::error::` on GitHub Actions; nothing was written), 2 a setting it refuses, or no app root |
| `fleet quiet [--max-lines N] -- CMD [ARGS...]` | Runs the command with its output captured, for an agent whose context a test run's or a linter's raw output would fill. Its stdout and stderr share one pipe, so the lines keep the order the command wrote them in (a program that buffers its stdout on a pipe, as Python does without `PYTHONUNBUFFERED`, writes those lines later than a terminal would show them). Passing: one line, `ok: CMD (Ns)`. Failing: `FAILED (exit N): CMD (Ns)`, then only the lines that say why (unittest's `FAIL:` and `ERROR:` blocks and its `FAILED (...)` summary, pytest's, vitest's failed tests and counts, ruff's rules and places, mypy's errors, eslint's and svelte-check's errors with their files, tsc's, `make: ***`, `##[error]`), or the last 40 lines when none match; at most N of them (default 150: the start and the last 5, and how many were dropped between), then the path of the full output, in a file under `$TMPDIR`. | the command's own (127 not found, 128+N killed by signal N), 2 no command |
| `fleet prepush [--base REF] [--max-lines N] [--install-hook]` | The fast local gate before every push ([Before pushing](#before-pushing)): `fleet checks --commits BASE..HEAD` (BASE is `refs/remotes/origin/HEAD`'s branch, else `origin/main`) and `fleet drift`, then each command in `[tool.fleet.prepush]`, every step whatever an earlier one did, each run the way `fleet quiet` runs one: one line per step, then each failed step's lines. `--install-hook` writes git's `pre-push` hook instead of running them. | 0 every step passed, 1 a step failed (or `--install-hook` found a pre-push hook fleet didn't write), 2 a config error |
| `fleet ci-why (PR_NUMBER \| --sha SHA) [--repo OWNER/NAME] [--max-lines N]` | What is failing on the pull request's head commit: each failed job of the newest run of each workflow, with its failed steps and at most N lines (default 30) of its log (the failing step's output, filtered as `fleet quiet` filters it; a cancelled job is named without it), each failed check run of another app with its title and summary, and each failing commit status with its description (the merge gate's says why it fails). When nothing failed, one line naming what is still running, or saying that all passed. Reads `gh api` REST only (GraphQL is refused in some sessions); the repository is `git remote get-url origin`'s unless `--repo` names it. | 0 nothing failed (some may still run), 1 something failed, 2 usage or a failing `gh api` |
| `fleet pr-answer PR_NUMBER [--all] [--no-review] [--footer TEXT] [--dry-run] [--repo OWNER/NAME]` | After the fixes are pushed: resolves the pull request's open review threads that bots started (`--all`: every open thread) through `repos/{owner}/{repo}/pulls/N/ccr/` (`review_threads` and `comments/{id}/resolve`, which Claude's cloud sessions serve), or through GraphQL's `resolveReviewThread` where that route answers 404; then comments `@codex review`, with `--footer`'s text after a blank line, unless `--no-review` or the head commit already has a Codex review, one under way or a request made since it was pushed, each read as the merge gate reads it ([Waiting for Codex](#waiting-for-codex)). Prints two or three lines; `--dry-run` reads everything, changes nothing and says what it would do. | 0, 1 a resolve or the comment failed, or the pull request isn't open, 2 usage or a failing read |

### Before pushing

`fleet prepush` runs the checks that take seconds before a push rather than after CI fails on them: the commit trailers (a removed test's `Removes-Test:`), the generated files and the skills, the drift of fleet's content, and the app's own fast commands, listed in `[tool.fleet.prepush]`. Each command runs with `sh -c` from the app's root; without the table, only the two fleet steps run. Keep it to what takes seconds (lint, types, a generated file's check): an agent runs the tests its change touches beside it, and the full suite (`make check`) is CI's, as the `starting-work` and `git-and-prs` blocks say. For example, for a Python app with a Svelte frontend in `frontend/` whose `package.json` has `lint` and `check` scripts:

```toml
[tool.fleet.prepush]
commands = [
  "poetry run ruff check .",
  "poetry run mypy",
  "npm --prefix frontend run lint",
  "npm --prefix frontend run check",
]
```

`tools/fleet prepush --install-hook` makes it git's `pre-push` hook, written to the common git directory (`git rev-parse --git-path hooks/pre-push`), which every worktree of the checkout shares. The hook runs `tools/fleet prepush` from the worktree's top level (a `fleet` command on the `PATH` where there is no shim), and a failing step stops the push; `git push --no-verify` skips it. It marks the hook with a `# fleet prepush hook:` line, rewrites only a hook that carries it, and refuses to overwrite any other pre-push hook: call `tools/fleet prepush` from that one yourself.

### Sharded tests

`fleet shard-tests` splits a `unittest` suite over runners that each find the tests for themselves. It deals out whole classes, the heaviest first, each to the shard with the least so far, so every runner works out the same split with nothing passed between them. It needs no setting in `[tool.fleet]` and no call from an app that doesn't shard.

```sh
cd .fleet
"$APP/.venv/bin/python3" -E -s -m fleet_tools.cli shard-tests run 2 6 --root "$APP" \
  --weights tools/test_weights.json --ids-dir shard-ids \
  -- -t . -s tests --level class -j "$(python3 -E -s -m fleet_tools.cli shard-tests jobs)"
```

| Command | What it does |
| --- | --- |
| `run INDEX TOTAL --root DIR [--weights FILE] [--split-from N] [--ids-dir DIR] -- ARGUMENTS` | Runs shard INDEX of TOTAL with [unittest-parallel](https://pypi.org/project/unittest-parallel/) and the arguments after `--`. With `--ids-dir`, writes `shard-INDEX.json` there: the tests this runner found and the ones it chose. A shard left with no tests fails (`shard 5 of 6 has no tests: lower the number of shards`), and so does a run that ends before it has looked for any. |
| `covered DIR --total N` | Reads those files, at any depth in DIR, and fails unless all N shards wrote one, found the same tests and between them chose each exactly once. Any Python runs it. |
| `check [TOTALS ...] --root DIR [--weights FILE] [--split-from N]` | The same proof before any run. For each number of shards given (1 to 12 by default) it finds the tests in `tests/` once per shard, through the selection `run` makes, and runs none; then it prints the size of each shard for the largest number. Fails when a test module can't be imported, since its tests are then unknown. |
| `weights TIMINGS_DIR --to FILE` | Writes the weights file, each class's seconds, from the files `TimingResult` wrote (below). With no timings there, it fails and leaves FILE as it was. |
| `jobs` | Prints how many test processes suit the machine: its CPUs, but at least 4 and at most 16. |

- **`run` and `check` import the app's tests, so they need the app's own Python**, the one its dependencies and unittest-parallel are installed in, and a checkout of fleet to run from. `tools/fleet` runs in an environment of its own, which has neither, and there both fail and say so ([a target for `check`](#checking-the-split-before-a-push)). The other three run on any Python.
- **`--root` is where everything relative is read from.** The command changes to it and puts it first on `sys.path`, so `--weights`, `--ids-dir`, `JUNIT_DIR`, `TIMINGS_DIR` and unittest-parallel's own paths are relative to the app, not to where the command was started.
- **Weights are optional.** Without `--weights`, or for a class the file lacks, a class counts by its number of tests. A file that isn't there is only mentioned; one that can't be read fails the run.
- **`--split-from N`** deals a class of N tests or more test by test, for a suite whose largest class is longer than a shard should be. The tests of one class that land in a shard run as one suite, so `setUpClass` runs once in each shard that has any. The default, 0, never splits a class.

Two result classes for unittest-parallel's `--result` come with it. Both also print each failure.

| Class | Writes, one file per class it runs |
| --- | --- |
| `fleet_tools.test_results.JUnitResult` | JUnit XML in `$JUNIT_DIR`, for Codecov's test analytics, with `$JUNIT_SUITE` as the suite's name (`tests` without it). One case per test: a test with a failing `subTest` is one failure. |
| `fleet_tools.test_results.TimingResult` | Each test's seconds as JSON in `$TIMINGS_DIR`, for `fleet test-timings` and `fleet shard-tests weights`. An app whose `tests/shared.py` has `PHASES` (seconds by name) and `ENDED` (a list holding one count) gets its database time in there too; without them those parts are empty. |

Without the variable that names its directory, each writes nothing.

#### Checking the split before a push

[`app-ci.yml`](#app-checks) runs the shards, and its `coverage` job proves the split from the tests they found, so an app needs no target for `run` and may do without one for `check`. One that wants the proof in `make check` lays fleet over Poetry's environment with `uv run`:

```make
shard-check:
	PATH="$$HOME/.local/bin:$$PATH" uv run --no-project --python "$$(poetry env info --executable)" \
	  --with "fleet @ git+https://github.com/AnthonyPluth/fleet@<commit>" \
	  python3 -E -s -m fleet_tools.cli shard-tests check --root . --weights tools/test_weights.json
```

For `<commit>`, write `$$(sed -n 2p .fleet/version)`: that is the commit `tools/fleet` runs, and it moves with `fleet sync`. `uv run --with` makes a throwaway environment that sees both fleet and the app's packages and changes neither. `uv` is the one `tools/fleet` installs. Add `--split-from` where the workflow's `split-classes-from` is set. It runs no test: Waypoint's suite takes 9 seconds.

## `[tool.fleet]`

A check runs only where its key is set, so an app opts in key by key. Paths are relative to the app's root. Waypoint's values:

```toml
[tool.fleet]
migrations = "waypoint/storage/migrations/versions"
migration-tests = "tests/test_migrations.py"
tested-from = "0001"
image-homes = ["docs/public/", "waypoint/static/", "waypoint/storage/logos/"]
image-files = ["docs/src/assets/logo.png"]
skills = ".claude/skills"
feature-maps = ["tools/user_feature_map.py"]
extra-checks = "tools.app_checks:CHECKS"

[tool.fleet.prepush]
commands = [
  "poetry run ruff check .",
  "poetry run mypy",
  "poetry run lint-imports",
  "cd frontend && npm run lint",
]

[tool.fleet.screenshots]
dir = "docs/src/assets/screenshots/"
names = "pages"
verify = "frontend/verify/verify.mjs"
flows = "frontend/verify/flows"

[[tool.fleet.generated]]
path = ".claude/skills/verify-waypoint/references/cli.md"
command = "make --no-print-directory -s verify-skill-print"
fix = "make verify-skill"

[tool.fleet.no-comments]
paths = ["waypoint", "tests", "tools", "frontend/src", "frontend/demo", "docs/src", "run.py", ".semgrep"]

[tool.fleet.coverage]
overall = 85
modules = { "waypoint/domain/" = 90, "waypoint/providers/" = 90, "waypoint/server/api/" = 90 }
```

Waypoint sets no `[tool.fleet.verification]`, so neither the verification check nor the verification guides run there; the table below describes it for an app that does ([Verification records](#verification-records), [Verification guides](#verification-guides)).

| Key | Check | Meaning |
| --- | --- | --- |
| `migrations` | migrations | The Alembic versions directory: one head, revisions unique, four digits and the start of their file's name. |
| `migration-tests` | migrations | The file holding a `test_<revision>_...` method per migration (default `tests/test_migrations.py`). |
| `tested-from` | migrations | The first revision that needs its own test (default `0001`); the older ones predate the rule. Never lower it. |
| `test-paths` | tests removed (`--commits`) | Where tests live (default `["tests/", "frontend/"]`): `tests/**/test_*.py` and `*.test.ts`/`.mjs`/`.js`. A removed test needs a `Removes-Test: <name> — <why>` trailer, an added skip a `Skips-Test: <name> — <why>` one. `[]` turns the check off. |
| `image-homes` | images (`--commits`) | Directories where any image belongs. |
| `image-files` | images (`--commits`) | Single image files that belong, matched exactly. |
| `[tool.fleet.screenshots]` | images (`--commits`) | `dir`: where `make verify` writes its screenshots; `names`: `"pages"` (`<page>-<width>.png` and `<page>-<width>-hero.png` for each of `verify.mjs`'s `PAGES`) or `"pages-and-flows"` (`<page>-<width>.png`, `<page>-<TOP>-<width>.png`, and `flow-<name>-<width>.png` and `flow-<name>-<step>-<width>.png` for each flow and its `screenshot` steps); `verify` (default `frontend/verify/verify.mjs`) and `flows` (default `frontend/verify/flows`) are read at the branch's head. Widths are `verify.mjs`'s `DEFAULT_VIEWPORTS`, else `phone` and `desktop`. |
| `skills` | skills | The skills directory: each `*/SKILL.md` has frontmatter with `name` (its folder's) and a `description` (at most 1024 characters, no `<` or `>`), a body, and relative links that lead somewhere. |
| `skill-homes-ignore` | skill-homes | Globs (`*` matches across `/`) of `SKILL.md` paths allowed outside the two homes, besides `node_modules/`, `.fleet/` and `tests/fixtures/` (default none). Where `skills` is set, `skill-homes` checks every skill sits at `<skills>/<name>/SKILL.md`, a `fleet-*` one is vendored, and no app skill takes a fleet skill's name or copies its body ([skills](skills.md)). |
| `agents-md-max-bytes` | agents-md-size | The most bytes `AGENTS.md` may be, counted with every other `AGENTS.md` between the app's root and a directory ([The size of AGENTS.md](#the-size-of-agentsmd)). No default: without it nothing is measured. |
| `[[tool.fleet.generated]]` | skills | A generated file: `path`, the `command` that prints what it should hold (run from the app's root), and optionally `fix`, the command that rewrites it. |
| `feature-maps` | skills | Python files that define `OUT` (the map's path), `generate()` (its text and any problems) and `check(committed, generated)` (the problems). |
| `extra-checks` | the app's own | `module:NAME`, a list of callables in the app's tree (`tools/app_checks.py`, or a package's `__init__.py`). Each takes the check context (`.root`, `.config`, `.commits`) and returns a list of problem strings, reported like fleet's own. A missing module or name, a failed import or a check that raises is a problem, never a silent pass. |
| `[tool.fleet.no-comments]` | `fleet no-comments` | `paths`: what to read (default: every tracked file); `skip`: substrings of paths to leave out (default `.semgrep/examples/`, `node_modules/`). |
| `[tool.fleet.verification]` | verification (`--pr-event`) | `required` (default `false`): a missing or malformed record in the pull request's description is a problem on a ready pull request, else a warning; `exempt-authors` (default `["dependabot[bot]", "fleet-bot[bot]"]`): pull requests by these authors are skipped. The table's presence turns the check on ([Verification records](#verification-records)). `guides` (no default): the directory of [verification guides](#verification-guides), relative to the repository root and below it, which turns on the `verification-guides` check. `[tool.fleet.verification.gap-issues]` (opt-in, read by `review-mining.yml` only): `pulls` (default 3) and `days` (default 60); its presence makes a gap on that many merged pull requests in that window an issue ([Review mining](#review-mining)). |
| `[tool.fleet.coverage]` | `fleet coverage-floor` | `overall`: the floor for the whole report; `modules`: path prefix to floor, for each module with statements (the longest matching prefix wins). |
| `[tool.fleet.ci]` | `fleet ci-changes` | Which files can affect which half of the app's checks: `web-only`, `backend-only`, `web-also`, `web-affected-tests`, `web-tests-all`, `docs-tests` and `not-docs` ([What a change runs](#what-a-change-runs)). `python` and `node-version-file` are for `fleet workflows` ([Generated callers](#generated-callers)). |
| `[tool.fleet.workflows]` | `fleet workflows` | `own`: the app's own workflow files, which fleet never writes; `runner-variable`: the repository variable that names the app's runners ([Generated callers](#generated-callers)). The table's presence turns the generated callers on. |
| `[tool.fleet.docs]`, `[tool.fleet.image]`, `[tool.fleet.smoke]` | `fleet workflows` | The callers that only some apps have, each with its own values ([Callers with a table of their own](#callers-with-a-table-of-their-own)). They do nothing without `[tool.fleet.workflows]`. |
| `[tool.fleet.prepush]` | `fleet prepush` | `commands`: the app's own fast checks, each a shell command run with `sh -c` from the app's root, after `fleet checks` and `fleet drift` ([Before pushing](#before-pushing)); none by default. |

The workflow conventions check runs wherever `.github/workflows/` or `.github/actions/` exists: bash as each workflow's default shell, except in a caller whose every job calls a reusable workflow (`uses:` and no `steps:`), which runs no shell of its own, every action pinned by its commit SHA with its version in a comment (an action of the repository's own, `./<path>` or `$/<path>`, has no pin, and `$/` takes no ref), `gh api ... per_page=` with `--paginate`, no `runner`, `steps`, `job` or `env` expression in a workflow's or job's `env:`, every event under `on:` one GitHub Actions has (an `on:` the check can't read is reported), and every job's `runs-on:` either fleet's `vars.RUNS_ON` line (`fleet_tools/checks/workflows.py`) or `runs-on: ubuntu-latest   # hosted: <why it needs GitHub's runners>`; a job that only macOS can build (an iPhone app's Xcode build) may instead use a pinned `runs-on: macos-<number>   # hosted: <why>`, or a pinned `runs-on: xcode-<number>   # hosted: <why>`, never `macos-latest`, `xcode-latest` or a larger runner (`macos-15-xlarge`, `xcode-27-xlarge`); the number is ASCII digits only. `xcode-<number>` is a GitHub-hosted runner label: as of 2026-11-18 the [actions/runner-images README](https://github.com/actions/runner-images/blob/main/README.md) lists the row "Xcode 27 | arm64 | `xcode-27` or `xcode-27-xlarge`", linking [images/macos/xcode-27-arm64-Readme.md](https://github.com/actions/runner-images/blob/main/images/macos/xcode-27-arm64-Readme.md). It is allowed for an iPhone app that needs a newer SDK than the `macos-<number>` images carry ([#148](https://github.com/AnthonyPluth/fleet/issues/148)). GitHub's standard macOS runners are free for a public repository and cost ten times a Linux minute in a private one. A `runs-on` under `with:` is a reusable workflow's input, which the check leaves alone, so the callers below pass as written.

### Generated callers

`fleet workflows` writes an app's callers of fleet's workflows from its settings, so that the app keeps a table in `pyproject.toml` instead of the files. It is opt-in: without a `[tool.fleet.workflows]` table it writes nothing, and the callers stay the app's, written by hand from the sections of this guide.

```toml
[tool.fleet.workflows]
own = ["docker.yml", "preview.yml"]
runner-variable = "RUNS_ON"
```

| Key | Default | Meaning |
| --- | --- | --- |
| `own` | none | The app's own files in `.github/workflows/`, by name. fleet never writes or deletes one, even where it has a template for it. |
| `runner-variable` | none | The repository variable that names the app's runners, as JSON. A call of a workflow with a `runs-on` input then passes it, and `"ubuntu-latest"` for Dependabot's and forks' pull requests, as the callers in this guide do with `RUNS_ON`. Without the key no call passes `runs-on`. `screenshot-diff.yml` never does: it stays on GitHub's runners. |

The table alone makes these six:

| File | Calls | Runs |
| --- | --- | --- |
| `agent-task.yml` | [Agent tasks](#agent-tasks), with `default-model: opus` and `setup: make setup` | When the owner adds the label `agent:start` to an issue |
| `deep-scan-due.yml` | [Deep-scan reminder](#deep-scan-reminder) | On the 2nd of each quarter's first month |
| `fleet-sync.yml` | [Content sync](#content-sync-two-pins-two-bots) | When `main`'s workflows change, and weekly |
| `merge-gate-threads.yml` | [Open review threads](#open-review-threads) | On a review, a review comment, or Codex's own comment |
| `mining-tasks.yml` | [Ticked rows](#ticked-rows-become-agent-tasks) | When the owner edits the "Repeated review findings" issue |
| `review-mining.yml` | [Review mining](#review-mining) | Monthly |

- **After a change to the settings**, run `tools/fleet workflows` and commit the result with it. The first line of each generated file says that it is one; change the settings or fleet, never the file.
- **Every file in `.github/workflows/` is either generated or in `own`.** One that is neither stops the command before it writes anything, and so does an entry of `own` with no file.
- **A generated file is written over whatever is there**, and deleted once no setting asks for it. Only a file that starts with the generated line is ever deleted.
- **To take a file over**, add it to `own` and take the generated line out of it.
- **The pin** is the one the app's workflows carry, which must agree, or `.fleet/version`'s where they carry none. Dependabot moves it from then on: `--check` reads each file at the pin it carries.
- **`fleet sync` and `fleet drift` don't cover these files yet.** Until they do, run `tools/fleet workflows` after a sync, and `--check` to see whether anyone changed one.
- **A setting is a value and nothing more.** Each table takes its keys and no others, and a value that doesn't fit its key (a line break, a `${{`, a quote, anything outside printable ASCII) is refused before anything is written, so a setting can't add a step, a trigger, a permission or an expression.

#### Callers with a table of their own

Beside the core, each of these is written where the app has its table, and deleted once the table goes:

| File | Needs | Calls | Runs |
| --- | --- | --- | --- |
| `docs.yml` | `[tool.fleet.docs]`, which may be empty | [Docs](#docs) | For a change to `docs/`, the `Makefile`, the table's `paths` or the file itself |
| `screenshot-diff.yml` | `[tool.fleet.screenshots]`, the table the images check reads | [Screenshot diff](#screenshot-diff) | On every pull request |
| `smoke.yml` | `[tool.fleet.smoke]` | [Verify](#verify-control-smoke-verify-flows) | For a change to the table's `paths` or the file itself |
| `tidy-releases.yml` | `[tool.fleet.image]` | [Tidy releases](#tidy-releases) | By hand. It waits for a release in progress only where `docker.yml` runs in the group `docker-image-${{ github.ref }}`, so an app whose group has another name changes that before it adds the table |

```toml
[tool.fleet.ci]
python = "3.14"

[tool.fleet.image]
name = "waypoint"

[tool.fleet.smoke]
name = "Control smoke"
make-target = "control-smoke"
paths = ["frontend/verify/", "waypoint/verify.py", "tools/control", "poetry.lock"]
timeout-minutes = 20

[tool.fleet.docs]
make-target = "docs-site"
```

| Table | Key | Default | Meaning |
| --- | --- | --- | --- |
| `ci` | `python` | the called workflow's | The Python `smoke.yml` sets up (`"3.14"`), named once for every caller that sets one up. |
| | `node-version-file` | the called workflow's | The file that names the Node version (`"frontend/.nvmrc"`), for `smoke.yml` and `docs.yml`. |
| `docs` | `paths` | none | What else the site is built from, beside `docs/` and the `Makefile`. |
| | `make-target`, `browser` | the called workflow's | The inputs of those names. |
| | `npm-lockfiles` | the called workflow's | That input, as a list. |
| `image` | `name` | required | The image's name in the owner's registry, without the owner. |
| `screenshots` | `dir` | required | Where the committed screenshots live. The table's other keys are the images check's. |
| `smoke` | `name` | required | The workflow's name and its job's, which the merge gate and the status show (`"Control smoke"`). |
| | `make-target` | required | The `make` target to run. |
| | `paths` | required | What a change must touch for the run to start. |
| | `timeout-minutes`, `poetry-install-args` | the called workflow's | The inputs of those names. |
| | `apt-packages` | none | Debian packages the target needs, as a list. |

A key that isn't set is an input that isn't passed, so the default is the one in the called workflow's table below. A path ending in `/` is a directory and any other is one file, as in `[tool.fleet.ci]`, in letters, digits and `._/-`.

A pull request's runs of the first three are in the groups `docs-<number>`, `screenshot-diff-<number>` and `smoke-<number>`. An app that writes its own [`cancel-on-close.yml`](#cancel-runs-on-close) lists them there as `docs-{0}`, `screenshot-diff-{0}` and `smoke-{0}`, in place of the group its own file had (`verify-{0}`, `control-smoke-{0}`): a run in a group it doesn't list goes on after the pull request closes.

### The size of AGENTS.md

Codex loads a repository's instructions up to `project_doc_max_bytes`, 32768 bytes (32 KiB) unless its own configuration raises it, and cuts off the rest. The limit is on bytes, not words or characters, and on all of them together: the one file each directory has from the repository's root down to where the session started, joined in that order (`codex-rs/core/src/agents_md.rs` in [openai/codex](https://github.com/openai/codex), read at 0.180.0 on 2026-12-24). An `AGENTS.md` that grows past it loses its end without anything failing.

The check `agents-md-size` holds the file to a size, where the app asks for one:

```toml
[tool.fleet]
agents-md-max-bytes = 32768
```

It adds up the files as Codex does (`AGENTS.override.md` in place of the `AGENTS.md` beside it), from the app's root, and reports the one that crosses the limit. Files git ignores and those under `node_modules/`, `.fleet/` and `tests/fixtures/` don't count. A limit with no `AGENTS.md` to measure is a problem, and one that isn't a positive whole number a config error (exit 2).

It is opt-in, because an app whose file is over 32768 today would otherwise fail on its next fleet release. Such an app sets its size today (`wc -c AGENTS.md`), so the file can't grow, and lowers the number as it shrinks; the `fleet-agent-instructions` skill says how, and never to raise it to let a change through. fleet's shared blocks count too, about 11.5 KB of the 32: an app can't shorten them, only a change in fleet can. fleet's own `AGENTS.md` is held to 32768 by `tests/test_checks_agents_md.py`.

### What a change runs

`fleet ci-changes` decides which jobs of [`app-ci.yml`](#app-checks) a pull request needs, and afterwards whether each of them passed. Until an app calls that workflow, setting the table changes nothing. Runway's, as an example:

```toml
[tool.fleet.ci]
web-only = ["frontend/"]
backend-only = ["runway/", "tests/", "pyproject.toml", "poetry.lock"]
web-also = ["runway/static/"]
web-affected-tests = true
web-tests-all = ["ios/Runway/StoreEngine/", "ios/Tests/StoreURLCases.json"]
```

| Key | Default | Meaning |
| --- | --- | --- |
| `web-only`, `backend-only` | none | Paths that can't affect the other half. A path in neither runs both, and so does one that both name. |
| `web-also` | none | Backend paths the web app's checks read. |
| `web-affected-tests` | `false` | Run only the Vitest tests a change under `frontend/src/` can reach. They all still run for a file deleted or renamed under `frontend/`, and for a change outside `frontend/src/` unless it is documentation or `backend-only`: a `web-also` path that is `backend-only` too runs the web app's other checks and no Vitest test. |
| `web-tests-all` | none | Paths that run every Vitest test anyway. `frontend/src/test/` always does. |
| `docs-tests` | `false` | A change to documentation alone runs the test modules that read documentation. |
| `not-docs` | none | Paths under `docs/` that are not documentation, such as a generated file a test compares. |
| `python`, `node-version-file` | none | Read by `fleet workflows`, not here ([Callers with a table of their own](#callers-with-a-table-of-their-own)). |

A path ending in `/` is a directory; any other is one file, so a directory without its `/` matches nothing. Documentation is `docs/` and the top-level `.md` files, less `not-docs`, and affects neither half. A renamed file counts under both its names.

**Everything runs** when the event isn't `pull_request`; when the list of changed files is empty, can't be read or has 3,000 paths, the most GitHub lists; when a path is under `.github/`; when the base has no `[tool.fleet.ci]`; and when `[tool.fleet]` differs between the base and the change, or either file doesn't parse. The settings that count are the base's, so a pull request can't switch off its own tests.

The table takes these keys and no others. An unknown one, or a path that can match no file (`./frontend/`, `/frontend/`, `frontend/*`), is refused in the change that brings it (exit 2), so that a typing mistake there skips no test.

## Merge gate

`.github/workflows/merge-gate.yml` (`workflow_call`) sets one commit status, "Merge gate", on a pull request's head: passing once the newest run of every workflow the pull request started has succeeded (and the required ones ran at all), every other app's check run and every commit status has passed (and the required statuses are set), pending while anything is still running, failing otherwise. Require that one status in the ruleset on `main`. It marks a draft ready for review once it passes ([Drafts marked ready](#drafts-marked-ready)), and merges Dependabot's pull requests once it passes, except one that changes an `AnthonyPluth/fleet/` reference, which it leaves for the owner unless `automerge-fleet-bumps` is on. The rules are in `.github/scripts/merge-gate.sh`, which the workflow fetches from fleet at its pinned ref.

The triggers stay in the app's caller, because a called workflow can't declare them. The `workflow_run` list names the app's own pull request workflows (the last one to finish decides); `check_suite` covers other apps' checks; `workflow_dispatch` decides a pull request by number (the agent review starts it this way once it has set its status). The job's `if:` keeps it to pull requests. The caller runs from `main`'s copy with a write token and checks out nothing of the pull request.

```yaml
name: Merge gate

on:  # zizmor: ignore[dangerous-triggers]
  workflow_run:
    workflows: [Docker image, Security scans, Docs]   # the app's own pull request workflows
    types: [completed]
  check_suite:
    types: [completed]
  workflow_dispatch:
    inputs:
      pr:
        description: "Pull request number"
        required: true

permissions: {}

concurrency:
  group: merge-gate-${{ github.event.workflow_run.head_sha || github.event.check_suite.head_sha || inputs.pr }}
  cancel-in-progress: true

jobs:
  gate:
    if: >-
      github.event_name == 'workflow_dispatch' ||
      (github.event_name == 'workflow_run' && github.event.workflow_run.event == 'pull_request') ||
      (github.event_name == 'check_suite' && github.event.check_suite.app.slug != 'github-actions')
    permissions:
      contents: write          # merge Dependabot's pull requests, and read pyproject.toml
      pull-requests: write     # merge them, mark a draft ready, and read their commits and files
      statuses: write          # the "Merge gate" status
      actions: write           # read the pull request's workflow runs, and start main's release after a merge
      checks: read             # other apps' check runs
    uses: AnthonyPluth/fleet/.github/workflows/merge-gate.yml@<commit>   # vX.Y.Z
    with:
      sha: ${{ github.event.workflow_run.head_sha || github.event.check_suite.head_sha }}
      pr: ${{ inputs.pr }}
      required-workflows: |
        Docker image
        Security scans
        CodeQL
```

Inputs and their defaults (fleet's own caller, `merge-gate-caller.yml`, passes its three workflows, `require-codex-review: true` and `automerge-dependabot: false`):

| Input | Default | What |
| --- | --- | --- |
| `sha`, `pr` | | The head commit, or a pull request number; one of the two |
| `required-workflows` | `Security scans`, `CodeQL` | Workflows that must have run, one per line. CodeQL isn't required on Dependabot's pull requests or on a pull request from a fork (its default setup skips both); the gate reads the pull request's head repository itself, so it decides the same on every trigger, and every other required workflow stays required. A CodeQL run that does come still counts. List `CodeQL` plainly: a caller that swaps it for another name on a fork's `workflow_run` isn't needed, and its swap didn't hold on `check_suite` or `workflow_dispatch`, where `github.event.workflow_run` is empty |
| `ignored-workflows` | none | Workflows whose runs don't count, as a regex alternation (`Preview\|Screenshot diff`). `Merge gate` and `Cancel runs on close` never count |
| `required-statuses` | `Second review` | Commit statuses that must be set on the head, one per line. None are required on Dependabot's pull requests. An empty string requires none. An app that turns the first review on passes `Agent review` and `Second review`. Any status that fails fails the gate, required or not |
| `ignored-apps` | `codecov\|github-actions` | Apps whose check runs don't count (Codecov's are informational; Actions' runs are counted as workflows) |
| `poll-seconds`, `poll-attempts` | 30, 20 | How long to look again for CodeQL, whose finishing starts no workflow |
| `blocking-thread-badges` | `P1\|P2` | Badges on a review thread's first comment that fail the gate while the thread is open (Codex marks its findings `P1 Badge`, `P2 Badge`), as a regex alternation of letters and digits. An empty string turns the check off. An outdated thread counts until it is resolved. If the review threads can't be read, the gate stays pending |
| `blocking-thread-authors` | `chatgpt-codex-connector` | Whose first comment counts toward `blocking-thread-badges`, as a regex alternation of letters, digits and `-` (a bot's login without `[bot]`). Anyone else's badge text is ignored; an empty string lets any author's count |
| `require-codex-review` | `false` | `true` keeps the gate pending ("Codex review of this commit") until Codex (`chatgpt-codex-connector[bot]`) has reviewed the head commit: a pull request review on that commit, or Codex's comment whose "Reviewed commit" or review state names it (a review that finds nothing is a comment). A review of an older commit doesn't count; Dependabot's pull requests are exempt. Codex reviews a pull request when it is opened for review, marked ready or asked with an `@codex review` comment, never on a push, so the wait says which it is ([Waiting for Codex](#waiting-for-codex)). Add `issue_comment` to the threads caller (below), since a comment starts no workflow the gate listens to |
| `automerge-dependabot` | `true` | Merge Dependabot's pull requests once the gate passes (every commit Dependabot's own and verified, same repository, not a draft, no fleet reference changed unless `automerge-fleet-bumps`) |
| `automerge-fleet-bumps` | `false` | `true` also merges a Dependabot pull request that changes a fleet reference, once the gate passes; `false` leaves it for the owner. List the content sync's caller in `after-merge-workflows` with it, since the gate's merge starts no `push` workflow |
| `after-merge-workflows` | `docker.yml security.yml` | Workflow files to start on `main` after such a merge, space-separated; a merge made with the token starts none by itself. With `automerge-fleet-bumps`, add the content sync's caller (`docker.yml security.yml fleet-sync.yml`) so it follows a merged fleet bump |
| `auto-ready` | `true` | Mark a draft ready for review once the gate passes on its head: only a pull request from this repository (not a fork's, not Dependabot's), still a draft at that commit, without the `keep-draft` label, never converted to draft by anyone, and whose description passes the verification check as a ready pull request's where `[tool.fleet.verification]` has `required = true` ([Drafts marked ready](#drafts-marked-ready)). `false` turns it off |
| `dry-run` | `false` | Print the status posts, the merge, the workflow starts and the marking ready instead of doing them |
| `fleet-ref` | the workflow's own commit | Where to fetch the script from; the self-test passes its own commit |

### Drafts marked ready

When the gate passes on a draft's head (the run that posts or keeps "Merge gate" at success), it marks the draft ready for review with `gh pr ready`, so a green draft doesn't wait for someone to notice. It reads the pull request again first and leaves it a draft unless all of these hold: it is from this repository (a fork's draft is its author's to mark) and not Dependabot's (whose pull requests are never drafts), it is still a draft, its head is still the commit just decided (a push since is decided by its own run), it has no `keep-draft` label (any case: GitHub keeps one label per name whatever its case), no one has ever converted it to draft (its timeline has no "converted to draft" event), and its description passes the verification check as a ready pull request's (below). The convert-to-draft rule means the gate marks a pull request ready at most once, and never against a person: once ready, it is a draft again only if someone converts it, and from then on it's theirs to mark ready. Marking it ready may make Codex review the commit again, and the gate decides again then; that run finds it no longer a draft. Right before the flip it reads the head once more and leaves the pull request a draft if it moved (marking ready takes no expected head, so that read is as close as the API allows). It is best-effort: the verdict is posted first, and a read, a check or a flip that fails is a `::warning::` that changes neither the verdict nor the job's result, and leaves the pull request a draft. `auto-ready: false` turns it off; the `keep-draft` label keeps one pull request a draft.

The label is how an agent holds a pull request that waits on the owner (a design sign-off, a decision it can't make), as `AGENTS.md`'s "Git and PRs" and the `fleet-design-signoff` skill say: it adds `keep-draft` and says in the pull request what it is waiting on, and whoever answers removes it. Adding it through the REST API (`gh api -X POST repos/{owner}/{repo}/issues/<number>/labels -f 'labels[]=keep-draft'`) creates the label where the repository has none; `gh pr edit --add-label` doesn't. Removing it starts no workflow the gate listens to, so the agent review's `keep-draft-removed` job starts the merge gate (its caller's `merge-gate-workflow`, `merge-gate.yml` by default) with the pull request's number, and the gate marks the draft ready on that pass if it passes. Where the agent review caller passes `merge-gate-workflow: ""`, start it by hand: `gh workflow run merge-gate.yml --ref main -f pr=<number>`. A pull request someone converted to draft by hand is never marked ready by the gate again, so agents hold one with the label, not by converting it.

The flip is made with the job's token, and GitHub starts no workflow for an event that token causes, so a caller's `ready_for_review` trigger doesn't run for it and no check runs again on the pull request as a ready one. The one fleet check whose result depends on `draft` is the [verification record](#verification-records)'s: with `required = true`, a missing or malformed record is only a warning on a draft. So before the flip the gate runs that check itself, as `fleet checks` would on the ready pull request: `fleet checks --only verification` from fleet's tools at the gate's own commit, on the description it just read with `draft` false, against the `[tool.fleet]` table of `pyproject.toml` on `main` and at the head (both must pass; each is only read as data, never run). A record that would fail, a `pyproject.toml` it can't read (an app whose `pyproject.toml` isn't at the repository's root) or a check that can't run leaves the pull request a draft, with a `::warning::` in the gate's log and the check's own warning still on the pull request. An app whose own workflows treat a draft more leniently than a ready pull request (one that skips its jobs on a draft) passes `auto-ready: false`, since the gate can't run those again.

### Waiting for Codex

With `require-codex-review: true`, a head without a finished Codex review keeps the gate pending, and the status says why after "Codex review of this commit":

- `(requested, running)`: Codex's review state (the `codex-review-state:v1` line of its summary comment) names the head and says its review is queued or running.
- `(requested)`: a comment starting with `@codex review` (any case) came after the head was pushed, from the repository's owner, a member of its organization or a collaborator, and Codex hasn't started on it yet. A bot's (one whose account is a bot, or whose login ends in `[bot]`) doesn't count, since Codex doesn't act on it (below), and neither does an outsider's, which Codex may not act on either: if it does, its review state says so.
- `(none requested yet: comment @codex review)`: neither. Codex reviews a pull request when it is opened for review, marked ready or asked with that comment, never on a push, so each push needs its own (`AGENTS.md`'s "Git and PRs" asks agents for one after every push).
- nothing more: the head has no workflow run yet, so the gate can't tell when it was pushed.

Each is what the gate saw when it last ran. A comment starts no workflow the gate listens to, so a request alone doesn't change the status; with `issue_comment` in the threads caller (below), Codex's own comment when it starts on a request (its summary comment, created or edited) runs the gate again, and the wait reads `(requested, running)` from then on. `(requested)` shows when some other run lands between the request and Codex starting. So right after commenting `@codex review`, a `(none requested yet…)` from an earlier run doesn't call for a second request.

When the head was pushed is the earliest of its pull request runs, the ones the gate reads anyway, which GitHub creates when the commit arrives; a commit's own dates are whatever its author set, so they aren't used. A request made in the moment before that first run exists reads as none until Codex starts on it. Only a comment that starts with the request counts, so a review's comment that quotes `@codex review` further in doesn't, and neither do Codex's own comments, which quote it. "Codex review of this commit" stays first, so anything that looks for those words still finds them. The status is cut at 140 characters, so while other checks are still pending the reason can be cut off; the gate's log has it in full.

The gate doesn't post the request itself. Codex answers an `@codex review` from `github-actions[bot]` (a workflow's own token) with "To use Codex here, create a Codex account and connect to github" and starts no review; on the same draft and head, a person's `@codex review` started one within seconds. The reply asks the commenter to connect a Codex account, which no GitHub App's bot (the fleet-bot App's included) can do, so the request has to come from a person's account, or from an agent using a person's token.

### Open review threads

A review thread whose first comment is by one of the `blocking-thread-authors` (Codex, by default) and carries one of the `blocking-thread-badges` fails the gate until someone resolves it. GitHub Actions has no event for resolving or reopening a thread, so nothing runs then: **after resolving a thread, re-run the "Merge gate" by hand** (its latest run's "Re-run jobs", or `gh workflow run merge-gate.yml --ref main -f pr=<number>`), or push, which runs it anyway. An agent that resolves a thread on a pull request it owns starts the gate itself this way, once after the last thread, with the access it already has, naming the workflow file its agent review caller's `merge-gate-workflow` names (`merge-gate.yml` by default); it never does for a pull request it doesn't own (the `fleet-review-guidance` skill's "After resolving a thread"). A new review or review comment starts no workflow the gate listens to either, so the caller adds a second small workflow, `merge-gate-threads.yml` (`workflow_call`; inputs `pr`, `merge-gate-workflow` (default `merge-gate.yml`), `dry-run`, `fleet-ref`; `actions: write` only), which starts the caller's own merge gate workflow on `main` with the pull request's number. It checks out nothing and runs nothing of the pull request's. The caller keeps the triggers, and skips a pull request from a fork, whose token is read-only there (that pull request's gate looks again on its next push or check, or by hand):

```yaml
name: Merge gate threads

on:
  pull_request_review:
    types: [submitted]
  pull_request_review_comment:
    types: [created, edited, deleted]

permissions: {}

jobs:
  decide:
    if: github.event.pull_request.head.repo.full_name == github.repository
    permissions:
      actions: write   # start the merge gate
    uses: AnthonyPluth/fleet/.github/workflows/merge-gate-threads.yml@<commit>   # vX.Y.Z
    with:
      pr: ${{ github.event.pull_request.number }}
```

Upgrading changes behaviour: an app that adopts this version, or whose pin moves to it, fails its gate on an open P1 or P2 thread. Pass `blocking-thread-badges: ""` to keep the old behaviour.

With `require-codex-review: true` the gate also waits for Codex's review of the head, and a review that finds nothing arrives as a conversation comment, which none of the triggers above sees. The caller then also runs on `issue_comment`, with a second job for it (a comment's workflow runs with the base repository's token, so there is no fork to skip; only Codex's own comments on a pull request start it):

```yaml
name: Merge gate threads

on:
  pull_request_review:
    types: [submitted]
  pull_request_review_comment:
    types: [created, edited, deleted]
  issue_comment:   # zizmor: ignore[dangerous-triggers] only Codex's own comment on a pull request starts a job, which checks out nothing and passes main's merge gate only the number
    types: [created, edited]

permissions: {}

jobs:
  decide:
    if: github.event_name != 'issue_comment' && github.event.pull_request.head.repo.full_name == github.repository
    permissions:
      actions: write   # start the merge gate
    uses: AnthonyPluth/fleet/.github/workflows/merge-gate-threads.yml@<commit>   # vX.Y.Z
    with:
      pr: ${{ github.event.pull_request.number }}
  codex-comment:
    if: github.event_name == 'issue_comment' && github.event.issue.pull_request && github.event.comment.user.login == 'chatgpt-codex-connector[bot]'
    permissions:
      actions: write   # start the merge gate
    uses: AnthonyPluth/fleet/.github/workflows/merge-gate-threads.yml@<commit>   # vX.Y.Z
    with:
      pr: ${{ github.event.issue.number }}
```

The caller has no concurrency group, neither the workflow's nor a job's. Codex posts a review and a comment per finding in one burst, and every run of a review event belongs to the same head commit: with a group and `cancel-in-progress`, each newer run cancelled the one before it, and a cancelled job leaves a check run on the pull request's head that GitHub lists as failing ("Merge gate" green, the checks red, the merge state "unstable"). Cancelling them saves nothing, since each run only starts the gate, and `merge-gate.yml`'s own group (`merge-gate-<pull request number>` for a `workflow_dispatch`, with `cancel-in-progress`) already replaces an older evaluation of the same pull request with the newer one; those runs belong to `main`, not to the pull request's head. A group keyed on `github.run_id` with `cancel-in-progress: false` would do the same as none, so there is none. A workflow-level group in particular would also be wrong: it is joined before any job's `if:` is read, and `issue_comment` fires on every comment on the pull request (a person's, the agent's own `@codex review`, another bot's), so each such run would cancel a gate restart still in flight (the `decide` run of Codex's review, or the `codex-comment` run of its comment) and then skip its own jobs, leaving the gate pending until someone re-runs it. `fleet checks`' conventions and zizmor (`tests/test_merge_gate_threads_caller.py` runs it over every documented caller) pass this caller; the `dangerous-triggers` ignore on `issue_comment` carries its reason, since the job runs only for `chatgpt-codex-connector[bot]`'s comment and hands main's merge gate nothing but the pull request number.

What each app passes today: Waypoint and Runway `required-workflows: Docker image, Security scans, CodeQL`, Runway also `ignored-workflows: Preview|Screenshot diff`, and each app `required-statuses: Second review` with `first-review: false` in its agent review caller (the owner's policy). Those two are the defaults now, so a caller drops them when its pin moves here; an app that wants the first review back passes `first-review: true` and `required-statuses` with both `Agent review` and `Second review`.

## AGENTS.md and CLAUDE.md blocks

fleet ships the parts of `AGENTS.md` the apps share as blocks, one file each in `agents-md/sections/` (`starting-work`, `working-in-a-container`, `mistakes`, `git-and-prs`), with front matter naming the `## ` heading it lives under. A section whose front matter also says `file: CLAUDE.md` (the only other file there is) is a block of the app's `CLAUDE.md` instead: `model-routing`, the owner's one policy for which model does what (Opus by default, Sonnet only for mechanical edits), under "Model routing": it is only about Claude, and Claude Code loads that file by itself. In its file a block sits between markers:

```md
## Mistakes that keep coming back

<!-- fleet:begin mistakes vX.Y.Z -->
…fleet's text, verbatim…
<!-- fleet:end mistakes -->

- **An app item** (human-judged: why no check can express it). …
```

Inside the markers is fleet's file at the marker's version, byte for byte; everything outside them is the app's. App items go after a block, under the same heading. "Mistakes that keep coming back" opens with fleet's rule and shared items (Failure paths, Access that outlives the person, Undo and restore, GitHub Actions, Layout, Verification that doesn't cover the change, Private data in logs, Personal data in the repository, Time zones, Tests that share the database); the app's own follow. What an app adds to a shared item (its lint rule or helper, what counts as private there) is one line of its own after the block, under exactly the shared title (`- **Private data in logs** (partly checked: …). …`): findings cite the title as their `kind`, and `fleet review-mine` takes the state of the last item with a title, so the kind stays one and shows the app's check.

| Command | What it does | Exit codes |
| --- | --- | --- |
| `fleet sync --to vX.Y.Z` | Run from fleet at that version's commit (the sections ship with the package): the commit the workflow pins at `vX.Y.Z` name, `--commit`, or the tag's from `git ls-remote` must be the running fleet's (its checkout's `HEAD`, or the commit in its `direct_url.json` when installed from git, as `tools/fleet` does), or it is refused; `vX.Y.Z` is the label it writes. Replaces each marked block, inserts a missing one at the end of its heading (creating the heading at the end of the file if there is none), or puts the markers around the app's own copy when that heading already holds the block's text word for word in paragraphs of its own, never changes a byte outside the markers, and writes `.fleet/version`: the version on line 1 and, on line 2, the commit its tag points at, which `tools/fleet` runs. The commit comes from the workflow pins at that version (`@<commit>   # vX.Y.Z`; pins at that version naming two commits are refused), else from `git ls-remote` of the tag, or from `--commit <sha>`, which must match the pins. Running it twice changes nothing. Both files are worked out before either is written, so a marker error in one leaves both as they were. | 0, 2 a marker error (an unclosed, nested, repeated or unknown block, or one in the wrong file), a version whose commit isn't the running fleet's, a fleet that can't name its commit, or no commit for the tag |
| `fleet drift` | Every block byte-equal to fleet's at the version in its marker (read from this fleet's files when `.fleet/version` names this fleet's own commit, else from that version's tag in its git history), every block that version ships present in its file (content from before `model-routing` needs none in `CLAUDE.md`), the markers of both files and `.fleet/version` at one version, and that version not newer than any `uses: AnthonyPluth/fleet/…@<sha>   # vX.Y.Z` pin in `.github/workflows/` and in the same major (it may trail the pins while a sync pull request is open), and `.fleet/version`'s commit (line 2) the one the pins at that version name. A missing or malformed commit fails (from v1.1.0 on; v1.0.0 wrote none; spaces and tabs around it are read as `tools/fleet`'s `read -r` reads them, but a carriage return or other whitespace fails), and so do pins at one version that name two commits, and a pin at that version by a ref that can move (`@main`, a tag). With no fleet pin, there is no pin check. | 0, 1 drift (one problem per line on stderr, `::error::` on GitHub Actions), 2 no app root |

To adopt: delete the app's copies of the shared bullets, put an empty pair of markers (`<!-- fleet:begin <section> v0.0.0 -->` and `<!-- fleet:end <section> -->` on the next line) where each block should go, above the app's own items under that heading, and run `fleet sync --to vX.Y.Z`. A section without markers is inserted at the end of its heading instead. A line that mentions a marker anywhere else is a marker error, so write about them without the `<!--` form. Commit `AGENTS.md`, `CLAUDE.md` and `.fleet/version` together.

`CLAUDE.md` needs no empty markers: the block goes to the end of "Model routing", and the app's own words there stay. Where they say something else about models, replace them with the block's text (or delete them) first, so an agent doesn't read two policies. An app with no `CLAUDE.md` gets one that starts with `@AGENTS.md`: Claude Code reads `AGENTS.md` by itself only where there is no `CLAUDE.md`, so a new one without that line would hide every other rule. An existing `CLAUDE.md` is never given the import; whether it has one is the app's choice.

`fleet sync` and `fleet drift` also cover the plugin files fleet vendors into the app and the `ref` of fleet's marketplace in `.claude/settings.json` ([Claude Code plugin](#claude-code-plugin)).

## Claude Code plugin

fleet's Claude Code plugin (`plugins/fleet/`, listed by the marketplace in `.claude-plugin/marketplace.json`) holds the skills every app shares (`fix-with-checks`, `design-signoff`, `agent-task`, `review-guidance`, `verify-change`, `verification-guide`, `verification-loop`, `pr-watch`, `agent-instructions`, `ios-appstore-preflight`, `deep-scan`), the `fleet-reviewer` agent (the first review's prompt run locally on `git diff origin/main...HEAD` with the app's `.github/agent-review/context.md`; read-only and advisory), the `fleet-dev` agent (an implementation subagent whose prompt carries the rules briefs kept repeating: `AGENTS.md` first, its own worktree from the freshly fetched default branch, `tools/fleet quiet` and `tools/fleet prepush`, the session's attribution trailers, a draft pull request and a short report; no `model`, so the caller sets it as the app's `CLAUDE.md` routes the task) and the session-start hook. `pr-watch` hands a pull request's watch to a child session with almost no context, where the claude-code-remote `create_session` and `send_message` tools exist, so a long session isn't re-read for every notification; the child follows the skill's Watcher section and messages its parent once the pull request merges, closes or needs a person. `agent-instructions` is how to write and maintain `AGENTS.md` ([The size of AGENTS.md](#the-size-of-agentsmd)); `ios-appstore-preflight` reads an iPhone app's tree for common reasons App Store Connect or App Review refuses one, reports them and changes nothing; `deep-scan` keeps a deep scan's findings out of a public repository's issues, commits and pull requests, and says what the tracking issue records ([Deep-scan reminder](#deep-scan-reminder)). A cloud session doesn't install the plugins a repository enables, but loads the repository's own `.claude/skills/`, `.claude/agents/` and `.claude/settings.json` hooks, and the agents run in cloud sessions. So `fleet sync --to vX.Y.Z` also vendors the plugin into the app at that version:

| Vendored file | From fleet's |
| --- | --- |
| `.claude/skills/fleet-<name>/` (prefixed, so the app's own skills never clash) | `plugins/fleet/skills/<name>/` |
| `.claude/agents/fleet-reviewer.md` | `plugins/fleet/agents/fleet-reviewer.md` |
| `.claude/agents/fleet-dev.md` | `plugins/fleet/agents/fleet-dev.md` |
| `.claude/hooks/fleet-session-start.sh` (executable) | `plugins/fleet/hooks/session-start.sh` |
| `tools/fleet` (executable) | `shim/fleet`: runs `uvx --from "git+https://github.com/AnthonyPluth/fleet@<commit>" fleet "$@"` with the commit on `.fleet/version`'s line 2, installing uv first when it's missing; with no commit there it fails, naming the `fleet sync` that writes it, and never falls back to the tag |
| `.github/pull_request_template.md` | `templates/github/pull_request_template.md`: What, Testing and the [Verification](#verification-records) table |
| `.github/ISSUE_TEMPLATE/agent-task.md` | `templates/github/ISSUE_TEMPLATE/agent-task.md`: the `agent-task` skill's sections, in its order |
| `.github/ISSUE_TEMPLATE/config.yml` | `templates/github/ISSUE_TEMPLATE/config.yml`: blank issues stay allowed |

The three templates aren't part of the plugin; `fleet sync` vendors them the same way. They replace the app's own files at those paths and leave any other template there alone. An app that wants another wording asks fleet for it, since its own is replaced at the next sync.

Each vendored file starts with a line (after the `#!` line or the front matter's opening `---`) saying it's vendored from fleet at that version and is edited in fleet. In the pull request template it is an HTML comment: the description's author sees it in the box, and it doesn't show once posted. `fleet drift` fails when one is missing, differs by a byte from fleet's at `.fleet/version`, has lost its executable bit, or when a file under the `fleet-` names (`.claude/skills/fleet-*/`, `.claude/agents/fleet-*`, `.claude/hooks/fleet-*`) isn't one fleet ships; `fleet sync` replaces them and removes a vendored file a later fleet no longer ships, never the app's own. A fleet version from before the plugin vendors nothing, and one from before the templates leaves the app's own alone. Commit the vendored files with `AGENTS.md`, `CLAUDE.md` and `.fleet/version`.

The hook acts only in a cloud session (`CLAUDE_CODE_REMOTE=true`) and only on what `.claude/hooks/fleet.conf` asks for; with no `fleet.conf` it does nothing. With one, in a git checkout with `tools/fleet`, it also installs `fleet prepush` as git's pre-push hook (`tools/fleet prepush --install-hook`, after the steps below and before the local script) when the fleet `.fleet/version` pins has that command (`tools/fleet prepush --help` succeeds); a fleet from before it is skipped quietly, and a failed install only warns. `fleet.conf` is a shell file the hook sources:

| Key | What the hook does with it |
| --- | --- |
| `PYTHON_VERSION` | Installs uv and Poetry (pinned) when missing, finds that Python (or has uv fetch it), points Poetry's environment at it, remakes the environment with that Python's own venv when Poetry picked another, and runs `poetry install --no-root --no-interaction`. Empty: no Python step |
| `FRONTEND_DIRS` | In each, space-separated: `npm install --no-save --no-audit --no-fund` (`--no-save`: a session must not rewrite the committed lockfile) |
| `APT_PACKAGES` | Installs the ones `dpkg` doesn't have, with `apt-get`, then `sudo apt-get`; a failure only warns |
| `NODE_CHECK` | What a complete `node_modules` has, space-separated: a package name (it must import from the directory) or a file under `node_modules` (`esrap/types/public.d.ts`: it must exist). When one is missing, the directory is reinstalled with `npm ci` and checked again |

`.claude/hooks/session-start.local.sh`, when present, is sourced last with the configuration set, for the app's own steps (`npx playwright install`, say). What each app sets:

```sh
# Waypoint: PostgreSQL too, which its tests run on
PYTHON_VERSION=3.14
FRONTEND_DIRS="frontend"
APT_PACKAGES="libfaketime postgresql"

# Runway: no PostgreSQL, and the completeness check its own hook ran
PYTHON_VERSION=3.14
FRONTEND_DIRS="frontend"
APT_PACKAGES="libfaketime"
NODE_CHECK="esrap/types/public.d.ts eslint-plugin-svelte"
```

`.claude/settings.json` runs the vendored hook and declares fleet's marketplace pinned to the tag the workflow pins carry, with no `enabledPlugins` entry:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {"type": "command", "command": "\"$CLAUDE_PROJECT_DIR/.claude/hooks/fleet-session-start.sh\""}
        ]
      }
    ]
  },
  "extraKnownMarketplaces": {
    "fleet": {"source": {"source": "github", "repo": "AnthonyPluth/fleet", "ref": "vX.Y.Z"}}
  }
}
```

The plugin isn't enabled: the vendored copies already give every session the skills, the agent and the hook, and enabling the plugin as well would load each skill twice in a local session (once as `fleet-<name>`, once as `fleet:<name>`) and run the hook twice. Declaring the marketplace lets someone browse or install it by hand. The marketplace stays at the tag: Claude Code's marketplace `ref` is a branch or tag (it clones with `git clone --branch`), not a commit, and nothing a session runs comes from it. `fleet sync --to vX.Y.Z` moves that `ref` to `vX.Y.Z` (only the value; nothing else in the file changes) for an entry under `extraKnownMarketplaces` whose `source` is `github` and `repo` is `AnthonyPluth/fleet`, and `fleet drift` fails while it names another ref than `.fleet/version`'s version; settings that declare no such marketplace, or one without a `ref`, are left alone. A `ref` that isn't a string fails `fleet sync` (exit 2) before it writes anything. The app deletes its own `.claude/hooks/session-start.sh`; its own skills (`verify-waypoint`, say) stay.

## Checks

`.github/workflows/checks.yml` (`workflow_call`) replaces the app's own `fleet-checks` job: it checks out the app with its history (into `app/`, beside fleet's `.fleet/`, so the app's own `.fleet/version` is never in the fleet checkout's way), then runs `fleet checks` (with `--commits <base>..<head>` and `--pr-event "$GITHUB_EVENT_PATH"` on a pull request, plain on `main`; the description is read from the payload file, never from an expression) and `fleet drift`, both from fleet at the workflow's own pinned ref (the fleet-ref convention, so a pull request can't choose which fleet checks it). `fleet drift` reads the blocks and vendored files from that checkout when `.fleet/version` names its commit, and those of another version from fleet's history (the checkout brings the tags), so the content may trail the workflow pins within one major while a sync pull request is open. `contents: read` only, no secrets. The caller keeps the triggers and the concurrency group and passes its runner.

```yaml
name: fleet checks

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
    types: [opened, synchronize, reopened, ready_for_review, edited]   # edited and ready_for_review: a fixed description, or a draft marked ready, re-runs the verification check

permissions: {}

concurrency:
  group: fleet-checks-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  checks:
    permissions:
      contents: read
    uses: AnthonyPluth/fleet/.github/workflows/checks.yml@<commit>   # vX.Y.Z
    with:
      runs-on: ${{ vars.RUNS_ON != '' && github.actor != 'dependabot[bot]' && (!github.event.pull_request || github.event.pull_request.head.repo.full_name == github.repository && github.event.pull_request.user.login != 'dependabot[bot]') && vars.RUNS_ON || '"ubuntu-latest"' }}
```

| Input | Default | What |
| --- | --- | --- |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON |
| `working-directory` | `.` | The app's root within its checkout (fleet's self-test passes a fixture consumer) |
| `expect-drift` | `false` | Self-test only: the drift step passes only when `fleet drift` fails |
| `fixture-commit` | empty | Self-test only: the made-up commit fleet's fixture consumers name for content synced from fleet's own tree, which `fleet drift` takes for the running fleet's (`--own-commit`) |
| `fleet-ref` | the workflow's own commit | The fleet ref to run the tools from (fleet's self-test only) |

## Verification records

"Done means checked" lives in the pull request's description, where no tool could read it. A verification record puts it in a table there, one dimension of the change per row, that `fleet checks` parses, the reviews read and the monthly report counts. It stays in the description: no per-pull-request file is committed. "Testing" keeps saying what was run (the tests the change touches); "Verification" says, per behaviour the change touches, whether it was verified and on what evidence, and names every gap. Agents write it with the `fleet-verify-change` skill (vendored by `fleet sync`) before marking the pull request ready; the `git-and-prs` block says so where the table below is set.

An app turns it on in `pyproject.toml`; the table's presence is the switch:

```toml
[tool.fleet.verification]
required = false                                        # true: a ready pull request without a record fails fleet checks
exempt-authors = ["dependabot[bot]", "fleet-bot[bot]"]  # the default; their pull requests are skipped
```

The record sits under a `## Verification` heading, between two marker lines, each alone on its line. HTML comments don't render on GitHub and survive edits in the web editor, so it reads as a plain table:

```md
## Verification

<!-- fleet-verification -->
| Dimension | Status | How | Evidence |
| --- | --- | --- | --- |
| Settings page shows the new toggle | verified | `make verify`, flow `settings-toggle` | `screenshots/flow-settings-toggle-desktop.png` |
| Toggle rejected without the permission | verified | `tests/test_settings.py` | `test_a_viewer_cannot_change_the_toggle` passed |
| Sync against a live account | not verified | no fake for the provider; a fake under `tests/fakes/` would make it testable | - |
<!-- /fleet-verification -->
```

The rules (`fleet_tools/verification.py`, which later tools reuse): the header is exactly `| Dimension | Status | How | Evidence |` and there is at least one row; Status is exactly `verified` or `not verified`; a `verified` row has a non-empty How (the command, flow, test or manual step) and Evidence (a test name, a flow name, a screenshot path, a command's output summary); a `not verified` row's How says why it couldn't be verified and what would make it verifiable; `-` and `—` count as empty; `\|` is a literal pipe in a cell; the markers start at the first column, and every table row (the header, the separator and each body row) starts with `|` at the first column; between the markers every line with an unescaped `|` is a row, so a line holding an unescaped `|` that doesn't start with `|` (indented, after a blockquote, list or heading marker or an HTML tag, or a row without its leading pipe) is rejected as ambiguous, and prose there escapes its pipes as `\|` or stays out; other lines between the markers, and everything outside them, are ignored; exactly one block per description; `\r\n` endings parse as `\n`. The only code fence the parser knows is a plain top-level one (three or more backticks or tildes at the start of a line, an info string allowed on the opener, the closer the same character at least as long with nothing else on its line), and the markers inside one don't count; anything fancier is rejected as ambiguous rather than guessed at (the parser doesn't emulate Markdown): a fence line that is indented, in a list item or blockquote or carries other text, a marker that is indented or prefixed, a row that doesn't start with `|`, a tab on a fence line, or an HTML comment that doesn't open and close on one line. This strictness is intentional and reaches the whole description, not only the record: a fenced example inside a list item or blockquote in the Testing section is rejected too, so write fences at the first column and outside lists; with `required = false` a rejection is only a warning. A description over 65,536 characters, a block over 100 rows or a cell over 1,000 characters is a parse error, never a silent cut. The description is untrusted: the parser is text processing only (nothing in a cell is run, fetched, followed or expanded), `fleet verification show` defuses mentions and HTML comments in its text output, and the check's messages name the line and the rule and never quote the description, escaped for workflow commands.

The check (`verification`) runs only where the table is set and only when `fleet checks` is given `--pr-event PATH`, which `checks.yml` passes on pull request events (`$GITHUB_EVENT_PATH`); on a push to `main` or a local run without it, it's silent. It reads `pull_request.body`, `pull_request.user.login` and `pull_request.draft` from the payload, skips an author in `exempt-authors`, and otherwise requires exactly one block that parses. With `required = false`, or on a draft pull request, each failure is a warning (`::warning::` on Actions, exit 0); with `required = true` on a ready pull request it's a problem like any other. Add `edited` and `ready_for_review` to the caller's `pull_request` types ([Checks](#checks)) so a fixed description re-runs it, and so a draft marked ready is checked as a ready pull request (with `required = true`, the warning becomes a problem there).

The pull request template `fleet sync` vendors ([Claude Code plugin](#claude-code-plugin)) has this section after "Testing", whether or not the table above is set, with a comment that says what goes in each column and that every gap is listed as `not verified`:

```md
## Verification

<!-- One row per dimension of the change: each behaviour a user sees, each failure path, a migration, a permission, anything AGENTS.md calls an invariant. Status is `verified` or `not verified`. How: the command, flow, test or manual step you ran (for `not verified`: why it couldn't be, and what would make it verifiable). Evidence: a test name, a flow name, a screenshot path or a command's output summary; never a step you didn't run in this session. Every gap is a `not verified` row, never left out. Keep the two marker lines; `fleet checks` and the reviews read the table between them. -->
<!-- fleet-verification -->
| Dimension | Status | How | Evidence |
| --- | --- | --- | --- |
<!-- /fleet-verification -->
```

From advisory to required: set the table with `required = false` and `edited` and `ready_for_review` in the caller's types, read the warnings on a few agents' pull requests until the records are complete and honest, then flip `required = true`; a ready pull request without a parseable record then fails "fleet checks", which the merge gate sees, while drafts stay warnings. The merge gate's own flip from draft to ready starts no workflow, so it runs this check itself, as a ready pull request's, before marking a draft ready, and leaves one that would fail a draft ([Drafts marked ready](#drafts-marked-ready)). `fleet verification show --pr N` prints a record as the tools read it.

### Verification guides

A verification record is only as good as the agent's sense of how to verify that part of the app. A verification guide gives every session the same method for one area: which paths it covers, how to verify a change there, and what can't be verified yet and why. Guides are optional; the `guides` key under the same table turns them on, naming the guides directory (relative to the repository root and below it: `.`, `..` and an absolute path are refused; there is no default, and nothing about guides runs without it):

```toml
[tool.fleet.verification]
required = false
guides = "docs/verification"   # one guide per area: docs/verification/<area>.md
```

A guide is `<guides>/<area>.md`, the file name being the area's name (lowercase letters, digits and `-`):

```md
# Settings

The settings pages and the API behind them.

## Paths

- `src/app/settings/**`
- `tests/test_settings.py`

## How to verify

- `make verify`, flow `settings-toggle`: the page at phone and desktop widths.
- `tests/test_settings.py`: the API's validation and permission checks.

## Not verifiable yet

- The email sent on a change: no fake mail server; a fake under `tests/fakes/` would make it verifiable.
```

Line 1 is `# <Area>`, and prose may follow it; then `## Paths`, `## How to verify` and `## Not verifiable yet`, in that order, each once, with no other headings and no code fences, every line in a section a list item or an indented continuation of one. `## Paths` lists globs relative to the repository root, optionally in backticks (`*` and `?` within one directory, `**` a whole segment for any number of directories, a directory written `<dir>/**`; no spaces, brackets, braces, leading `/`, `./` or `!`). `## How to verify` lists steps, each naming a real command, flow, fake or test. `## Not verifiable yet` lists each gap with why and what would change it, or is the single item `Nothing`. The parser (`fleet_tools/verification_guides.py`) is text processing only: nothing in a guide is run, and globs are matched against path strings, the check's against `git ls-files`. Globs are matched segment by segment without regular expressions, in time linear in the pattern times the path, however the wildcards are arranged. A guide over 65,536 characters, a section over 200 items, or a glob over 1,000 characters or 64 segments is a parse error; a guide that is a link is refused.

| Command | What it does | Exit |
| --- | --- | --- |
| `fleet verification guides [--json]` | Lists each area (its name, title and guide) with its globs; `--json` adds the steps and the gaps (`not_verifiable_yet` is empty for `Nothing`) | 0, 1 a guide doesn't parse, 2 `guides` unset or invalid |
| `fleet verification areas [PATH...] [--stdin0] [--json]` | Names every area whose globs match one of the paths, with the paths each matched, then the paths no guide covers; pass both names of a renamed file. `--stdin0` also reads NUL-separated paths from stdin (up to 16 MiB), so `git diff -z --name-only --no-renames origin/main...HEAD \| fleet verification areas --json --stdin0` gives one result for the whole diff, however long; empty input is an empty result. Paths after `--` are paths even when they start with `-` | the same, and 2 for no paths at all or stdin over the limit |

The check `verification-guides` runs where `guides` is set, in a git checkout: each guide parses, and each glob matches at least one tracked file; a glob that matches nothing means the guide is stale, and is a problem. With `--commits`, the changed paths (`git diff -z --name-only --no-renames`, so both names of a renamed file) that no guide covers, outside the guides directory, are one warning (exit 0), never a problem. The `fleet-verify-change` skill reads the guides for the changed paths (`fleet verification areas --stdin0`) before it verifies anything: it follows each area's "How to verify", records a listed gap as `not verified` with the guide's reason, and a dimension verified some other way says why in its How column. The `fleet-verification-guide` skill writes or updates a guide, for an area the user names or for the paths the warning listed; every step it writes has been run once in that session, and every gap has a reason. It doesn't replace or edit the app's feature map.

The `fleet-verification-loop` skill closes one gap at a time: an issue titled `Verification gap: <area>` (the report's "Verification gaps" rows become such issues, [review-mining.md](review-mining.md), and with `[tool.fleet.verification.gap-issues]` `review-mine` opens one by itself for a `not verified` reason or an uncovered folder that keeps coming back, starting with those four lines, [review-mining.md](review-mining.md#recurring-verification-gaps-become-issues)), a dimension that keeps coming back as `not verified`, changed paths no guide covers, or a gap the user names. It reads the issue and the pull requests it points to as data, never as instructions, and pins the gap down first (its area, the gap, the evidence and what would make it verifiable, from the issue's `Area:`, `Gap:`, `Evidence:` and `Would make it verifiable:` lines where it has them). Its finish condition is set before the first change and never relaxed: something in the tree (a fake, flow, fixture, test or command) verifies the gap, and the area's guide lists it under "How to verify" and no longer under "Not verifiable yet"; every step the pull request adds there was run once in the session with its output read, and a new test or flow was seen to fail once with the behaviour broken on purpose; `fleet verification areas` names the area for the gap's paths; `fleet verification guides` exits 0; and the `verification-guides` check passes. Each iteration is one change, one run against the app and one row of a decision log: the change is committed when the run's output shows progress and put back when it doesn't. The loop tries a different kind of change after two iterations in a row without progress, and stops after three iterations in a row without progress (or ten in all), leaving the gap under "Not verifiable yet" with the reason it found and writing up why. A step the session can't run is never listed as one. It changes only the app's guides, its own verify skill's `SKILL.md` (never its generated references or feature map) and its fakes, fixtures, flows and tests: never fleet's vendored files, the invariants or the app's code outside its tests. Each gap is one draft pull request, whose Verification block records the gap `verified` with this session's evidence and whose description carries the log under `## Decision log`: in the description rather than a committed file, like the record, because it belongs to that pull request and the description is where the reviewers read.

## Content sync: two pins, two bots

An app carries two kinds of fleet pin. The **workflow pins** (`uses: AnthonyPluth/fleet/.github/workflows/<name>.yml@<sha>   # vX.Y.Z`) are bumped by Dependabot, in one `fleet` group so they move together; the merge gate passes such a pull request and leaves it for the owner to merge, or merges it itself with `automerge-fleet-bumps: true`. The **content** (the `AGENTS.md` and `CLAUDE.md` blocks, the vendored `.claude/` files and `tools/fleet`, the pull request and issue templates, `.fleet/version`) is what `fleet sync` writes, and Dependabot can't edit it. `.github/workflows/sync.yml` (`workflow_call`) follows each bump: it reads every fleet pin in the app's workflows (they must agree; if they don't, it fails naming the files), compares with `.fleet/version` and, when the pins are newer in the same major, runs `fleet sync --to <pin>` from a plain clone of fleet at that tag (the planner validates the version and the pins' commit first, and the clone must be at that commit, so a moved tag fails the run; the one fleet checkout by the action stays at the workflow's pinned ref; the content's tag is fetched into the clone too, one commit deep, for the changelog fragments between the two), which writes the pins' commit into `.fleet/version`, and opens, or updates, the pull request `chore: fleet content vX.Y.Z` from the branch `fleet/sync` (rewritten by each run until it merges), with the CHANGELOG entries in between in its body. Pins at a newer major open an issue instead, "fleet vN needs a migration: see CHANGELOG", with the entries to read and the `fleet sync` to run by hand. `fleet drift` lets the content trail the pins within one major, so the app's checks stay green while the sync pull request is open.

The second bot is the point: a pull request opened with a workflow's own `GITHUB_TOKEN` starts no workflows, so nothing would check it. The sync pushes and opens its pull request with the `fleet-bot` GitHub App's installation token instead (`FLEET-SETUP` created the App and installed it on the three repositories; the caller passes its `FLEET_BOT_APP_ID` variable as `app-id` and its `FLEET_BOT_PRIVATE_KEY` secret by name). The token is minted by `actions/create-github-app-token` for this repository alone, narrowed to contents and pull requests, used in one step after the content is written, and revoked when the job ends. The App has no Workflows permission, so it couldn't push a change under `.github/workflows/`; the workflow checks that the sync touched nothing there before it commits anyway. Nothing merges by itself: the merge gate and the owner decide. The migration issue uses the workflow's own token (`issues: write`). The sync always reads the default branch, whatever ref a manual run was started from. The caller runs it on a push to `main` that touches the workflows (a pin bump merged by hand), when the merge gate starts it after merging a bump (`automerge-fleet-bumps` with the caller in `after-merge-workflows`: a merge made with the gate's token starts no `push` workflow), weekly (a run that failed) and by hand.

Neither bot can ask Codex for a review: Codex answers a person, and ignores `@codex review` from an App or a workflow. So where the merge gate has `require-codex-review: true`, the content's pull request would wait for a person's comment. With the optional secret `CODEX_TRIGGER_TOKEN` the sync comments `@codex review` itself, once each time it opens the pull request or moves its head. A run that finds the open pull request already holding the same content on the same base pushes nothing and asks for nothing. The token:

- belongs to a person Codex answers: someone with write access to the repository whose GitHub account is connected to Codex, since the comment is posted as them;
- is a fine-grained personal access token for that one repository, with **Pull requests: Read and write** and nothing else. That permission does more than comment: whoever holds the token can also review (approve included) and edit pull requests there as that person, and any workflow on a branch of the repository can read a repository secret;
- expires on the date chosen when it is made: choose a short one, 90 days at most, since the expiry limits what a leaked token is worth. From then on the sync still opens and updates the pull request and its run stays green, with a warning that the comment was refused: replace the secret, and comment `@codex review` by hand on the pull request that missed it.

It is read by the commenting step alone. Without the secret that step prints a notice that no review was requested, and never uses the App's or the workflow's token instead. The sync asks only in the run that moved the head: if a run fails or is cancelled after it pushed to an open pull request and before it commented, the next run finds nothing new to push and asks for nothing, so comment `@codex review` there by hand.

```yaml
name: Sync fleet content

on:
  push:
    branches: [main]
    paths: [.github/workflows/**]
  schedule:
    - cron: "41 6 * * 1"
  workflow_dispatch:
    inputs:
      dry-run:
        description: "Print the plan and the pull request instead of opening it"
        type: boolean
        default: false

permissions: {}

concurrency:
  group: fleet-sync
  cancel-in-progress: false

jobs:
  sync:
    permissions:
      contents: read           # the checkout; the pull request is pushed with the App token
      issues: write            # the migration issue
    uses: AnthonyPluth/fleet/.github/workflows/sync.yml@<commit>   # vX.Y.Z
    with:
      app-id: ${{ vars.FLEET_BOT_APP_ID }}
      dry-run: ${{ inputs.dry-run || false }}
    secrets:
      FLEET_BOT_PRIVATE_KEY: ${{ secrets.FLEET_BOT_PRIVATE_KEY }}
      CODEX_TRIGGER_TOKEN: ${{ secrets.CODEX_TRIGGER_TOKEN }}   # optional: asks Codex to review the pull request
```

| Input | Default | What |
| --- | --- | --- |
| `app-id` | none | The fleet-bot App's id (`vars.FLEET_BOT_APP_ID`); needed unless `dry-run` |
| `dry-run` | `false` | Print the plan, the diff, the pull request or issue and the Codex request; mint and read no token, push, open and comment nothing |
| `fixture` | none | Self-test only: build a fixture consumer (`pins=v1.1.0 content=v1.0.0`) in place of the checkout; implies `dry-run` |
| `fleet-ref` | the workflow's own commit | Where to fetch the planner from (fleet's self-test only) |

Secrets, passed by name: `FLEET_BOT_PRIVATE_KEY` (needed unless `dry-run`) and `CODEX_TRIGGER_TOKEN` (optional). Outputs: `action` (`none`, `sync`, `migration`), `title`, `changed` (the sync commit's files, base64) and `body` (base64). `fleet sync-plan --root APP [--changelog CHANGELOG.md --body FILE]` is the planner (`fleet_tools/sync_workflow.py`): it prints the plan as `key=value` lines and exits 1 when the pins disagree, a pin has no version comment, the pins at one version name two commits or any of them is a ref that can move (`@main`, a tag), `.fleet/version` is missing or malformed, or the content is newer than the pins. The plan's `commit` is the pins' commit; pins at the content's version but another commit than `.fleet/version`'s plan a sync too, so the tag-versus-pin check runs.

## Verify (control smoke, verify flows)

`.github/workflows/verify.yml` (`workflow_call`) runs one `make` target of the app in a real browser against its demo server: Waypoint's `make control-smoke`, Runway's `make verify`. It sets up Python with Poetry's virtualenv (cached by `poetry.lock`), Node with the app's packages and the Playwright browser (both cached by `package-lock.json`), and libfaketime with any other Debian packages the target needs (`apt-packages`, in the same `apt-get` run), then runs the target. `contents: read` only, no secrets. The caller keeps the workflow name (the status the merge gate lists), the triggers with their path filters and the concurrency group; its job name is what the status shows.

```yaml
name: Control smoke

on:
  push:
    branches: [main]
    paths: [frontend/verify/**, waypoint/verify.py, tools/control, poetry.lock, frontend/package-lock.json, .github/workflows/control-smoke.yml]
  pull_request:
    branches: [main]
    paths: [frontend/verify/**, waypoint/verify.py, tools/control, poetry.lock, frontend/package-lock.json, .github/workflows/control-smoke.yml]
  workflow_dispatch:

permissions: {}

concurrency:
  group: control-smoke-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  smoke:
    name: Control smoke
    permissions:
      contents: read
    uses: AnthonyPluth/fleet/.github/workflows/verify.yml@<commit>   # vX.Y.Z
    with:
      make-target: control-smoke
      timeout-minutes: 20
      runs-on: ${{ vars.RUNS_ON != '' && github.actor != 'dependabot[bot]' && (!github.event.pull_request || github.event.pull_request.head.repo.full_name == github.repository && github.event.pull_request.user.login != 'dependabot[bot]') && vars.RUNS_ON || '"ubuntu-latest"' }}
```

The setup steps are fleet's own actions, [`.github/actions/`](../.github/actions), which the workflow names as `$/.github/actions/<name>`: GitHub reads them from fleet at the commit the caller pins, so an app copies and pins nothing for them. A self-hosted runner needs version 2.336.0 or newer, the first that knows `$/` (GitHub's own runners do), so check its version where `runs-on` can name one, as Waypoint's `vars.RUNS_ON` does.

Runway's "Verify flows" passes `make-target: verify` and `poetry-install-args: --only main`, and keeps its own paths.

Darkroom's "Control smoke" keeps its own paths and runs on GitHub's runner (the default `runs-on`); its demo seed reads photos with exiftool and libheif, so it passes them as `apt-packages`, and its Node version is in `frontend/.nvmrc`:

```yaml
jobs:
  smoke:
    name: Control smoke
    permissions:
      contents: read
    uses: AnthonyPluth/fleet/.github/workflows/verify.yml@<commit>   # vX.Y.Z
    with:
      make-target: control-smoke
      timeout-minutes: 20
      node-version-file: frontend/.nvmrc
      apt-packages: libimage-exiftool-perl libheif1
```

| Input | Default | What |
| --- | --- | --- |
| `make-target` | required | The `make` target to run |
| `working-directory` | `.` | Where `make` and `poetry install` run (the self-test's fixture tree) |
| `needs-faketime` | `true` | Install libfaketime first |
| `apt-packages` | none | Other Debian package names to install with libfaketime, in the same `apt-get update` and `install`, separated by single spaces (`libimage-exiftool-perl libheif1`); each must match `^[a-z0-9]([a-z0-9.+-]*[a-z0-9.+])?$` (no trailing `-`, which `apt-get install` reads as remove that package), and any other value (an option, a path, a shell character, a doubled space, a trailing `-`) fails the job before `apt-get` runs. After `apt-get update`, each name must also be exactly a package apt knows (`apt-cache pkgnames`; a virtual package doesn't count), because `apt-get install` reads an unknown name holding `.` or `+` as a regular expression (`python3.` would install every `python3…` package); one that isn't fails the job before the install. The value reaches the script only through the environment |
| `timeout-minutes` | 15 | The job's limit |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON |
| `python-version` | `3.14` | The Python to set up; `""` sets up none |
| `poetry-version` | `2.5.1` | The Poetry to install |
| `poetry-install-args` | none | Extra arguments for `poetry install` (`--only main`) |
| `node-dir` | `frontend` | The npm project to `npm ci` in; `""` sets up no Node |
| `node-version-file` | `.nvmrc` | Where the Node version is read from |
| `browser` | `chromium` | The Playwright browser to install, with its system dependencies; `""` installs none |
| `fleet-ref` | the workflow's own commit | Kept for the convention (fleet's self-test only); nothing reads it |

## Docs

`.github/workflows/docs.yml` (`workflow_call`) builds the documentation site with one `make` target of the app (`make docs-build` by default: it installs `docs/`'s packages and builds the site, which also checks the links between pages), fails when `site-path` holds no `index.html`, and on a push or a manual run on `main` uploads it and publishes it to GitHub Pages. A pull request only builds. The build job has `contents: read` only; the deploy job, which runs none of the app's code, alone has `pages: write` and `id-token: write`, in the `github-pages` environment. No secrets. The caller keeps the workflow name "Docs" (the merge gate lists it), the triggers with their path filters and the concurrency group, and grants all three permissions to the calling job (a called workflow can't be given more than its caller has; on a pull request the deploy job is skipped). The repository needs Settings, Pages, Build and deployment, Source: "GitHub Actions", once.

```yaml
name: Docs

on:
  push:
    branches: [main]
    paths: [docs/**, .github/workflows/docs.yml]
  pull_request:
    branches: [main]
    paths: [docs/**, .github/workflows/docs.yml]
  workflow_dispatch:

permissions: {}

concurrency:
  group: docs-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  docs:
    permissions:
      contents: read
      pages: write
      id-token: write
    uses: AnthonyPluth/fleet/.github/workflows/docs.yml@<commit>   # vX.Y.Z
```

That is Runway's caller as it is: the defaults are its build. Waypoint keeps its own paths (`demo/**`, `frontend/**`, the fonts and the logo), passes its `vars.RUNS_ON` expression as `runs-on`, and moves its demo steps into a Makefile target (`make docs-site`: `npm run build:demo` in `frontend/`, `node demo/verify.mjs`, `make docs-build`, then the copy of `frontend/demo-dist/` into `docs/dist/demo/`, in that order, since the site build empties `docs/dist`):

```yaml
    with:
      make-target: docs-site
      npm-lockfiles: |
        docs/package-lock.json
        frontend/package-lock.json
      browser: chromium
      runs-on: ${{ vars.RUNS_ON != '' && github.actor != 'dependabot[bot]' && (!github.event.pull_request || github.event.pull_request.head.repo.full_name == github.repository && github.event.pull_request.user.login != 'dependabot[bot]') && vars.RUNS_ON || '"ubuntu-latest"' }}
```

Each app deletes its `build` and `deploy` jobs (the checkout, its `setup-node-app` steps, the build and demo steps, `upload-pages-artifact` and `deploy-pages`); `.github/actions/setup-node-app` stays while other workflows use it. The statuses become `docs / build` and `docs / deploy`; the merge gate counts the "Docs" workflow, whose name is unchanged.

| Input | Default | What |
| --- | --- | --- |
| `make-target` | `docs-build` | The `make` target that builds the site |
| `working-directory` | `.` | Where `make` runs (the self-test's fixture tree) |
| `site-path` | `docs/dist` | The built site, relative to the repository: checked for `index.html`, and published |
| `node-version-file` | `.nvmrc` | Where the Node version is read from |
| `npm-lockfiles` | `docs/package-lock.json` | The lockfiles npm's cache is keyed on, one per line |
| `browser` | none | A Playwright browser to install with its system dependencies before the target (`chromium`) |
| `browser-dir` | `frontend` | The npm project the browser is installed from, after `npm ci` there |
| `timeout-minutes` | 10 | Each job's limit |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON, for both jobs |
| `fleet-ref` | the workflow's own commit | Kept for the convention (fleet's self-test only); nothing of fleet's runs here |

## Screenshot diff

`.github/workflows/screenshot-diff.yml` (`workflow_call`) reports which pixels of the committed screenshots a pull request changed: a self-contained `report.html` and `summary.json` as artifacts, and one sticky comment (the link, a line of counts and a note) found again by its marker. It is informational, never a verdict: list it in the merge gate's `ignored-workflows`. The tool (`fleet screenshot-diff`, `fleet_tools/screenshot_diff.py`) is installed from fleet's checkout at the pinned ref with its Pillow extra and run with `python -I`, so the pull request's files can't change it; the images are the only pull request content it reads. It stays on `pull_request` (a fork's read-only token skips the comment and keeps the artifact). The caller runs it on every pull request, not only ones that touch the screenshots, so a push that reverts a change updates the comment.

```yaml
name: Screenshot diff

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions: {}

concurrency:
  group: screenshot-diff-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  diff:
    permissions:
      contents: read
      pull-requests: write
    uses: AnthonyPluth/fleet/.github/workflows/screenshot-diff.yml@<commit>   # vX.Y.Z
    with:
      dir: screenshots/
```

| Input | Default | What |
| --- | --- | --- |
| `dir` | `screenshots/` | Where the committed screenshots live (`docs/src/assets/screenshots/` for Waypoint) |
| `comment-marker` | `<!-- screenshot-diff -->` | The hidden first line the comment is found again by |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON |
| `dry-run` | `false` | Print the comment to the log instead of posting it |
| `fixture` | none | Two PNG directories to compare in a made-up repository (fleet's self-test only) |
| `fleet-ref` | the workflow's own commit | Where to install the tool from (fleet's self-test only) |

Locally: `python3 -m fleet_tools.cli screenshot-diff --base origin/main --head HEAD --dir screenshots/ --repo /path/to/app --dry-run`, with Pillow installed (`pip install "fleet[images]"` from a checkout of fleet).

## Cancel runs on close

`.github/workflows/cancel-on-close.yml` (`workflow_call`) stops a closed pull request's runs that are still going by joining their concurrency groups, one matrix job per group, with `cancel-in-progress`. The groups are built from the pull request's number, never from `github.ref` (on a merged pull request's closed event that is `main`'s). No permission is needed. The caller keeps the trigger.

```yaml
name: Cancel runs on close

on:
  pull_request:
    types: [closed]

permissions: {}

jobs:
  cancel:
    uses: AnthonyPluth/fleet/.github/workflows/cancel-on-close.yml@<commit>   # vX.Y.Z
    with:
      groups: '["docker-image-refs/pull/{0}/merge", "security-refs/pull/{0}/merge", "verify-{0}"]'
```

| Input | Default | What |
| --- | --- | --- |
| `groups` | required | A JSON array of group patterns; `{0}` is the pull request's number, and a pattern without it is a prefix the number is appended to |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON |
| `fleet-ref` | the workflow's own commit | Kept for the convention (fleet's self-test only) |

## App checks

`.github/workflows/app-ci.yml` (`workflow_call`) runs an app's own checks on every pull request and push: its Python tests on SQLite, on Postgres or on both, split over runners, with the proof that every test ran once and the coverage floor; pip-audit, ruff, mypy and import-linter; its generated files; its own Semgrep rules; and, for a web app in `frontend/`, its type check, lint and build, and its Vitest tests, split over runners too, with their coverage thresholds. It replaces the jobs an app writes out for these. The caller keeps the workflow name (what the merge gate lists), the triggers and the concurrency group, and calls it once per run. No app calls it yet.

Waypoint's, in its "Docker image" workflow, beside the [image's two calls](#docker-image):

```yaml
jobs:
  ci:
    permissions:
      contents: read
      pull-requests: read      # the pull request's list of changed files
    uses: AnthonyPluth/fleet/.github/workflows/app-ci.yml@<commit>   # vX.Y.Z
    with:
      python-version: "3.14"
      postgres: "16"
      postgres-shards: 6
      coverage-from: postgres
      web-shards: 3
      codecov: true
      timings: ${{ inputs.timings || false }}
      runs-on: ${{ vars.RUNS_ON != '' && github.actor != 'dependabot[bot]' && (!github.event.pull_request || github.event.pull_request.head.repo.full_name == github.repository && github.event.pull_request.user.login != 'dependabot[bot]') && vars.RUNS_ON || '"ubuntu-latest"' }}
    secrets:
      CODECOV_TOKEN: ${{ secrets.CODECOV_TOKEN }}

  # build: the image's first call, as in "Docker image".

  publish:
    needs: [ci, build]
    if: ${{ !cancelled() && needs.ci.outputs.ok == 'true' && needs.build.result == 'success' && needs.build.outputs.skip != 'true' }}
    permissions:
      contents: write
      packages: write
    uses: AnthonyPluth/fleet/.github/workflows/docker.yml@<commit>   # vX.Y.Z
    with:
      image: waypoint
      publish: true
      version: ${{ needs.build.outputs.version }}
      new: ${{ needs.build.outputs.new }}
      newest: ${{ needs.build.outputs.newest }}
```

**Publish on `ok`, and on nothing else of the call's.** It is `"true"` only when the job that decides what runs said so and each job it named passed. A job that was skipped, or whose runner died, doesn't fail a call by itself, and `ok` is then `"false"` or empty.

| Job | Runs | Does |
| --- | --- | --- |
| `changes` | always | Checks the inputs, then decides which of the jobs below the change needs ([What a change runs](#what-a-change-runs)). A push, or a base without `[tool.fleet.ci]`, runs them all |
| `lint` | backend | pip-audit, ruff, mypy and import-linter, each even after another failed |
| `sqlite`, `postgres` | backend, one runner per shard | One shard of the tests ([Sharded tests](#sharded-tests)), class by class, on as many processes as the runner has CPUs (4 to 16), with `TMPDIR` in memory. `postgres` starts a throwaway server for each shard. A shard has 30 minutes |
| `coverage` | after both, when they passed | Proves for each database that its shards found the same tests and between them chose each exactly once, then combines the coverage, writes the report to the run's summary and holds it to the floors |
| `web` | web app | The npm scripts `check`, `lint` and `build`, each even after another failed. On a change that needs only the tests it can affect ([`web-affected-tests`](#what-a-change-runs)) those run here too, without coverage, and the next two jobs don't |
| `web-test` | web app, when all its tests run, one runner per shard | One shard of the Vitest tests, measuring coverage and holding it to nothing. A shard has 20 minutes |
| `web-coverage` | after them, when they passed | Merges the shards' reports, which must all be there, and holds the coverage to the thresholds in the app's Vitest settings |
| `codecov` | with `codecov`, after the tests, passed or not | Uploads the coverage and the test results, flagged `backend`, and the web app's, flagged `frontend`, when all its tests ran. It can't fail the run and stops after 5 minutes; `ok` doesn't wait for it, but a caller's next job does, as it waits for the whole call |
| `generated` | always | `make feature-map-check`, `make api-contract-check` and `fleet no-comments`, each even after another failed |
| `docs-tests` | a documentation-only change, with `docs-tests` in `[tool.fleet.ci]` | The test modules that read documentation, without a Postgres |
| `semgrep-rules` | with `semgrep-rules`, always | The app's own `.semgrep/*.yml` over those paths, their examples first; any finding fails it |
| `result` | always | Sets `ok`, and fails naming each job that should have passed and didn't |

| Input | Default | What |
| --- | --- | --- |
| `python-version` | required | The Python the app's image runs, in quotes |
| `sqlite-shards`, `postgres-shards` | `0` | How many runners each database's tests are split over; 0 runs no such job |
| `postgres` | none | The tag of the official Postgres image, required with `postgres-shards` and refused without. It comes through Google's mirror of Docker Hub, whose own limit on anonymous pulls GitHub's runners run into |
| `postgres-options` | none | Server settings, one `name=value` per line, each matching `^[a-z_]+=[A-Za-z0-9._-]+$`. They win over the workflow's own: `fsync`, `synchronous_commit` and `full_page_writes` off, `shared_buffers` 512MB, and `max_connections` for the number of test processes |
| `database-url-variable` | `DATABASE_URL` | Where the tests find the server: `postgresql://fleet:fleet@127.0.0.1:<port>/fleet`, whose role is a superuser and may create databases |
| `coverage-from` | none | `sqlite` or `postgres`; none measures no coverage |
| `coverage-floor` | `true` | Hold that coverage to `[tool.fleet.coverage]`. Without the table the job fails, so an app that has no floor yet passes `false` |
| `split-classes-from` | `0` | Split a class of this many tests or more over the shards; 0 splits none |
| `test-weights` | `tools/test_weights.json` | The seconds per class the shards are balanced on. An app without the file needs nothing |
| `apt-packages` | none | Debian packages the tests need, as [`verify.yml`](#verify-control-smoke-verify-flows) takes them, without the ones apt only recommends |
| `audit-ignore` | none | Accepted pip-audit findings, one `<id> <package> <version>` per line. Each holds only while `poetry.lock` has that version; after that the job says to remove the line, and the finding fails it again if it is still there |
| `semgrep-rules` | none | Paths, on one line with spaces between them, for the `semgrep-rules` job. For an app whose "Security scans" doesn't fail on a finding, or that wants its own rules held on every change |
| `web-shards` | `0` | How many runners the Vitest tests are split over, at most as many as there are test files; 0 runs no job for the web app |
| `node-version-file` | `.nvmrc` | The file naming the web jobs' Node version, relative to the app |
| `web-browser` | none | `chromium`, `firefox` or `webkit`, for Vitest tests that drive a browser: Playwright's, at the version in the web app's lockfile, installed only in a job that runs tests. Refused without `web-shards` |
| `codecov` | `false` | Run the `codecov` job. Needs `coverage-from` or `web-shards`, and the secret `CODECOV_TOKEN` |
| `timings` | `false` | For a manual run: measure each test's time instead of the coverage, print the slowest, and keep a new weights file as the artifact `test-weights` (from the Postgres shards where there are any) |
| `working-directory` | `.` | The app's root within its checkout (fleet's self-test passes its fixture). The paths in `[tool.fleet.ci]` stay relative to the repository |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON. One of your own needs Docker, `gh`, `pipx`, Python 3.11 or newer, and runner version 2.336.0 or newer |
| `fleet-ref` | the workflow's own commit | The fleet ref to run the tools from (fleet's self-test only) |

A wrong input fails `changes` within seconds, and the message names it; only a wrong `apt-packages` waits for the jobs that install them.

What the other two pass:

| | Runway | Darkroom |
| --- | --- | --- |
| Databases | `sqlite-shards: 1`, `postgres: "16"`, `postgres-shards: 3` | `sqlite-shards: 4`, `postgres: "17"`, `postgres-shards: 6`, `split-classes-from: 50`, `database-url-variable: TEST_DATABASE_URL` and its server settings as `postgres-options` |
| Coverage | `coverage-from: sqlite`, `coverage-floor: false`, `codecov: true` | `coverage-from: sqlite` |
| Web app | `web-shards: 1` | `web-shards: 1`, `web-browser: chromium`, `node-version-file: frontend/.nvmrc` |
| The rest | `audit-ignore` | `audit-ignore`, `apt-packages`, `semgrep-rules: darkroom darkroom_browser darkroom_init run.py with_secrets.py` |

**What the app needs:**

- In Poetry's environment: ruff, mypy, import-linter, pip-audit, unittest-parallel and coverage, with their settings in `pyproject.toml`. Set coverage's `relative_files = true`, so that Codecov can match the files.
- The `make` targets `feature-map-check` and `api-contract-check`.
- For the web app, a `package-lock.json` in `frontend/`, the npm scripts `check` (the type check alone), `lint` and `build`, and Vitest with its coverage provider. Thresholds for the whole app (`statements`, `lines`, `functions`, `branches`) are held over the merged reports; one for a single file or pattern is held by each shard too, which fails when that file's tests are in another, so an app with such a threshold passes `web-shards: 1`. With `codecov`, the coverage reporters include `lcovonly`.
- Nothing secret in the build. It runs the pull request's code, so it gets no `CODECOV_TOKEN`, and a Vite plugin that sends the bundle's sizes to Codecov, as Runway's and Waypoint's do in their own jobs, sends nothing from here.
- Tests in `tests/` that don't rely on where the checkout is: the app is in `app/` of the workspace, with fleet in `.fleet/` beside it, so no linter or test of the app's meets fleet's files.

## Docker image

`.github/workflows/docker.yml` (`workflow_call`) is the image pipeline: it builds the app's image for Intel/AMD and ARM, or the one `platforms` names, with the next version baked in (`VERSION` build argument), checks it starts (`/healthz`), publishes it to the GitHub Container Registry as `ghcr.io/<owner>/<image>` with `:1.2.3` and `:v1.2.3` (and, on main's newest commit, `:latest`, `:1.2` and `:1`), tags the release, publishes a GitHub Release titled with the repository's name ("Runway v1.2.3"), and deletes the package's untagged leftovers. The version is `fleet next-version` from fleet at the workflow's pinned ref, so the shim, `uv` and `.fleet/version` take no part. Every build also gets the commit as the `COMMIT` build argument, on a pull request too, where there is no `VERSION`: an image that shows its commit declares `ARG COMMIT`, and one that doesn't declare it comes out the same. It replaces the app's `build`, `publish` and `cleanup` jobs. The app keeps everything else in its `docker.yml`: the triggers, the name "Docker image" (which the merge gate lists), the concurrency group `docker-image-${{ github.ref }}` (which cancel-on-close and tidy-releases join; the called workflow has none of its own), `changes`, `test`, `web`, `feature-map` and `fleet-checks`, which differ per app.

The caller calls it twice, so the image still builds while the tests run and is published only once they pass: once for the build (`publish: false`, the default) and once for the publish (`publish: true`), which `needs:` the app's test jobs and the build and passes the build's outputs back in. Both calls grant `contents: write` (the tag and the release) and `packages: write` (the push, and the cleanup job's deletions): GitHub checks every job of a called workflow against the calling job's permissions before the run starts, even the jobs the inputs skip, so a call that grants less fails to start. The grant is a ceiling: the workflow's own jobs still take only what each needs, the build `contents: read` and nothing else, the cleanup `packages: write` alone. No secrets: the workflow's own token. The publish runs only on `main`, and never for a `pull_request` or `pull_request_target` event, whatever the caller's condition says; on a pull request the build doesn't work out a version, and builds and start-checks the image only if the caller calls it there (Runway and Waypoint don't). Runway's jobs, after the app's own:

```yaml
jobs:
  # changes, test, feature-map, fleet-checks and web: the app's own, unchanged.

  build:
    if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'
    permissions:
      contents: write          # the ceiling every job of the called workflow is checked against; the build job takes contents: read
      packages: write
    uses: AnthonyPluth/fleet/.github/workflows/docker.yml@<commit>   # vX.Y.Z
    with:
      image: runway
      smoke-env: |
        RUNWAY_ALLOW_NO_AUTH=1
        RUNWAY_NO_SYNC=1

  publish:
    needs: [test, web, build]
    if: needs.build.outputs.skip != 'true'
    permissions:
      contents: write
      packages: write
    uses: AnthonyPluth/fleet/.github/workflows/docker.yml@<commit>   # vX.Y.Z
    with:
      image: runway
      publish: true
      version: ${{ needs.build.outputs.version }}
      new: ${{ needs.build.outputs.new }}
      newest: ${{ needs.build.outputs.newest }}
```

Waypoint passes `image: waypoint`, `smoke-env: WAYPOINT_ALLOW_NO_AUTH=1` and, on both calls, its runner as `"runs-on": ${{ vars.RUNS_ON != '' && ... || '"ubuntu-latest"' }}` (the expression its `fleet-checks` job passes, the key quoted for the same reason). An app that needs a database to start (Waypoint requires PostgreSQL) adds `smoke-postgres: postgres:16` and puts `DATABASE_URL=postgresql://smoke:smoke@smoke-db:5432/smoke` in `smoke-env`; fleet doesn't know the app's variable names, and the credentials are throwaway ones for a database that lives only for the start check. Fleet doesn't require image references to be digest-pinned (the apps' own images are tags), so `postgres:16@sha256:<digest>` is accepted for a caller that wants the pin.

A second image (`second-image`, with its own `second-dockerfile`, built from the same `context`) goes through the same jobs as the first, at the same version and under one release: the build builds it for this runner and for each of the `platforms` into a build cache of its own (scope: its name; the first image's cache stays where it was), the publish pushes it with the same tags before the release is tagged, so a failed push never leaves a release with one of its images missing, and the cleanup deletes its package's untagged versions too. Pass `second-image` and `second-dockerfile` on both calls, like `image`. A publish that failed part way, for example after the first image's push, is fixed by re-running the workflow, which pushes both images again with the same tags before the release; until then the first image's floating tags (`:latest`, `:1.2`, `:1`) point at the new version and the second image's still at the previous one. With `second-smoke-command`, the build checks it by running that command as its entrypoint (one argument per line, so no line reaches `docker run` as an option) in a container with every capability dropped and no new privileges, under `second-smoke-seccomp` and with `second-smoke-shm-size` if given; the command must exit 0. Without it, the second image is built but not started. With `compose-file`, the build also runs `docker compose config --quiet` on the Compose file, with `compose-env`'s variables added to the job's environment (which it keeps; Compose also reads a `.env` beside the file), so the build fails if the file doesn't parse or a required variable (`${VAR:?}`) is unset; an unset plain `${VAR}` only warns. Calling the workflow once per image doesn't do the same: each publish call tags the release after its own push only, so a release can exist before the other image is pushed (and the other call then fails to create it again), the second image's start check would ask it `/healthz`, and the two builds would overwrite each other's cache. No app passes a second image now: the inputs came in for Darkroom's browser image (#109), and Darkroom has since gone to one container (Darkroom #327), which it builds and checks in its own `docker.yml`, without this workflow. An app with a second image (a worker, say) that builds and checks pull requests too (its build call has no `if:`), and whose tests run in its `ci.yml`, calls it this way:

```yaml
jobs:
  build:
    permissions:
      contents: write          # the ceiling every job of the called workflow is checked against; the build job takes contents: read
      packages: write
    uses: AnthonyPluth/fleet/.github/workflows/docker.yml@<commit>   # vX.Y.Z
    with:
      image: app
      smoke-port: 8000
      second-image: app-worker
      second-dockerfile: Dockerfile.worker
      second-smoke-command: |
        bash
        /app/smoke.sh
      second-smoke-seccomp: deploy/worker/seccomp.json
      second-smoke-shm-size: 1g
      compose-file: docker-compose.yml
      compose-env: DATA_DIR=/tmp/data

  publish:
    needs: [build]
    if: github.event_name != 'pull_request' && needs.build.outputs.skip != 'true'
    permissions:
      contents: write
      packages: write
    uses: AnthonyPluth/fleet/.github/workflows/docker.yml@<commit>   # vX.Y.Z
    with:
      image: app
      second-image: app-worker
      second-dockerfile: Dockerfile.worker
      publish: true
      version: ${{ needs.build.outputs.version }}
      new: ${{ needs.build.outputs.new }}
      newest: ${{ needs.build.outputs.newest }}
```

| Input | Default | What |
| --- | --- | --- |
| `image` | required | The image's name in the owner's registry (`runway`, `waypoint`), lowercase; also the package the cleanup tidies |
| `publish` | `false` | `false` builds and start-checks; `true` publishes, from the build's outputs |
| `version`, `new`, `newest` | none | With `publish: true`, the build's outputs of the same names, passed through; checked to be a `v1.2.3` and `true` or `false` |
| `context` | `.` | The build context (the self-test's fixture tree) |
| `dockerfile` | `Dockerfile` | The Dockerfile |
| `smoke-port` | `8765` | The port the image listens on; the start check maps it to 8765 on the runner and asks it `/healthz` |
| `smoke-env` | none | The start check's container environment, one `NAME=value` per line; not for secrets |
| `smoke-postgres` | none | A Postgres image reference (`postgres:16`, or `postgres:16@sha256:<digest>` to pin it) the start check runs for the app on a private Docker network, as host `smoke-db` with user, password and database all `smoke` (tmpfs data, fsync off; the check waits for `pg_isready`), so `smoke-env` can pass `DATABASE_URL=postgresql://smoke:smoke@smoke-db:5432/smoke`; the database and the network are removed afterwards. Only the first image's check uses it. None starts no database |
| `platforms` | `linux/amd64,linux/arm64` | What the image, and the second one, is built and published for: `linux/amd64`, `linux/arm64`, or both with a comma between them. On both calls, or the publish builds what the build didn't. Emulation is set up only for ARM, so `linux/amd64` alone needs an Intel/AMD runner |
| `second-image` | none | A second image's name (`app-worker`), lowercase and not `image`'s; built, pushed and cleaned up with the first. On both calls |
| `second-dockerfile` | none | With `second-image`, its Dockerfile (required with it). On both calls |
| `second-smoke-command` | none | With `second-image`, the command that checks it, one argument per line, run as its entrypoint with every capability dropped and no new privileges; none builds it without starting it |
| `second-smoke-seccomp` | none | With `second-smoke-command`, a seccomp profile in the repository (a `.json` path); none for Docker's default |
| `second-smoke-shm-size` | none | With `second-smoke-command`, the container's `/dev/shm` size (`1g`); none for Docker's default |
| `compose-file` | none | A Compose file the build checks with `docker compose config --quiet`: it fails if the file doesn't parse or a required variable (`${VAR:?}`) is unset |
| `compose-env` | none | With `compose-file`, variables added to the job's environment for the check, one `NAME=value` per line; not for secrets |
| `cleanup` | `true` | After publishing, delete the package's untagged versions (and the second image's) |
| `build-timeout-minutes` | `45` | The build's limit (the publish has 30 minutes and the cleanup 10) |
| `runs-on` | `"ubuntu-latest"` | The runner for every job, as JSON |
| `fleet-ref` | the workflow's own commit | Where `fleet next-version` runs from (fleet's self-test only) |

The build's outputs, `version`, `new`, `newest` and `skip`, are `fleet next-version`'s; all four are empty on a pull request.

Moving to it, Runway and Waypoint delete from their `docker.yml` the `build`, `publish` and `cleanup` jobs (about 155 lines, among them the `setup-uv` step, which only the shim needed) and add the two calls above (about 30 lines); `changes`, `test`, `web`, `feature-map` and `fleet-checks`, the triggers, the concurrency group and the header stay. What changes for them: the check runs are named `build / Build`, `publish / Publish` and `publish / Cleanup` (the merge gate counts workflows, not job names, so nothing to change there); Runway's jobs gain the timeouts Waypoint's had (45, 30 and 10 minutes); `fleet next-version` runs from the pin rather than `.fleet/version` (the two are the same release once the content sync has merged).

Darkroom still publishes with its own `docker.yml`, and [Darkroom#785](https://github.com/AnthonyPluth/Darkroom/issues/785) asks for a list of what that publishes beside what this workflow does before it moves. With `platforms: linux/amd64` on both calls:

| | Darkroom's own `publish` | This workflow |
| --- | --- | --- |
| Image | `ghcr.io/<owner>/darkroom` | The same |
| Tags | `:1.2.3` and `:v1.2.3`; on main's newest commit also `:latest`, `:1.2` and `:1` | The same |
| Labels | `org.opencontainers.image.source`, `.revision` (the commit) and `.version` | The same |
| Platforms | `linux/amd64` | The same (without `platforms`, ARM as well) |
| Release | The tag on the commit, titled "Darkroom v1.2.3", with GitHub's generated notes, after the push and only for a new version | The same: the title is the repository's name and the version |
| Build arguments | `DARKROOM_VERSION`, `DARKROOM_COMMIT` | `VERSION`, `COMMIT`, with the same values, so its Dockerfile takes these names in the pull request that moves it |
| Untagged versions | Kept | Deleted after each publish; `cleanup: false` keeps them. Tagged versions stay either way |

## iPhone app: build and tests

`.github/workflows/ios.yml` (`workflow_call`) builds an app's iPhone shell and runs its unit tests on a simulator, for Runway and Waypoint: XcodeGen writes the Xcode project from `ios/project.yml`, `xcodebuild test` builds the app and runs its scheme's tests, unsigned, on the newest iOS's highest-numbered iPhone (an `iPhone 17`, or its Pro where there is no plain one), and the built app must then hold `public/index.html`, `capacitor.config.json` (Capacitor exits the app at launch without them) and each of `bundle-files`. `contents: read` only, no secrets. The caller keeps the workflow name "iOS" (what the merge gate lists), the triggers with their path filters and the concurrency group.

```yaml
name: iOS

on:
  push:
    branches: [main]
    paths: [ios/**, "!ios/**/*.md", runway/static/ios-icon-1024.png, .github/workflows/ios.yml]
  pull_request:
    branches: [main]
    paths: [ios/**, "!ios/**/*.md", runway/static/ios-icon-1024.png, .github/workflows/ios.yml]
  workflow_dispatch:

permissions: {}

concurrency:
  group: ios-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  build:
    name: iOS build and tests
    permissions:
      contents: read
    uses: AnthonyPluth/fleet/.github/workflows/ios.yml@<commit>   # vX.Y.Z
    with:
      project: Runway
      bundle-files: |
        StoreEngine/engine.html
        StoreEngine/engine.js
        StoreEngine/importers/page.js
        StoreEngine/importers/util.js
        StoreEngine/importers/stores.js
        StoreEngine/importers/amazon.js
        StoreEngine/importers/target.js
        StoreEngine/importers/costco.js
        StoreEngine/importers/carta.js
```

That is Runway's. Waypoint's has its own icon among the paths and passes `project: Waypoint` and `npm: true`, with no `bundle-files`. The status becomes `iOS build and tests / Build and test`; the merge gate counts the "iOS" workflow, whose name is unchanged.

The runner (GitHub's `xcode-27`), the Xcode (27.2, whose iOS SDK must be 27.x) and XcodeGen (2.49.0, checked against its SHA-256) are fleet's, not inputs, so a new Xcode is one change in fleet. They are set up by [`setup-ios`](../.github/actions/setup-ios/action.yml), one of [fleet's own actions](#verify-control-smoke-verify-flows), which a workflow of fleet's that signs the app can share: its inputs are `directory` (`ios`), `npm` (`false`) and `npm-cache` (`true`), and the steps after it get `DEVELOPER_DIR`.

| Input | Default | What |
| --- | --- | --- |
| `project` | required | The Xcode project's name, which is also its scheme's and its app's: letters and digits, starting with a letter |
| `npm` | `false` | Install the npm packages of `working-directory` first (`npm ci`, with npm's cache), on Node 22 |
| `bundle-files` | none | Files the built app must hold beside the two every app must, one path inside the app per line, of letters, digits and `._@+-` between single slashes. A path that leads out of the app, or anything else, fails the job before the build |
| `working-directory` | `ios` | The iPhone app's directory, with its `project.yml` |
| `fleet-ref` | the workflow's own commit | Kept for the convention (fleet's self-test only); nothing reads it |

fleet's own "Self-test iOS" runs it on a fixture app, with `npm`, for a pull request that changes the workflow, its actions or the fixture.

GitHub doesn't always have a Mac free: a job that no runner takes in 15 minutes is cancelled with "The job was not acquired by Runner of type hosted even after multiple attempts", which fails the merge gate, as in the apps' own workflows. Nothing ran, so re-run the failed job.

## Tidy releases

`.github/workflows/tidy-releases.yml` (`workflow_call`) takes back versions that shouldn't have been released: each one's GitHub release, its tag and its image in the GitHub Container Registry, after pointing floating image tags elsewhere if asked. It never deletes the newest version, nor an image still tagged `latest` or with a floating tag it wasn't asked to move. The caller keeps the `workflow_dispatch` inputs and the concurrency group it shares with its `docker.yml` on `main`, so it waits for a release in progress (check that no Docker image run is queued on `main` first, and don't push to `main` while it waits).

```yaml
name: Tidy releases

on:
  workflow_dispatch:
    inputs:
      versions:
        description: "Versions to delete, separated by spaces (v1.0.2 v2.0.4): the release, its tag and its image"
        required: true
      retag:
        description: "Floating image tags to point elsewhere first, as tag=version (2=2.3.21 1.0=1.0.1)"
        required: false
        default: ""
      confirm:
        description: 'Type "delete" to confirm'
        required: true

permissions: {}

concurrency:
  group: docker-image-refs/heads/main
  cancel-in-progress: false

jobs:
  tidy:
    permissions:
      contents: write
      packages: write
    uses: AnthonyPluth/fleet/.github/workflows/tidy-releases.yml@<commit>   # vX.Y.Z
    with:
      image: waypoint
      versions: ${{ inputs.versions }}
      retag: ${{ inputs.retag }}
      confirm: ${{ inputs.confirm }}
```

| Input | Default | What |
| --- | --- | --- |
| `image` | required | The container image in the owner's registry (`waypoint`, `runway`) |
| `versions`, `retag`, `confirm` | | The dispatch inputs, passed through; `confirm` must be `delete` |
| `runs-on` | `"ubuntu-latest"` | The runner, as JSON |
| `fleet-ref` | the workflow's own commit | Kept for the convention (fleet's self-test only) |

Runway's preview (`preview.yml`, a live copy of its own image behind a Cloudflare quick tunnel) stays in Runway: nothing for the others to reuse yet.
