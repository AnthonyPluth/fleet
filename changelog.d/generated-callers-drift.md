---
kind: added
---
`fleet sync` writes the workflows `fleet workflows` generates, all pinned at the version and commit it syncs to, and `fleet drift` fails when one isn't what the app's settings make it. Dependabot's bump of the pins still passes while the content is a release behind: for content at another version, `fleet drift` runs that version's own `fleet workflows --check`, taken from its tag. A setting that can't be used, or a workflow file that is neither generated nor in `own`, stops the sync before it writes anything. Without a `[tool.fleet.workflows]` table nothing changes. `sync.yml` can't push a changed workflow yet: it fails and names the files, and that release is synced by hand. `docs/adopting.md`, "Generated callers".
