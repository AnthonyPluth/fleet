import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias

from fleet_tools import agent_review, release, vendor

HELP = ("check fleet's own conventions: no release stamp anywhere (no VERSION file, no FLEET_REF in a workflow, "
        f"plugin.json's and pyproject.toml's version the constant {release.UNVERSIONED}, the snippets in docs/ at the "
        f"placeholder {release.PLACEHOLDER}, fleet's own AGENTS.md and CLAUDE.md blocks with no version in their markers and equal to "
        "agents-md/sections/), fleet's own copies of the plugin's skills and agents (.claude/skills/fleet-*, "
        ".claude/agents/fleet-*) and of the templates (.github/pull_request_template.md, .github/ISSUE_TEMPLATE/) equal to "
        "plugins/fleet/ and templates/github/, none missing and none without a source, fleet's checkouts at "
        "the workflow's own commit behind their guard step, fleet's own actions named `$/.github/actions/<name>` in the "
        "workflows the apps call and in those actions, no action checking out fleet, the self-tests' calls, the agent review's environment on its two review jobs only, "
        "fleet's callers with a write token among the paths its second review always reads, the changelog (CHANGELOG.md frozen at "
        f"{release.FROZEN}, changelog.d/released/ at {release.FOLDED}, every fragment, changelog.d/<name>.md, parsing), "
        "and no doc or workflow naming an event Actions doesn't have")

WORKFLOWS = Path(".github/workflows")
ACTIONS = Path(".github/actions")
THE_ACTION = "the action"
SELF_TEST = "self-test.yml"
OTHER_SELF_TESTS = re.compile(r"self-test-[a-z-]+\.ya?ml")
SELF_TEST_REF = "${{github.sha}}"
FLEET_REPOSITORY = "AnthonyPluth/fleet"
FLEET_CHECKOUT_REF = "${{inputs.fleet-ref||job.workflow_sha}}"
GUARD_NAME = "Check fleet's commit"
GUARD_ENV = {"FLEET_REF_INPUT": "${{inputs.fleet-ref}}", "WORKFLOW_SHA": "${{job.workflow_sha}}"}
GUARD_RUN = ('[ -n "$FLEET_REF_INPUT" ] || [[ "$WORKFLOW_SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::job.workflow_sha '
             "is '${WORKFLOW_SHA:0:40}', not a commit: this runner doesn't report the commit of the workflow it runs. "
             'Update the runner, or pass fleet-ref."; exit 1; }; echo "fleet at ${FLEET_REF_INPUT:-$WORKFLOW_SHA}"')
OWN_COMMIT_JOB = "checks-own-commit"
READS_FLEET_REF = re.compile(r"\benv\s*\.\s*FLEET_REF\b|\$\{?FLEET_REF\b")
STAMP = "FLEET_REF"
REVIEW_WORKFLOW = "agent-review.yml"
REVIEW_CALLER = "agent-review-caller.yml"
RISKY_CALLERS = (REVIEW_CALLER, "merge-gate-caller.yml", "merge-gate-threads-caller.yml")
ALWAYS_RISKY_BLOCK = re.compile(r"^      second-review-always: \|\n((?:        .*\n)+)", re.MULTILINE)
REVIEW_ENVIRONMENT_INPUT = "environment"
REVIEW_ENVIRONMENT_JOBS = ("review", "second-review")
REVIEW_ENVIRONMENT = "${{github.event.pull_request.head.repo.full_name==github.repository&&inputs.environment||''}}"
REVIEW_ENVIRONMENT_SHOWN = "${{ github.event.pull_request.head.repo.full_name == github.repository && inputs.environment || '' }}"
READS_ENVIRONMENT_INPUT = re.compile(r"\binputs\s*(?:\.\s*environment\b|\[\s*['\"]environment['\"]\s*\])")
NOT_ACTIONS_EVENTS = ("pull_request_review_thread",)
EVENT_NAME_FILES = ("README.md", "docs/*.md", ".github/workflows/*.y*ml", "plugins/**/*.md")
KEY_PATTERN = re.compile(r"""^(?P<q>["']?)(?P<key>[^"':#][^"':]*)(?P=q)\s*:(?:\s+(?P<value>.*))?$""")

