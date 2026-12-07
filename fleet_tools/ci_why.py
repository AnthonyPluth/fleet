import argparse
import re
import sys
from pathlib import Path
from typing import Any

from fleet_tools import gh, quiet

HELP = ("what is failing on a pull request's head commit (or --sha): each failed workflow job with the first error lines "
        "of its log, each failed check run and each failing commit status with its description; when nothing failed, "
        "one line saying what is still running or that all passed (gh api REST only)")

LOG_LINES = 30
SUMMARY_LINES = 10
OK = frozenset({"success", "skipped", "neutral"})
QUIET_FAILURES = frozenset({"cancelled"})
ACTIONS = "github-actions"
TIMESTAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")
STEP = re.compile(r"^##\[group\]Run ")
MARKER = re.compile(r"^##\[(?:group|endgroup|end-action)\b")
EXIT_CODE = re.compile(r"^##\[error\]Process completed with exit code \d+\.?$")


def items(found: Any, key: str) -> list[dict[str, Any]]:
    listed = found.get(key) if isinstance(found, dict) else None
    return [each for each in listed if isinstance(each, dict)] if isinstance(listed, list) else []


def text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def newest_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for each in runs:
        key = (str(each.get("workflow_id") or each.get("name")), text(each.get("event")))
        order = (text(each.get("created_at")), int(each.get("id") or 0))
        kept = newest.get(key)
        if kept is None or order > (text(kept.get("created_at")), int(kept.get("id") or 0)):
            newest[key] = each
    return sorted(newest.values(), key=lambda each: text(each.get("name")))


def log_excerpt(log: str, max_lines: int) -> list[str]:
    lines = [TIMESTAMP.sub("", line) for line in quiet.clean(log)]
    sections: list[list[str]] = []
    for line in lines:
        if STEP.match(line) or not sections:
            sections.append([])
        sections[-1].append(line)
    failing = next((section for section in sections if any("##[error]" in line for line in section)), None)
    if failing is None:
        window = lines
    else:
        last = max(index for index, line in enumerate(failing) if "##[error]" in line)
        window = failing[:last + 1]
        if STEP.match(window[0]):
            close = next((index for index, line in enumerate(window) if line.startswith("##[endgroup]")), 0)
            window = window[close + 1:] if close else window[1:]
    window = [line for line in window if not MARKER.match(line)]
    return quiet.excerpt(window, max_lines, fallback=max_lines, weak=EXIT_CODE)


def failed(conclusion: Any) -> bool:
    return isinstance(conclusion, str) and conclusion not in OK and conclusion not in QUIET_FAILURES


def failed_steps(job: dict[str, Any]) -> list[str]:
    return [text(step.get("name")) for step in items(job, "steps") if failed(step.get("conclusion"))]


def job_lines(repo: str, run: dict[str, Any], job: dict[str, Any], max_lines: int) -> list[str]:
    conclusion = text(job.get("conclusion")) or "failed"
    steps = failed_steps(job)
    where = f"; step {', '.join(repr(step) for step in steps)} failed" if steps else ""
    lines = [f"FAILED job: {text(run.get('name'))} / {text(job.get('name'))} (job {job.get('id')}): {conclusion}{where}"]
    if conclusion in QUIET_FAILURES:
        return lines
    try:
        log = gh.api(f"repos/{repo}/actions/jobs/{int(job.get('id') or 0)}/logs", raw=True)
    except gh.GhError as error:
        return [*lines, f"  (its log can't be read: {error})"]
    return [*lines, *(f"  {line}" for line in log_excerpt(log, max_lines))]


def check_lines(check: dict[str, Any], max_lines: int) -> list[str]:
    app = check.get("app")
    slug = text(app.get("slug")) if isinstance(app, dict) else ""
    lines = [f"FAILED check: {text(check.get('name'))} (check run {check.get('id')}, {slug or 'unknown app'}): "
             f"{text(check.get('conclusion'))}"]
    found = check.get("output")
    output: dict[str, Any] = found if isinstance(found, dict) else {}
    detail = [line for line in quiet.clean(text(output.get("title")) + "\n" + text(output.get("summary"))) if line.strip()]
    return [*lines, *(f"  {line}" for line in quiet.excerpt(detail, min(max_lines, SUMMARY_LINES), fallback=SUMMARY_LINES))]


