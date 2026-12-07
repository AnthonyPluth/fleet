import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fleet_tools import gh

HELP = ("after fixes are pushed: resolve a pull request's open review threads that bots started (--all: every open "
        "thread), then comment `@codex review` once, unless --no-review or the head commit already has a Codex review, "
        "or a request made since its push; --dry-run says what it would do")

CODEX = "chatgpt-codex-connector[bot]"
REQUEST = "@codex review"
REQUESTED = re.compile(r"^\s*@codex review\b", re.IGNORECASE)
STATE = re.compile(r"<!-- codex-review-state:v1 ([^\n]*) -->")
REVIEWED_COMMIT = re.compile(r"Reviewed commit:\*\* `([0-9a-f]{7,40})`")
UNDER_WAY = frozenset({"queued", "pending", "running", "in_progress"})
MEMBERS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
CODE_SCANNING = "dynamic/github-code-scanning/"
THREADS = """query ReviewThreads($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    reviewThreads(first: 100, after: $endCursor) {
      pageInfo { hasNextPage endCursor }
      nodes { id isResolved path line comments(first: 1) { nodes { databaseId author { login __typename } } } } } } } }"""
RESOLVE = """mutation ResolveThread($thread: ID!) {
  resolveReviewThread(input: {threadId: $thread}) { thread { id isResolved } } }"""
NOT_ASKED = {
    "reviewed": "it already reviewed {sha}",
    "running": "its review of {sha} is under way",
    "requested": "a request made since {sha} was pushed is waiting",
}


@dataclass(frozen=True)
class Thread:
    comment: int
    resolved: bool
    bot: bool
    where: str
    node: str | None = None


def text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def dicts(value: Any) -> list[dict[str, Any]]:
    return [each for each in value if isinstance(each, dict)] if isinstance(value, list) else []


def place(path: Any, line: Any, comment: int) -> str:
    if not text(path):
        return f"comment {comment}"
    return f"{path}:{line}" if isinstance(line, int) else str(path)


def ccr_threads(repo: str, pr: int) -> list[Thread]:
    listed = gh.api(f"repos/{repo}/pulls/{pr}/ccr/review_threads")
    authors: dict[int, bool] = {}
    for comment in dicts(gh.api(f"repos/{repo}/pulls/{pr}/comments?per_page=100", paginate=True)):
        user = mapping(comment.get("user"))
        if isinstance(comment.get("id"), int):
            authors[comment["id"]] = gh.is_bot(user.get("login"), user.get("type"))
    threads = []
    for each in dicts(listed):
        ids = each.get("comment_ids")
        first = ids[0] if isinstance(ids, list) and ids else None
        if isinstance(first, int):
            threads.append(Thread(first, each.get("resolved") is True, authors.get(first, False),
                                  place(each.get("path"), each.get("line"), first)))
    return threads


def graphql_threads(repo: str, pr: int) -> list[Thread]:
    owner, name = repo.split("/", 1)
    found = gh.api("graphql", fields={"owner": owner, "name": name, "number": pr, "query": THREADS}, paginate=True)
    data = found.get("data") if isinstance(found, dict) else None
    repository = data.get("repository") if isinstance(data, dict) else None
    pull = repository.get("pullRequest") if isinstance(repository, dict) else None
    listed = pull.get("reviewThreads") if isinstance(pull, dict) else None
    if not isinstance(listed, dict):
        raise gh.GhError(f"GraphQL answered no review threads for #{pr}")
    threads = []
    for node in dicts(listed.get("nodes")):
        comments = mapping(node.get("comments"))
        first = next(iter(dicts(comments.get("nodes"))), {})
        author = mapping(first.get("author"))
        comment = first.get("databaseId")
        if isinstance(comment, int) and isinstance(node.get("id"), str):
            threads.append(Thread(comment, node.get("isResolved") is True,
                                  gh.is_bot(author.get("login"), author.get("__typename")),
                                  place(node.get("path"), node.get("line"), comment), node["id"]))
    return threads


def resolve_graphql(node: str) -> None:
    gh.api("graphql", fields={"thread": node, "query": RESOLVE})


def codex_state(sha: str, reviews: Any, comments: Any, runs: Any) -> str:
    for review in dicts(reviews):
        user = mapping(review.get("user"))
        if user.get("login") == CODEX and review.get("commit_id") == sha:
            return "reviewed"
    running = False
    requests: list[str] = []
    for comment in dicts(comments):
        body = text(comment.get("body"))
        user = mapping(comment.get("user"))
        if user.get("login") == CODEX:
            found = STATE.search(body)
            try:
                state = json.loads(found.group(1)) if found else None
            except ValueError:
                state = None
            review = mapping(mapping(state).get("code_review"))
            if review.get("commit_sha") == sha:
                if review.get("status") == "completed":
                    return "reviewed"
                running = running or review.get("status") in UNDER_WAY
            named = REVIEWED_COMMIT.search(body)
            if named and sha.startswith(named.group(1)):
                return "reviewed"
        elif (not gh.is_bot(user.get("login"), user.get("type")) and comment.get("author_association") in MEMBERS
              and REQUESTED.match(body)):
            requests.append(text(comment.get("created_at")))
    if running:
        return "running"
    pushes = [text(run.get("created_at")) for run in dicts(runs.get("workflow_runs") if isinstance(runs, dict) else None)
              if run.get("event") == "pull_request"
              or (run.get("event") == "dynamic" and text(run.get("path")).startswith(CODE_SCANNING))]
    pushed = min((at for at in pushes if at), default="")
    if not pushed:
        return "unknown"
    return "requested" if any(at >= pushed for at in requests if at) else "none"


