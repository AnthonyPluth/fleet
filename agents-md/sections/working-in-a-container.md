---
heading: Working in a container
---
- **Start the session in the repository.** The session-start hook (in `.claude/hooks/`) sets up the toolchain, Poetry's environment and the web app's packages, but only for a session whose project directory is this repository. A session started one level up has none of it: the system `python3` lacks the dependencies, and the tests fail on their imports.
- **The hook is configured, not edited.** The session-start hook is fleet's and changes only in fleet (an app's vendored copy, `.claude/hooks/fleet-session-start.sh`, fails `fleet drift` once edited); what it sets up here is in `.claude/hooks/fleet.conf`, and anything more goes in `.claude/hooks/session-start.local.sh`.
- **Run Python through `poetry run` or `make`** (`poetry run python -m unittest tests.test_x`, or a `make` target), never the bare `python3`. `make setup` installs the dependencies by hand.
- **Subagents make their own worktree** under `.claude/worktrees/` (ignored by `.gitignore`), from the session's checkout, and push from there. A session whose working directory isn't a git repository can't create one for them.
- **Skills have two homes.** fleet's skills are under `.claude/skills/fleet-*` and are changed in fleet; the app's own are under `.claude/skills/`; skills go nowhere else (`fleet checks` checks it: `skill-homes`).
