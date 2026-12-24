---
kind: fixed
---
The merge gate marks a passing draft ready for review: it left drafts nobody had converted as drafts, saying "someone converted it to draft, so it's theirs to mark ready", because it read the timeline connection's `totalCount`, which appears to count every timeline item and not only the conversions asked for. It now looks for the conversion event itself in the answer. A pull request someone did convert, one with the `keep-draft` label and one whose answer can't be read stay drafts as before. An app has nothing to change but its fleet version.