Node: TypeAlias = "dict[str, Node] | list[Node] | str"
Trail: TypeAlias = tuple[str | int, ...]
Where: TypeAlias = dict[Trail, int]


PROPERTIES = re.compile(r"^(?:[&!]\S*[ \t]*)+")
HEADER = re.compile(r"[|>](?:[1-9][-+]?|[-+][1-9]?)?")
WRITE = "write it as block mappings, lists and one-line values"
ELSEWHERE = "the file uses YAML aliases, merge keys or explicit `?` keys, which this check can't resolve (write the values out)"
TAB = f"indentation with a tab can't be read (indent with spaces; {WRITE})"
DOCUMENT = "a YAML document marker other than one `---` at the top can't be read (keep one document per file)"
DIRECTIVE = "a YAML directive (`%...`) can't be read (remove it)"
NO_KEY = f"a line that is neither `key: value` nor a list item can't be read ({WRITE})"
CONTINUED = f"a value that goes on to the next line can't be read ({WRITE}, or as a `|` block)"
QUOTED = f"a quoted value that doesn't close on its line, or has text after it, can't be read ({WRITE})"
FLOW = f"a `[...]` or `{{...}}` value that doesn't close on its line can't be read ({WRITE})"
COMPLEX_KEY = "a `[...]` or `{...}` mapping key can't be read (use a plain or quoted key)"
NESTED_LIST = "a list item that starts another list on the same line can't be read (put the inner list under a key)"
BAD_HEADER = "a block scalar header other than `|` or `>` with `-`, `+` or an indentation digit can't be read"
PLAIN_COLON = "an unquoted value with `: ` in it can't be read (YAML reads it as a mapping; quote the value)"
DUPLICATE = "a key given twice in one mapping can't be read (keep one)"
MISPLACED = f"a line indented to none of the levels above it can't be read ({WRITE})"


class BlockScalar(str):
    pass


class Unreadable(ValueError):
    def __init__(self, number: int, reason: str) -> None:
        super().__init__(f"line {number + 1}: {reason}")
        self.number = number
        self.reason = reason


def unreadable(name: str, error: Unreadable) -> str:
    return f"{name}: {error}"


def without_properties(text: str) -> str:
    return PROPERTIES.sub("", text, count=1)


@dataclass(frozen=True)
class Line:
    indent: int
    text: str
    number: int = 0


def escaped(text: str, index: int, quote: str) -> bool:
    return text[index] == "\\" if quote == '"' else text[index:index + 2] == "''"


def strip_comment(text: str) -> str:
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if escaped(text, index, quote):
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'" and (index == 0 or text[index - 1] in " :[{,-"):
            quote = char
        elif char == "#" and (index == 0 or text[index - 1] in " \t"):
            return text[:index].rstrip()
        index += 1
    return text.rstrip()


def is_item(text: str) -> bool:
    return text == "-" or text.startswith(("- ", "-\t"))


def is_explicit(text: str) -> bool:
    return text == "?" or text.startswith(("? ", "?\t"))


def lines_of(source: str) -> list[Line]:
    lines: list[Line] = []
    raw = source.splitlines()
    index = 0
    started = False
    while index < len(raw):
        number = index
        text = strip_comment(raw[index])
        index += 1
        stripped = text.strip()
        if not stripped:
            continue
        indent = _indent(text)
        if "\t" in text[:len(text) - len(text.lstrip(" \t"))]:
            raise Unreadable(number, TAB)
        if indent == 0 and stripped == "---" and not lines and not started:
            started = True
            continue
        if indent == 0 and (stripped in ("---", "...") or stripped.startswith(("--- ", "---\t", "... ", "...\t"))):
            raise Unreadable(number, DOCUMENT)
        if indent == 0 and stripped.startswith("%"):
            raise Unreadable(number, DIRECTIVE)
        lines.append(Line(indent, stripped, number))
        value = _inline_value(stripped)
        if value is not None and value[:1] in ("|", ">"):
            while index < len(raw) and (not raw[index].strip() or _indent(raw[index]) > indent):
                index += 1
    return lines


