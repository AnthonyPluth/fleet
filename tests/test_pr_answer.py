import json
import unittest
from typing import Any

from fake_gh import REPO, SHA, Fake

from fleet_tools import pr_answer

PULL = f"GET repos/{REPO}/pulls/7"
THREADS = f"GET repos/{REPO}/pulls/7/ccr/review_threads"
COMMENTS = f"GET repos/{REPO}/pulls/7/comments?per_page=100"
REVIEWS = f"GET repos/{REPO}/pulls/7/reviews?per_page=100"
CONVERSATION = f"GET repos/{REPO}/issues/7/comments?per_page=100"
RUNS = f"GET repos/{REPO}/actions/runs?head_sha={SHA}&per_page=100"
POST_COMMENT = f"POST repos/{REPO}/issues/7/comments"
LIST_GRAPHQL = "POST graphql ReviewThreads"
RESOLVE_GRAPHQL = "POST graphql ResolveThread"
CODEX_LOGIN = "chatgpt-codex-connector[bot]"
PUSHED = "2026-12-07T10:00:00Z"


def resolve(comment: int) -> str:
    return f"POST repos/{REPO}/pulls/7/ccr/comments/{comment}/resolve"


def user(login: str) -> dict[str, str]:
    return {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"}


def conversation(body: str, login: str = "owner", association: str = "OWNER", at: str = "2026-12-07T10:05:00Z") -> dict[str, Any]:
    return {"body": body, "user": user(login), "author_association": association, "created_at": at}


def node(thread: str, comment: int, login: str, typename: str, resolved: bool = False) -> dict[str, Any]:
    return {"id": thread, "isResolved": resolved, "path": "app/x.py", "line": 3,
            "comments": {"nodes": [{"databaseId": comment, "author": {"login": login, "__typename": typename}}]}}


def answers() -> dict[str, Any]:
    return {
        PULL: {"number": 7, "state": "open", "head": {"sha": SHA}},
        THREADS: [
            {"resolved": False, "outdated": False, "path": "app/x.py", "line": 3, "comment_ids": [501, 505]},
            {"resolved": True, "outdated": True, "path": "app/x.py", "line": None, "comment_ids": [503]},
            {"resolved": False, "outdated": False, "path": "app/y.py", "line": 8, "comment_ids": [504]},
            {"resolved": False, "outdated": True, "path": "app/z.py", "line": None, "comment_ids": [506]},
        ],
        COMMENTS: [
            {"id": 501, "user": user(CODEX_LOGIN)}, {"id": 503, "user": user(CODEX_LOGIN)},
            {"id": 504, "user": user("owner")}, {"id": 505, "user": user("owner")}, {"id": 506, "user": user("another[bot]")},
        ],
        resolve(501): {}, resolve(504): {}, resolve(506): {},
        REVIEWS: [{"user": user(CODEX_LOGIN), "commit_id": "f" * 40}],
        CONVERSATION: [conversation("@codex review", at="2026-12-07T09:00:00Z")],
        RUNS: {"workflow_runs": [{"event": "pull_request", "created_at": PUSHED}, {"event": "push", "created_at": "2026-12-07T09:59:00Z"}]},
        POST_COMMENT: {"id": 9001},
    }


class PrAnswerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = Fake(self)

    def called(self) -> list[str]:
        return [call["call"] for call in self.fake.calls()]

    def writes(self) -> list[dict[str, Any]]:
        return [call for call in self.fake.calls() if not call["call"].startswith("GET ")
                and call["call"] != LIST_GRAPHQL]

    def test_it_resolves_the_bots_threads_through_ccr_and_asks_codex_once(self) -> None:
        code, out, err = self.fake.main(answers(), "pr-answer", "7", "--repo", REPO, "--footer", "Made by an agent.")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), [
            "#7 at 0123456: resolved 2 of 2 open review threads that bots started (ccr); 1 that people started left "
            "open (--all resolves them too)",
            "Codex: asked to review 0123456 (comment 9001)",
        ])
        self.assertEqual([call["call"] for call in self.writes()], [resolve(501), resolve(506), POST_COMMENT])
        self.assertEqual(json.loads(self.writes()[-1]["input"]), {"body": "@codex review\n\nMade by an agent."})

    def test_all_resolves_every_open_thread(self) -> None:
        code, out, _ = self.fake.main(answers(), "pr-answer", "7", "--repo", REPO, "--all", "--no-review")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["#7 at 0123456: resolved 3 of 3 open review threads (ccr)",
                                            "Codex: not asked (--no-review)"])
        self.assertEqual([call["call"] for call in self.writes()], [resolve(501), resolve(504), resolve(506)])
        self.assertNotIn(REVIEWS, self.called())

    def test_a_dry_run_reads_and_changes_nothing(self) -> None:
        code, out, _ = self.fake.main(answers(), "pr-answer", "7", "--repo", REPO, "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "#7 at 0123456: would resolve 2 open review threads that bots started (ccr); 1 that people started left "
            "open (--all resolves them too)",
            "Codex: would comment `@codex review` on #7 for 0123456",
        ])
        self.assertEqual(self.writes(), [])
        self.assertIn(RUNS, self.called())

    def test_without_the_ccr_route_it_lists_and_resolves_through_graphql(self) -> None:
        given = answers()
        del given[THREADS]
        given[LIST_GRAPHQL] = {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [node("T1", 501, "chatgpt-codex-connector", "Bot"), node("T2", 504, "owner", "User"),
                      node("T3", 503, "chatgpt-codex-connector", "Bot", resolved=True)]}}}}}
        given[RESOLVE_GRAPHQL] = {"data": {"resolveReviewThread": {"thread": {"id": "T1", "isResolved": True}}}}
        code, out, err = self.fake.main(given, "pr-answer", "7", "--repo", REPO, "--no-review")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0], "#7 at 0123456: resolved 1 of 1 open review thread that bots started "
                                              "(GraphQL); 1 that people started left open (--all resolves them too)")
        writes = self.writes()
        self.assertEqual([call["call"] for call in writes], [RESOLVE_GRAPHQL])
        self.assertEqual(writes[0]["fields"]["thread"], "T1")
        listing = next(call for call in self.fake.calls() if call["call"] == LIST_GRAPHQL)
        self.assertEqual({key: listing["fields"][key] for key in ("owner", "name", "number")},
                         {"owner": "example", "name": "app", "number": "7"})
        self.assertNotIn(COMMENTS, self.called())

    def test_a_ccr_resolve_that_is_not_found_falls_back_to_graphql(self) -> None:
        given = answers()
        del given[resolve(501)]
        given[LIST_GRAPHQL] = {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "nodes": [node("T1", 501, "chatgpt-codex-connector", "Bot")]}}}}}
        given[RESOLVE_GRAPHQL] = {"data": {}}
        code, out, _ = self.fake.main(given, "pr-answer", "7", "--repo", REPO, "--no-review")
        self.assertEqual(code, 0)
        self.assertIn("resolved 2 of 2 open review threads that bots started (ccr, then GraphQL)", out)
        self.assertEqual([call["call"] for call in self.writes()], [resolve(501), RESOLVE_GRAPHQL, resolve(506)])

    def test_a_failed_resolve_is_reported_and_fails(self) -> None:
        given = answers()
        given[resolve(506)] = {"__status__": 403}
        code, out, _ = self.fake.main(given, "pr-answer", "7", "--repo", REPO, "--no-review")
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("resolved 1 of 2 open review threads", lines[0])
        self.assertTrue(lines[2].startswith("couldn't resolve app/z.py: "), lines[2])
        self.assertIn("HTTP 403", lines[2])

    def test_codex_is_not_asked_again_when_the_head_already_has_a_request_or_a_review(self) -> None:
        cases = {
            "a request made since 0123456 was pushed is waiting": [conversation("@Codex Review please", at="2026-12-07T10:01:00Z")],
            "its review of 0123456 is under way": [conversation(
                'Working on it\n<!-- codex-review-state:v1 {"code_review": {"commit_sha": "' + SHA + '", "status": "running"}} -->',
                login=CODEX_LOGIN, association="NONE")],
            "it already reviewed 0123456": [conversation("Didn't find any issues.\n**Reviewed commit:** `0123456789`",
                                                          login=CODEX_LOGIN, association="NONE")],
        }
        for said, comments in cases.items():
            with self.subTest(said=said):
                given = answers()
                given[CONVERSATION] = comments
                code, out, _ = self.fake.main(given, "pr-answer", "7", "--repo", REPO)
                self.assertEqual(code, 0)
                self.assertEqual(out.splitlines()[1], f"Codex: not asked: {said}")
                self.assertNotIn(POST_COMMENT, [call["call"] for call in self.writes()])

    def test_requests_that_do_not_count_still_get_codex_asked(self) -> None:
        for comment in (conversation("@codex review", at="2026-12-07T09:30:00Z"),
                        conversation("@codex review", login="github-actions[bot]", association="NONE"),
                        conversation("@codex review", login="passer-by", association="NONE"),
                        conversation("Thanks! @codex review later")):
            with self.subTest(comment=comment):
                given = answers()
                given[CONVERSATION] = [comment]
                code, out, _ = self.fake.main(given, "pr-answer", "7", "--repo", REPO)
                self.assertEqual(code, 0)
                self.assertEqual(out.splitlines()[1], "Codex: asked to review 0123456 (comment 9001)")

    def test_a_closed_pull_request_is_left_alone(self) -> None:
        given = answers()
        given[PULL]["state"] = "closed"
        code, out, _ = self.fake.main(given, "pr-answer", "7", "--repo", REPO)
        self.assertEqual((code, out), (1, "#7 at 0123456: the pull request is closed; nothing done\n"))
        self.assertEqual(self.called(), [PULL])


class CodexStateTest(unittest.TestCase):
    def test_a_review_of_the_head_counts_and_an_older_one_does_not(self) -> None:
        runs = {"workflow_runs": [{"event": "pull_request", "created_at": PUSHED}]}
        self.assertEqual(pr_answer.codex_state(SHA, [{"user": user(CODEX_LOGIN), "commit_id": SHA}], [], runs), "reviewed")
        self.assertEqual(pr_answer.codex_state(SHA, [{"user": user(CODEX_LOGIN), "commit_id": "f" * 40}], [], runs), "none")
        self.assertEqual(pr_answer.codex_state(SHA, [], [conversation("@codex review")], {"workflow_runs": []}), "unknown")
        completed = '<!-- codex-review-state:v1 {"code_review": {"commit_sha": "' + SHA + '", "status": "completed"}} -->'
        self.assertEqual(pr_answer.codex_state(SHA, [], [conversation(completed, login=CODEX_LOGIN)], runs), "reviewed")


if __name__ == "__main__":
    unittest.main()
