---
kind: fixed
---
fleet's own `make check` passes again after two Dependabot bumps, which held back the release. mypy 2.5.0 (#189) reported two type errors in `fleet review-mine`'s reading of the mined issues (`fleet_tools/review_mine.py`): the issue's number is now read once and checked before it is used. `tests/test_sync_workflow.py` named the version of `actions/create-github-app-token` that #190 replaced: it now holds that `sync.yml`'s token step, the only one handed the App's private key, is pinned to a full commit with its version beside it, whichever version that is, so the next bump passes. What `fleet review-mine` and `sync.yml` do is the same, and an app has nothing to do.