def _inline_value(text: str) -> str | None:
    if is_item(text):
        rest = without_properties(text[1:].strip())
        item = KEY_PATTERN.match(rest)
        value = item.group("value") if item else rest
    else:
        match = KEY_PATTERN.match(text)
        value = match.group("value") if match else None
    return None if value is None else without_properties(value)


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip(" "))


def parse(source: str, where: Where | None = None) -> Node:
    lines = lines_of(source)
    if not lines:
        return {}
    node, index = _block(lines, 0, lines[0].indent, (), where)
    if index < len(lines):
        raise Unreadable(lines[index].number, MISPLACED)
    return node


def _block(lines: list[Line], index: int, indent: int, path: Trail, where: Where | None) -> tuple[Node, int]:
    if is_item(lines[index].text):
        return _sequence(lines, index, indent, path, where)
    return _mapping(lines, index, indent, path, where)


def _key(line: Line) -> tuple[str, str | None]:
    text = without_properties(line.text)
    if is_explicit(line.text) or is_explicit(text) or text.startswith("*"):
        raise Unreadable(line.number, ELSEWHERE)
    if text[:1] in ("[", "{"):
        raise Unreadable(line.number, COMPLEX_KEY)
    match = KEY_PATTERN.match(text)
    if match is None:
        raise Unreadable(line.number, NO_KEY)
    key, value = match.group("key").strip(), match.group("value")
    if key == "<<":
        raise Unreadable(line.number, ELSEWHERE)
    return key, None if value is None else without_properties(value)


def _scalar(text: str, number: int) -> Node:
    if text[:1] == "|" or text[:1] == ">":
        if not HEADER.fullmatch(text):
            raise Unreadable(number, BAD_HEADER)
        return BlockScalar()
    if text.startswith("*"):
        raise Unreadable(number, ELSEWHERE)
    if text[:1] in ("'", '"'):
        found = _flow_scalar(text, 0)
        if found is None or found[1] != len(text):
            raise Unreadable(number, QUOTED)
        return found[0]
    if text[:1] in ("[", "{"):
        if not _closes(text):
            raise Unreadable(number, FLOW)
    elif re.search(r":(?:[ \t]|$)", text):
        raise Unreadable(number, PLAIN_COLON)
    return text


def _closes(text: str) -> bool:
    depth = 0
    quote = ""
    index = -1
    while index + 1 < len(text):
        index += 1
        char = text[index]
        if quote:
            if escaped(text, index, quote):
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'" and text[index - 1:index] in ("", " ", "[", "{", ",", ":"):
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
    return depth <= 0 and not quote


def _mapping(lines: list[Line], index: int, indent: int, path: Trail, where: Where | None) -> tuple[Node, int]:
    mapping: dict[str, Node] = {}
    while index < len(lines) and lines[index].indent == indent and not is_item(lines[index].text):
        line = lines[index]
        index += 1
        key, value = _key(line)
        if key in mapping:
            raise Unreadable(line.number, DUPLICATE)
        here = (*path, key)
        if where is not None:
            where[here] = line.number
        if value:
            mapping[key] = _scalar(value, line.number)
            if index < len(lines) and lines[index].indent > indent:
                raise Unreadable(lines[index].number, CONTINUED)
        elif index < len(lines) and lines[index].indent > indent:
            mapping[key], index = _block(lines, index, lines[index].indent, here, where)
        elif index < len(lines) and lines[index].indent == indent and is_item(lines[index].text):
            mapping[key], index = _sequence(lines, index, indent, here, where)
        else:
            mapping[key] = ""
    return mapping, index


