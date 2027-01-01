import argparse
import json
import os
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fleet_tools import config

HELP = ("decide which of app-ci.yml's jobs a pull request's changed files can affect, from [tool.fleet.ci], and hold that each of them "
        "passed; whatever it can't tell runs everything")

TABLE = "ci"
PATHS = ("web-only", "backend-only", "web-also", "web-tests-all", "not-docs")
SWITCHES = ("web-affected-tests", "docs-tests")
CALLERS_KEYS = ("python", "node-version-file")
KEYS = (*PATHS, *SWITCHES, *CALLERS_KEYS)
JOBS = ("generated", "semgrep-rules", "lint", "sqlite", "postgres", "coverage", "docs-tests", "web", "web-test", "web-coverage")
CHANGES = "changes"
PULL_REQUEST = "pull_request"
LISTED_AT_MOST = 3000
STATUSES = frozenset({"added", "removed", "modified", "renamed", "copied", "changed", "unchanged"})
RENAMED = "renamed"
GONE = frozenset({"removed", RENAMED})
GITHUB = ".github/"
DOCS = "docs/"
WEB = "frontend/"
WEB_SOURCE = "frontend/src/"
WEB_TEST_SETUP = "frontend/src/test/"
ALL = "all"
SHARDED = ("sqlite", "postgres", "web")
SUCCESS = "success"
SKIPPED = "skipped"
TSV_ESCAPE = re.compile(r"\\(.?)", re.DOTALL)
TSV_ESCAPED = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}
DOCS_TEST_WORDS = re.compile(r"docs|\.md\b")


