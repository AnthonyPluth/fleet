---
kind: added
---
`fleet workflows` writes four more callers, each where the app has its table: `smoke.yml` (`[tool.fleet.smoke]`: `name`, `make-target`, `paths`, `timeout-minutes`, `poetry-install-args`, `apt-packages`), `docs.yml` (`[tool.fleet.docs]`: `paths`, `make-target`, `npm-lockfiles`, `browser`), `screenshot-diff.yml` (from `dir` in `[tool.fleet.screenshots]`) and `tidy-releases.yml` (from `name` in `[tool.fleet.image]`). `[tool.fleet.ci]` takes two new keys, `python` and `node-version-file`, which these callers pass on and `fleet ci-changes` accepts. Without a `[tool.fleet.workflows]` table nothing changes. `docs/adopting.md`, "Callers with a table of their own".