def _sequence(lines: list[Line], index: int, indent: int, path: Trail, where: Where | None) -> tuple[Node, int]:
    items: list[Node] = []
    while index < len(lines) and lines[index].indent == indent and is_item(lines[index].text):
        line = lines[index]
        written = line.text[1:].strip()
        rest = without_properties(written)
        index += 1
        here = (*path, len(items))
        if not rest:
            if index < len(lines) and lines[index].indent > indent:
                item, index = _block(lines, index, lines[index].indent, here, where)
                items.append(item)
            else:
                items.append("")
            continue
        if is_explicit(rest):
            raise Unreadable(line.number, ELSEWHERE)
        if is_item(rest):
            raise Unreadable(line.number, NESTED_LIST)
        if rest == ":" or rest.startswith((": ", ":\t")):
            raise Unreadable(line.number, NO_KEY)
        if rest[:1] not in ("[", "{") and KEY_PATTERN.match(rest):
            inner = indent + len(line.text) - len(line.text[1:].lstrip(" \t"))
            nested = [Line(inner, written, line.number)]
            while index < len(lines) and lines[index].indent > indent:
                nested.append(lines[index])
                index += 1
            item, used = _mapping(nested, 0, inner, here, where)
            if used < len(nested):
                raise Unreadable(nested[used].number, MISPLACED)
            items.append(item)
        else:
            items.append(_scalar(rest, line.number))
            if where is not None and isinstance(items[-1], BlockScalar):
                where[here] = line.number
            if index < len(lines) and lines[index].indent > indent:
                raise Unreadable(lines[index].number, CONTINUED)
    return items, index


def flow(text: str) -> "Node | None":
    source = text.strip()
    found = _flow_value(source, 0)
    if found is None or source[found[1]:].strip():
        return None
    return found[0]


def _skip(source: str, index: int) -> int:
    while index < len(source) and source[index] in " \t":
        index += 1
    return index


def _flow_value(source: str, index: int) -> "tuple[Node, int] | None":
    index = _skip(source, index)
    if source[index:index + 1] == "{":
        return _flow_mapping(source, index + 1)
    if source[index:index + 1] == "[":
        return _flow_sequence(source, index + 1)
    return _flow_scalar(source, index)


def _flow_scalar(source: str, index: int) -> tuple[str, int] | None:
    index = _skip(source, index)
    quote = source[index:index + 1]
    if quote in ("'", '"'):
        end = index + 1
        while end < len(source):
            if source[end] == quote and not (quote == "'" and source[end + 1:end + 2] == "'"):
                return source[index + 1:end].replace("''", "'") if quote == "'" else source[index + 1:end], end + 1
            end += 2 if (source[end] == "\\" and quote == '"') or source[end] == quote else 1
        return None
    if quote in ("{", "["):
        return None
    end = index
    while end < len(source) and source[end] not in ",]}":
        if source[end] == ":" and source[end + 1:end + 2] in ("", " ", ",", "]", "}"):
            break
        end += 1
    return source[index:end].strip(), end


def _flow_mapping(source: str, index: int) -> "tuple[Node, int] | None":
    mapping: dict[str, Node] = {}
    while True:
        index = _skip(source, index)
        if source[index:index + 1] == "}":
            return mapping, index + 1
        key = _flow_scalar(source, index)
        if key is None or not key[0]:
            return None
        name, index = key
        index = _skip(source, index)
        value: Node = ""
        if source[index:index + 1] == ":":
            index = _skip(source, index + 1)
            if source[index:index + 1] not in (",", "}"):
                found = _flow_value(source, index)
                if found is None:
                    return None
                value, index = found
            index = _skip(source, index)
        mapping[name] = value
        if source[index:index + 1] == ",":
            index += 1
        elif source[index:index + 1] != "}":
            return None


def _flow_sequence(source: str, index: int) -> "tuple[Node, int] | None":
    items: list[Node] = []
    while True:
        index = _skip(source, index)
        if source[index:index + 1] == "]":
            return items, index + 1
        found = _flow_value(source, index)
        if found is None or found[0] == "":
            return None
        item, index = found
        items.append(item)
        index = _skip(source, index)
        if source[index:index + 1] == ",":
            index += 1
        elif source[index:index + 1] != "]":
            return None


