---
kind: fixed
---
fleet's own `make check` passes again on mypy 2.5.0 (#189), which reported two type errors in `fleet review-mine`'s reading of the mined issues (`fleet_tools/review_mine.py`) and so held back the release. The issue's number is now read once and checked before it is used. What `fleet review-mine` does is the same, and an app has nothing to do.
