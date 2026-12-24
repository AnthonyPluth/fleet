---
kind: added
---
fleet's own sessions load fleet's skills and agents (#164): `fleet sync --self` also writes each skill of the plugin to `.claude/skills/fleet-<name>/` and its two agents to `.claude/agents/` in fleet's own tree, with a line that names the source and no version, and removes the copy of one the plugin no longer has. `fleet self-check` fails on a copy that differs from its source, a missing one and a `fleet-*` file with no source. The session-start hook and `tools/fleet` aren't copied: fleet runs its plugin's hook from `plugins/fleet/`, and its command is `poetry run fleet`. Nothing changes for an app: its vendored files are the same, and a skill without a version in its line still isn't a vendored one there. Tests: `tests/test_sync_vendor.py`, `tests/test_self_check.py`.