def is_reusable(workflow: Node) -> bool:
    if not isinstance(workflow, dict):
        return False
    trigger = workflow.get("on", "")
    if isinstance(trigger, dict):
        return "workflow_call" in trigger
    if isinstance(trigger, list):
        return "workflow_call" in trigger
    return "workflow_call" in re.findall(r"[A-Za-z_]+", trigger)


def check(root: Path) -> list[str]:
    errors: list[str] = []
    directory = root / WORKFLOWS
    files = sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])
    trees: dict[str, Node] = {}
    for path in files:
        name = path.relative_to(root).as_posix()
        source = path.read_text(encoding="utf-8")
        where: Where = {}
        try:
            workflow = parse(source, where)
        except Unreadable as error:
            errors.append(unreadable(name, error))
            continue
        trees[path.name] = workflow
        errors.extend(check_stamps(name, where))
        if path.name == REVIEW_CALLER:
            errors.extend(check_risky_callers(source))
        if not is_reusable(workflow) or not isinstance(workflow, dict):
            continue
        errors.extend(check_fleet_checkouts(name, workflow))
        errors.extend(check_fleet_ref_reads(name, source))
        errors.extend(check_own_actions(name, workflow))
        if path.name == REVIEW_WORKFLOW:
            errors.extend(check_review_environment(name, source))
    for path in sorted((root / ACTIONS).glob("*/action.y*ml")):
        name = path.relative_to(root).as_posix()
        source = path.read_text(encoding="utf-8")
        where = {}
        try:
            action = parse(source, where)
        except Unreadable as error:
            errors.append(unreadable(name, error))
            continue
        errors.extend(check_stamps(name, where))
        errors.extend(check_fleet_checkouts(name, action))
        errors.extend(check_fleet_ref_reads(name, source))
        errors.extend(check_own_actions(name, action))
    self_test = directory / SELF_TEST
    if not self_test.is_file():
        errors.append(f"{(WORKFLOWS / SELF_TEST).as_posix()}: missing")
    elif SELF_TEST in trees:
        errors.extend(check_self_test(self_test.relative_to(root).as_posix(), trees[SELF_TEST]))
    for file_name, workflow in trees.items():
        if OTHER_SELF_TESTS.fullmatch(file_name):
            errors.extend(check_self_test((WORKFLOWS / file_name).as_posix(), workflow, own_commit_job=None))
    errors.extend(check_event_names(root))
    errors.extend(release.check(root))
    errors.extend(vendor.own_errors(root))
    return errors


def check_stamps(name: str, where: Where) -> list[str]:
    return [f"{name}:{number + 1}: sets {STAMP} ({'.'.join(map(str, trail))}), the release stamp fleet no longer has: "
            "a workflow's fleet files come from `${{ inputs.fleet-ref || job.workflow_sha }}`, and nothing in the tree "
            "names a version (docs/release.md)"
            for trail, number in sorted(where.items(), key=lambda item: item[1]) if trail and trail[-1] == STAMP]


def check_event_names(root: Path) -> list[str]:
    errors: list[str] = []
    for pattern in EVENT_NAME_FILES:
        for path in sorted(root.glob(pattern)):
            text = path.read_text(encoding="utf-8")
            for event in NOT_ACTIONS_EVENTS:
                if re.search(rf"(?<![\w-]){event}(?![\w-])", text):
                    errors.append(f"{path.relative_to(root).as_posix()}: names `{event}`, a webhook GitHub Actions can't "
                                  "subscribe to (a workflow naming it is invalid and never runs)")
    return errors


def step_lists(tree: Node) -> list[tuple[str, list[Node]]]:
    if not isinstance(tree, dict):
        return []
    jobs = tree.get("jobs")
    holders = [(f"job {job_name}", job) for job_name, job in jobs.items()] if isinstance(jobs, dict) else []
    holders.append((THE_ACTION, tree.get("runs", "")))
    found: list[tuple[str, list[Node]]] = []
    for place, holder in holders:
        steps = holder.get("steps") if isinstance(holder, dict) else None
        if isinstance(steps, list):
            found.append((place, steps))
    return found