def answer(repo: str, pr: int, everyone: bool, review: bool, dry_run: bool, footer: str | None) -> tuple[list[str], int]:
    found = gh.api(f"repos/{repo}/pulls/{pr}")
    head = found.get("head") if isinstance(found, dict) else None
    sha = head.get("sha") if isinstance(head, dict) else None
    if not isinstance(sha, str) or not gh.SHA.match(sha):
        raise gh.GhError(f"pull request #{pr} has no readable head commit")
    where = f"#{pr} at {sha[:7]}"
    if found.get("state") != "open":
        return [f"{where}: the pull request is {text(found.get('state')) or 'not open'}; nothing done"], 1
    through = "ccr"
    try:
        threads = ccr_threads(repo, pr)
    except gh.GhError as error:
        if error.status != 404:
            raise
        threads = graphql_threads(repo, pr)
        through = "GraphQL"
    unresolved = [each for each in threads if not each.resolved]
    chosen = [each for each in unresolved if everyone or each.bot]
    problems: list[str] = []
    done = 0
    nodes: dict[int, str] | None = None
    for each in [] if dry_run else chosen:
        try:
            if each.node is not None:
                resolve_graphql(each.node)
            else:
                try:
                    gh.api(f"repos/{repo}/pulls/{pr}/ccr/comments/{each.comment}/resolve", method="POST")
                except gh.GhError as error:
                    if error.status != 404:
                        raise
                    if nodes is None:
                        nodes = {thread.comment: thread.node for thread in graphql_threads(repo, pr) if thread.node}
                    node = nodes.get(each.comment)
                    if node is None:
                        raise gh.GhError(f"GraphQL has no thread starting with comment {each.comment}") from None
                    resolve_graphql(node)
                    through = "ccr, then GraphQL"
            done += 1
        except gh.GhError as error:
            problems.append(f"couldn't resolve {each.where}: {error}")
    scope = "" if everyone else " that bots started"
    if not chosen:
        first = f"{where}: no open review threads{scope}"
    elif dry_run:
        first = f"{where}: would resolve {len(chosen)} open review thread{'s' * (len(chosen) != 1)}{scope} ({through})"
    else:
        first = f"{where}: resolved {done} of {len(chosen)} open review thread{'s' * (len(chosen) != 1)}{scope} ({through})"
    left = len(unresolved) - len(chosen)
    if left:
        first += f"; {left} that people started left open (--all resolves them too)"
    lines = [first, codex(repo, pr, sha, review, dry_run, footer, problems)]
    return lines + (["; ".join(problems)] if problems else []), 1 if problems else 0


def codex(repo: str, pr: int, sha: str, review: bool, dry_run: bool, footer: str | None, problems: list[str]) -> str:
    if not review:
        return "Codex: not asked (--no-review)"
    try:
        state = codex_state(sha, gh.api(f"repos/{repo}/pulls/{pr}/reviews?per_page=100", paginate=True),
                            gh.api(f"repos/{repo}/issues/{pr}/comments?per_page=100", paginate=True),
                            gh.api(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100", paginate=True))
    except gh.GhError as error:
        problems.append(f"couldn't read whether Codex was asked: {error}")
        return "Codex: not asked, since its reviews and requests couldn't be read"
    if state in NOT_ASKED:
        return f"Codex: not asked: {NOT_ASKED[state].format(sha=sha[:7])}"
    if dry_run:
        return f"Codex: would comment `{REQUEST}` on #{pr} for {sha[:7]}"
    body = REQUEST + (f"\n\n{footer.strip()}" if footer and footer.strip() else "")
    try:
        posted = gh.api(f"repos/{repo}/issues/{pr}/comments", method="POST", body={"body": body})
    except gh.GhError as error:
        problems.append(f"couldn't comment `{REQUEST}`: {error}")
        return "Codex: not asked, since the comment failed"
    number = posted.get("id") if isinstance(posted, dict) else None
    return f"Codex: asked to review {sha[:7]}" + (f" (comment {number})" if number else "")


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("pr", type=int, metavar="PR_NUMBER", help="the pull request")
    parser.add_argument("--all", action="store_true", dest="everyone", help="resolve every open review thread, not "
                        "only the ones bots started")
    parser.add_argument("--no-review", action="store_false", dest="review", help="don't comment `@codex review`")
    parser.add_argument("--footer", metavar="TEXT", help="a footer for the `@codex review` comment (the caller's own "
                        "attribution), after a blank line")
    parser.add_argument("--dry-run", action="store_true", help="read everything, change nothing, and say what it would do")
    parser.add_argument("--repo", metavar="OWNER/NAME", help="the repository (default: from `git remote get-url origin`)")


def run(args: argparse.Namespace) -> int:
    try:
        repo = gh.repository(Path.cwd(), args.repo)
        lines, code = answer(repo, args.pr, args.everyone, args.review, args.dry_run, args.footer)
    except gh.GhError as error:
        print(f"fleet pr-answer: {error}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return code
