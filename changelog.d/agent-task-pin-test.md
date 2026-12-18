---
kind: fixed
---
The `agent-task.yml` test no longer names the `claude-code-action` commit and version: it requires a full commit SHA with a `# vX.Y.Z` comment, so a Dependabot bump of the pin doesn't fail `make check` and stop the release (the bumps merged since 7.4.0 never released because of it).