def check_fleet_checkouts(name: str, tree: Node) -> list[str]:
    errors: list[str] = []
    for place, steps in step_lists(tree):
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or not str(step.get("uses", "")).startswith("actions/checkout@"):
                continue
            inputs = step.get("with")
            if not isinstance(inputs, dict) or inputs.get("repository") != FLEET_REPOSITORY:
                continue
            if place == THE_ACTION:
                errors.append(f"{name}: {place} checks out {FLEET_REPOSITORY}, which it never needs: its own files, and the "
                              "rest of fleet at the same commit, are already on the runner (`$GITHUB_ACTION_PATH`)")
                continue
            ref = inputs.get("ref")
            if not isinstance(ref, str) or re.sub(r"\s+", "", ref) != FLEET_CHECKOUT_REF:
                errors.append(f"{name}: {place} checks out {FLEET_REPOSITORY} at {ref!r}, not "
                              "`${{ inputs.fleet-ref || job.workflow_sha }}`: fleet's own files come from the workflow's "
                              "own commit only (or the self-test's fleet-ref)")
            if not any(is_guard(earlier) for earlier in steps[:index]):
                errors.append(f"{name}: {place} checks out {FLEET_REPOSITORY} with no `{GUARD_NAME}` step before "
                              "it in the job (copy it from .github/workflows/checks.yml): without it, a runner that "
                              "reports no job.workflow_sha would check out fleet's default branch")
    return errors


def check_own_actions(name: str, tree: Node) -> list[str]:
    errors: list[str] = []
    for place, steps in step_lists(tree):
        for step in steps:
            uses = step.get("uses") if isinstance(step, dict) else None
            if not isinstance(uses, str):
                continue
            if uses.startswith("./"):
                reason = "a path in the caller's checkout"
            elif uses.casefold().startswith((f"{FLEET_REPOSITORY}/".casefold(), f"{FLEET_REPOSITORY}@".casefold())):
                reason = "a fixed version of fleet"
            else:
                continue
            errors.append(f"{name}: {place} uses {uses}, {reason}: name fleet's own action as `$/.github/actions/<name>`, "
                          "which GitHub reads at the commit of the file it stands in")
    return errors


def is_guard(step: Node) -> bool:
    if not isinstance(step, dict) or set(step) != {"name", "env", "run"}:
        return False
    env = step["env"]
    return (step["name"] == GUARD_NAME and step["run"] == GUARD_RUN and isinstance(env, dict) and set(env) == set(GUARD_ENV)
            and all(isinstance(value, str) and re.sub(r"\s+", "", value) == GUARD_ENV[key] for key, value in env.items()))


def check_fleet_ref_reads(name: str, source: str) -> list[str]:
    return [f"{name}:{number}: reads FLEET_REF ({code.strip()[:80]}), a release stamp fleet no longer has: fleet's files "
            "come from `${{ inputs.fleet-ref || job.workflow_sha }}`"
            for number, line in enumerate(source.splitlines(), start=1)
            if READS_FLEET_REF.search(code := strip_comment(line))]


