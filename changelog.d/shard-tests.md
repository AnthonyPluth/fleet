---
kind: added
---
`fleet shard-tests` splits an app's `unittest` suite over CI's runners: `run` runs one shard through unittest-parallel, `covered` proves from what each shard found and chose that every test ran exactly once, `check` proves it before a run, `weights` writes the file of seconds per class it balances on, and `jobs` says how many test processes suit the machine. `fleet_tools.test_results.JUnitResult` and `TimingResult` are the result classes for it, in place of the copies Runway and Waypoint keep in `tests/`. Nothing calls it yet and an app has nothing to do ([Sharded tests](https://github.com/AnthonyPluth/fleet/blob/main/docs/adopting.md#sharded-tests)).