class Unsure(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    web_only: tuple[str, ...]
    backend_only: tuple[str, ...]
    web_also: tuple[str, ...]
    web_tests_all: tuple[str, ...]
    not_docs: tuple[str, ...]
    web_affected_tests: bool
    docs_tests: bool


@dataclass(frozen=True)
class Change:
    status: str
    path: str
    previous: str

    @property
    def paths(self) -> tuple[str, ...]:
        return (self.path, self.previous) if self.previous else (self.path,)


@dataclass(frozen=True)
class Affected:
    backend: bool
    web: bool
    docs_tests: bool
    web_tests: str | tuple[str, ...]


EVERYTHING = Affected(backend=True, web=True, docs_tests=False, web_tests=ALL)


def under(path: str, entries: Iterable[str]) -> bool:
    return any(path.startswith(entry) if entry.endswith("/") else path == entry for entry in entries)


def documentation(path: str) -> bool:
    return path.startswith(DOCS) or ("/" not in path and path.endswith(".md"))


def paths_setting(section: dict[str, Any], key: str) -> tuple[str, ...]:
    value = section.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise config.ConfigError(f"[tool.fleet.{TABLE}] {key} must be a list of strings")
    for entry in value:
        if entry != entry.strip() or "*" in entry or {"", ".", ".."} & set(entry.removesuffix("/").split("/")):
            raise config.ConfigError(f"[tool.fleet.{TABLE}] {key}: {entry!r} can match no file; name one file, or a directory with a / at "
                                     "its end, from the repository's root (frontend/)")
    return tuple(value)


def switch_setting(section: dict[str, Any], key: str) -> bool:
    value = section.get(key, False)
    if not isinstance(value, bool):
        raise config.ConfigError(f"[tool.fleet.{TABLE}] {key} must be true or false")
    return value


def settings(conf: config.Config) -> Settings:
    section = conf.section(TABLE)
    unknown = sorted(set(section) - {*KEYS})
    if unknown:
        raise config.ConfigError(f"[tool.fleet.{TABLE}] has unknown key(s) {', '.join(map(repr, unknown))}; it takes {', '.join(KEYS)}")
    not_docs = paths_setting(section, "not-docs")
    for entry in not_docs:
        if not documentation(entry):
            raise config.ConfigError(f"[tool.fleet.{TABLE}] not-docs: {entry!r} isn't documentation to begin with, which is {DOCS} and the "
                                     "top-level .md files")
    return Settings(web_only=paths_setting(section, "web-only"), backend_only=paths_setting(section, "backend-only"),
                    web_also=paths_setting(section, "web-also"), web_tests_all=paths_setting(section, "web-tests-all"), not_docs=not_docs,
                    web_affected_tests=switch_setting(section, "web-affected-tests"), docs_tests=switch_setting(section, "docs-tests"))


def load(root: Path) -> config.Config | None:
    try:
        return config.load(root)
    except (config.ConfigError, OSError):
        return None


def same(one: config.Config, other: config.Config) -> bool:
    first, second = (json.dumps(conf.table, sort_keys=True, default=repr) for conf in (one, other))
    return first == second


def agreed(base: config.Config | None, head: config.Config | None) -> Settings:
    if base is None or not base.has(TABLE):
        raise Unsure(f"the base has no [tool.fleet.{TABLE}] to read")
    if head is None or not same(base, head):
        raise Unsure("[tool.fleet] isn't the same in the base and in the change")
    return settings(base)


def unescaped(cell: str) -> str:
    def character(found: re.Match[str]) -> str:
        if found[1] not in TSV_ESCAPED:
            raise Unsure("the list of changed files has an escape jq's @tsv doesn't write")
        return TSV_ESCAPED[found[1]]

    return TSV_ESCAPE.sub(character, cell)


def changed(file: Path) -> list[Change]:
    try:
        text = file.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Unsure("the list of changed files can't be read") from None
    changes = []
    for line in filter(None, text.split("\n")):
        cells = [unescaped(cell) for cell in line.split("\t")]
        if len(cells) != 3 or cells[0] not in STATUSES or not cells[1] or (cells[0] == RENAMED and not cells[2]):
            raise Unsure("the list of changed files has a line that isn't a status, a path and the previous path")
        changes.append(Change(*cells))
    paths = [path for change in changes for path in change.paths]
    if not paths:
        raise Unsure("the list of changed files is empty")
    if len(paths) >= LISTED_AT_MOST:
        raise Unsure(f"GitHub lists at most {LISTED_AT_MOST} files, and this change has as many or more")
    if under_github := [path for path in paths if path.startswith(GITHUB)]:
        raise Unsure(f"{len(under_github)} of the changed files are under {GITHUB}")
    return changes


def affected(changes: Sequence[Change], chosen: Settings) -> Affected:
    paths = [path for change in changes for path in change.paths]
    runs_every_test = (*chosen.web_tests_all, WEB_TEST_SETUP)

    def is_docs(path: str) -> bool:
        return documentation(path) and not under(path, chosen.not_docs)

    def spares_the_backend(path: str) -> bool:
        return is_docs(path) or (under(path, chosen.web_only) and not under(path, chosen.backend_only))

    def spares_the_web(path: str) -> bool:
        return is_docs(path) or (under(path, chosen.backend_only) and not under(path, chosen.web_only))

    def reaches_every_test(path: str) -> bool:
        return under(path, runs_every_test) or not (path.startswith(WEB_SOURCE) or spares_the_web(path))

    web = any(not spares_the_web(path) or under(path, (*chosen.web_also, *runs_every_test)) for path in paths)
    web_tests: str | tuple[str, ...] = ()
    if web and (not chosen.web_affected_tests or any(map(reaches_every_test, paths))
                or any(change.status in GONE and under(path, (WEB,)) for change in changes for path in change.paths)):
        web_tests = ALL
    elif web:
        web_tests = tuple(dict.fromkeys(path.removeprefix(WEB) for path in paths if path.startswith(WEB_SOURCE)))
    return Affected(backend=not all(map(spares_the_backend, paths)), web=web, docs_tests=chosen.docs_tests and all(map(is_docs, paths)),
                    web_tests=web_tests)


def wanted(part: Affected, shards: dict[str, int], semgrep_rules: bool) -> list[str]:
    sqlite, postgres = part.backend and shards["sqlite"] > 0, part.backend and shards["postgres"] > 0
    web = part.web and shards["web"] > 0
    runs = {
        "generated": True,
        "semgrep-rules": semgrep_rules,
        "lint": part.backend,
        "sqlite": sqlite,
        "postgres": postgres,
        "coverage": sqlite or postgres,
        "docs-tests": part.docs_tests,
        "web": web,
        "web-test": web and part.web_tests == ALL,
        "web-coverage": web and part.web_tests == ALL,
    }
    return [name for name in JOBS if runs[name]]


def docs_tests(root: Path) -> list[str]:
    return [".".join(path.relative_to(root).with_suffix("").parts) for path in sorted((root / "tests").rglob("test_*.py"))
            if DOCS_TEST_WORDS.search(path.read_text(encoding="utf-8", errors="ignore"))]


def names(value: object) -> list[str]:
    try:
        found = json.loads(value) if isinstance(value, str) else None
    except ValueError:
        return []
    return found if isinstance(found, list) and all(isinstance(name, str) for name in found) else []


def verdict(needs: str) -> list[str]:
    try:
        jobs = json.loads(needs)
    except ValueError:
        jobs = None
    if not isinstance(jobs, dict) or not all(isinstance(job, dict) for job in jobs.values()):
        return ["NEEDS isn't the JSON of the workflow's `needs`"]
    results = {name: job.get("result") or "no result" for name, job in jobs.items() if name != CHANGES}
    changes = jobs.get(CHANGES, {})
    outputs = changes.get("outputs")
    needed = names(outputs.get("jobs")) if isinstance(outputs, dict) else []
    problems = []
    if changes.get("result") != SUCCESS:
        problems.append(f"{CHANGES}: {changes.get('result') or 'no result'}, so nothing says which jobs had to pass")
    elif not needed:
        problems.append(f"{CHANGES}: its `jobs` output names no job, so nothing says which jobs had to pass")
    problems += [f"{name}: had to run, and the result doesn't wait for it" for name in needed if name not in results]
    for name, result in results.items():
        if name in needed and result != SUCCESS:
            problems.append(f"{name}: {result}, and this change needs it")
        elif name not in needed and result not in (SUCCESS, SKIPPED):
            problems.append(f"{name}: {result}")
    return problems


def write_outputs(outputs: dict[str, object]) -> None:
    lines = "".join(f"{name}={json.dumps(value)}\n" for name, value in outputs.items())
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as file:
            file.write(lines)
    else:
        sys.stdout.write(lines)


def complain(problem: str) -> None:
    print(f"::error::{problem}" if "GITHUB_ACTIONS" in os.environ else f"fleet ci-changes: {problem}", file=sys.stderr)


def shard_count(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise argparse.ArgumentTypeError(f"{value!r} isn't a number of shards (0 for none)")
    return int(value)


def configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", metavar="<action>", required=True)
    decide = actions.add_parser("decide", help="which jobs the change can affect, as `jobs`, `web-tests` and the shard numbers",
                                description="append to $GITHUB_OUTPUT (else print), each as one line of JSON: `jobs`, the jobs that must run; "
                                            "`web-tests`, \"all\" or the changed paths under frontend/src/, as seen from frontend/; and `sqlite`, "
                                            "`postgres` and `web`, each kind's shard numbers")
    decide.add_argument("--event", required=True, metavar="NAME", help="the run's event: any but pull_request runs everything")
    decide.add_argument("--files", required=True, type=Path, metavar="FILE",
                        help="the pull request's changed files, one `status<TAB>path<TAB>previous path` per line, as jq's @tsv writes them")
    decide.add_argument("--base", required=True, type=Path, metavar="DIR", help="where the base's pyproject.toml is, whose settings count")
    decide.add_argument("--head", required=True, type=Path, metavar="DIR",
                        help="where the change's pyproject.toml is: a [tool.fleet] unlike the base's runs everything")
    for kind in SHARDED:
        decide.add_argument(f"--{kind}-shards", required=True, type=shard_count, metavar="N", help=f"how many {kind} shards there are (0: no such job)")
    decide.add_argument("--semgrep-rules", action="store_true", help="the app has the semgrep-rules job, which every change runs")
    modules = actions.add_parser("docs-tests", help="the test modules that name docs or a .md file, on one line",
                                 description="print the test modules under tests/ that name docs or a .md file, on one line")
    modules.add_argument("--root", required=True, type=Path, metavar="DIR", help="the app's checkout")
    actions.add_parser("verdict", help="whether every job that had to run passed, from NEEDS (toJSON(needs))",
                       description="print each job in NEEDS (toJSON(needs)) that failed, was cancelled, or had to run and didn't, and append "
                                   "`ok` to $GITHUB_OUTPUT")


def run_decide(args: argparse.Namespace) -> int:
    base, head = load(args.base), load(args.head)
    try:
        if head is not None:
            settings(head)
        try:
            if args.event != PULL_REQUEST:
                raise Unsure(f"the event is {args.event!r}, not {PULL_REQUEST}")
            changes = changed(args.files)
            part, why = affected(changes, agreed(base, head)), f"What {len(changes)} changed file(s) can affect"
        except Unsure as reason:
            part, why = EVERYTHING, f"Everything runs: {reason}"
    except config.ConfigError as error:
        complain(str(error))
        return 2
    shards: dict[str, int] = {kind: getattr(args, f"{kind}_shards") for kind in SHARDED}
    jobs = wanted(part, shards, args.semgrep_rules)
    write_outputs({"jobs": jobs, "web-tests": part.web_tests, **{kind: list(range(1, count + 1)) for kind, count in shards.items()}})
    print(f"{why}. Jobs: {', '.join(jobs)}.")
    return 0


def run_docs_tests(args: argparse.Namespace) -> int:
    found = docs_tests(args.root)
    if not found:
        complain(f"docs-tests: no tests/**/test_*.py names docs or a .md file; turn [tool.fleet.{TABLE}] docs-tests off")
        return 1
    print(" ".join(found))
    return 0


def run_verdict() -> int:
    problems = verdict(os.environ.get("NEEDS", ""))
    for problem in problems:
        complain(problem)
    write_outputs({"ok": not problems})
    if not problems:
        print("Every job this change needs passed.")
    return 1 if problems else 0


def run(args: argparse.Namespace) -> int:
    if args.action == "decide":
        return run_decide(args)
    return run_docs_tests(args) if args.action == "docs-tests" else run_verdict()