def check_review_environment(name: str, source: str) -> list[str]:
    where: Where = {}
    workflow = parse(source, where)
    errors: list[str] = []
    trigger = workflow.get("on") if isinstance(workflow, dict) else None
    call = trigger.get("workflow_call") if isinstance(trigger, dict) else None
    inputs = call.get("inputs") if isinstance(call, dict) else None
    declared = inputs.get(REVIEW_ENVIRONMENT_INPUT) if isinstance(inputs, dict) else None
    if not isinstance(declared, dict) or declared.get("type") != "string" or declared.get("default") != "":
        errors.append(f"{name}: needs the input `{REVIEW_ENVIRONMENT_INPUT}` as a string defaulting to \"\", so a caller "
                      "that passes none keeps its review jobs out of any environment")
    found = workflow.get("jobs") if isinstance(workflow, dict) else None
    jobs = found if isinstance(found, dict) else {}
    allowed: set[int] = set()
    for job_name, job in jobs.items():
        value = job.get("environment") if isinstance(job, dict) else None
        if job_name in REVIEW_ENVIRONMENT_JOBS:
            if not isinstance(value, str) or re.sub(r"\s+", "", value) != REVIEW_ENVIRONMENT:
                errors.append(f"{name}: job {job_name} needs `environment: {REVIEW_ENVIRONMENT_SHOWN}`: the caller's "
                              "environment, for a pull request from this repository's branches only, and none when the "
                              "input is empty")
            else:
                allowed.add(where[("jobs", job_name, "environment")])
        elif value is not None:
            errors.append(f"{name}: job {job_name} names an environment; only {' and '.join(REVIEW_ENVIRONMENT_JOBS)}, "
                          "the jobs that read the review secrets, run in one")
    for job_name in REVIEW_ENVIRONMENT_JOBS:
        if job_name not in jobs:
            errors.append(f"{name}: no job {job_name}, which runs in the caller's environment")
    for number, line in enumerate(source.splitlines()):
        if number not in allowed and READS_ENVIRONMENT_INPUT.search(strip_comment(line)):
            errors.append(f"{name}:{number + 1}: reads inputs.{REVIEW_ENVIRONMENT_INPUT} ({line.strip()[:80]}); it reaches "
                          f"the `environment:` of {' and '.join(REVIEW_ENVIRONMENT_JOBS)} only, never a script or another "
                          "key")
    return errors


def check_risky_callers(source: str) -> list[str]:
    block = ALWAYS_RISKY_BLOCK.search(source)
    patterns = block.group(1).splitlines() if block else []
    callers = [(WORKFLOWS / caller).as_posix() for caller in RISKY_CALLERS]
    return [f"{(WORKFLOWS / REVIEW_CALLER).as_posix()}: second-review-always doesn't list {caller}, which runs with a write "
            "token: add it to the block, so a change to it always gets the second review"
            for caller in callers if agent_review.listed(caller, patterns) is None]


def check_self_test(name: str, workflow: Node, own_commit_job: str | None = OWN_COMMIT_JOB) -> list[str]:
    errors: list[str] = []
    jobs = workflow.get("jobs") if isinstance(workflow, dict) else None
    if not isinstance(jobs, dict):
        return [f"{name}: no jobs"]
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        uses = job.get("uses")
        if not isinstance(uses, str) or not uses.startswith("./.github/workflows/"):
            continue
        inputs = job.get("with")
        if job_name == own_commit_job:
            if isinstance(inputs, dict) and "fleet-ref" in inputs:
                errors.append(f"{name}: job {own_commit_job} passes fleet-ref; it is the one call without it, which runs "
                              f"{uses} at its own commit (job.workflow_sha)")
            continue
        ref = inputs.get("fleet-ref") if isinstance(inputs, dict) else None
        if not isinstance(ref, str) or re.sub(r"\s+", "", ref) != SELF_TEST_REF:
            errors.append(f"{name}: job {job_name} calls {uses} without `fleet-ref: ${{{{ github.sha }}}}`")
    if own_commit_job is None:
        return errors
    own = jobs.get(own_commit_job)
    if not isinstance(own, dict) or not str(own.get("uses", "")).startswith("./.github/workflows/"):
        errors.append(f"{name}: no job {own_commit_job} calling a reusable workflow without fleet-ref, so nothing runs one "
                      "at its own commit (job.workflow_sha)")
    return errors


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="fleet's checkout (default: here)")


def run(args: argparse.Namespace) -> int:
    root: Path = args.root
    errors = check(root)
    for error in errors:
        print(f"fleet self-check: {error}", file=sys.stderr)
    if errors:
        return 1
    print("fleet self-check: ok")
    return 0