def why(repo: str, sha: str, max_lines: int) -> tuple[list[str], list[str], list[str], int]:
    runs = newest_runs(items(gh.api(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100", paginate=True),
                             "workflow_runs"))
    checks = [each for each in items(gh.api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100", paginate=True),
                                     "check_runs")
              if not (isinstance(each.get("app"), dict) and each["app"].get("slug") == ACTIONS)]
    statuses = items(gh.api(f"repos/{repo}/commits/{sha}/status?per_page=100", paginate=True), "statuses")
    failing: list[str] = []
    running: list[str] = []
    names: list[str] = []
    for each in runs:
        name = text(each.get("name")) or f"run {each.get('id')}"
        done = each.get("status") == "completed"
        if not done:
            running.append(name)
        elif each.get("conclusion") in OK:
            continue
        jobs = items(gh.api(f"repos/{repo}/actions/runs/{int(each.get('id') or 0)}/jobs?per_page=100", paginate=True),
                     "jobs")
        bad = [job for job in jobs if job.get("status") == "completed" and job.get("conclusion") not in OK]
        for job in sorted(bad, key=lambda job: job.get("conclusion") in QUIET_FAILURES):
            failing += job_lines(repo, each, job, max_lines)
            names.append(f"{name} / {text(job.get('name'))}")
        if done and not bad:
            failing.append(f"FAILED workflow: {name} (run {each.get('id')}): {text(each.get('conclusion'))}, no failed job")
            names.append(name)
    for each in checks:
        if each.get("status") != "completed":
            running.append(text(each.get("name")))
        elif each.get("conclusion") not in OK:
            failing += check_lines(each, max_lines)
            names.append(text(each.get("name")))
    for each in statuses:
        state = text(each.get("state"))
        context = text(each.get("context"))
        if state == "pending":
            running.append(context)
        elif state != "success":
            description = text(each.get("description")).strip()
            failing.append(f"FAILED status: {context} ({state}){': ' + description if description else ''}")
            names.append(context)
    return failing, names, running, len(runs) + len(checks) + len(statuses)


def head_of(repo: str, pr: int) -> str:
    found = gh.api(f"repos/{repo}/pulls/{pr}")
    head = found.get("head") if isinstance(found, dict) else None
    sha = head.get("sha") if isinstance(head, dict) else None
    if not isinstance(sha, str) or not gh.SHA.match(sha):
        raise gh.GhError(f"pull request #{pr} has no readable head commit")
    return sha


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("pr", nargs="?", type=int, metavar="PR_NUMBER", help="the pull request whose head commit to read")
    parser.add_argument("--sha", help="read this commit (40 hex digits) instead of a pull request's head")
    parser.add_argument("--repo", metavar="OWNER/NAME", help="the repository (default: from `git remote get-url origin`)")
    parser.add_argument("--max-lines", type=quiet.positive, default=LOG_LINES, metavar="N",
                        help=f"print at most N lines of each failed job's log (default {LOG_LINES})")


def run(args: argparse.Namespace) -> int:
    if (args.pr is None) == (args.sha is None):
        print("fleet ci-why: give a pull request number or --sha SHA (one of them)", file=sys.stderr)
        return 2
    if args.sha is not None and not gh.SHA.match(args.sha):
        print("fleet ci-why: --sha must be a full commit hash (40 hex digits)", file=sys.stderr)
        return 2
    try:
        repo = gh.repository(Path.cwd(), args.repo)
        sha = args.sha or head_of(repo, args.pr)
        failing, names, running, seen = why(repo, sha, args.max_lines)
    except gh.GhError as error:
        print(f"fleet ci-why: {error}", file=sys.stderr)
        return 2
    where = f"{repo}@{sha[:7]}" + (f" (#{args.pr})" if args.pr is not None else "")
    still = f"still running: {', '.join(running)}" if running else ""
    if failing:
        print(f"{where}: {len(names)} failing: {', '.join(names)}" + (f"; {still}" if still else ""))
        print("\n".join(failing))
        return 1
    if running:
        print(f"{where}: nothing failed yet; {still}")
    elif seen:
        print(f"{where}: all passed ({seen} workflow runs, check runs and statuses)")
    else:
        print(f"{where}: nothing has reported on this commit yet")
    return 0
