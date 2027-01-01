import argparse
import os
import sys
from pathlib import Path

from fleet_tools import (
    agents_md,
    callers,
    config,
    identity,
    marketplace,
    vendor,
    workflow_pins,
)

HELP = ("check that the consumer's fleet content is fleet's: every AGENTS.md and CLAUDE.md block byte-equal to fleet's at "
        "the version in its marker, every vendored file (the plugin's, tools/fleet, the pull request and issue templates) "
        "byte-equal to fleet's at .fleet/version, every generated workflow what the app's [tool.fleet] settings and that version's "
        "templates make it at the pin it carries (in an app with a [tool.fleet.workflows] table), fleet's marketplace in "
        ".claude/settings.json (when it declares one) at that version's tag, one version across the markers and "
        ".fleet/version, that version within the workflow pins, and .fleet/version's commit (line 2, which tools/fleet "
        "runs) the one the pins at that version name. Content at this fleet's own commit is read from this fleet's "
        "files, content at another commit from that version's tag in fleet's history, whose own `fleet workflows --check` reads the "
        "generated workflows")


def is_own(content: agents_md.Content | None, version: str, own: str | None) -> bool:
    return (content is not None and content.version == version and content.commit is not None
            and content.commit == own)


def check_blocks(text: str, content: agents_md.Content | None = None, own: str | None = None,
                 file: str = agents_md.AGENTS) -> tuple[list[agents_md.Block], list[str]]:
    found = agents_md.blocks(text, file=file)
    problems = []
    versions = {block.version for block in found}
    if not found and file != agents_md.AGENTS and content:
        versions = {content.version}
    cache = {}
    for version in versions:
        at = agents_md.sections_at(version, is_own(content, version, own))
        cache[version] = None if at is None else agents_md.in_file(at, file)
    for block in found:
        shipped = cache[block.version]
        if shipped is None:
            problems.append(f"{file}: can't read fleet's {block.name} block at {block.version} from "
                            f"{identity.describe(agents_md.ROOT)}; run fleet drift from fleet at {block.version}")
        elif block.name not in shipped:
            problems.append(f"{file}: fleet {block.version} has no {block.name} block for this file")
        elif text[block.body_start:block.body_end] != shipped[block.name].body:
            problems.append(f"{file}: the {block.name} block differs from fleet's at {block.version}; edit "
                            f"it in fleet (agents-md/sections/{block.name}.md), not here, or run `fleet sync`")
    present = {block.name for block in found}
    for version in sorted(versions, key=agents_md.version_key):
        shipped = cache[version]
        for name in [] if shipped is None else shipped:
            if name not in present:
                problems.append(f"{file}: no {name} block (fleet sync --to {version} inserts it)")
    return found, problems


def read_version_file(root: Path) -> tuple[agents_md.Content | None, str | None]:
    version_file = root / agents_md.VERSION_FILE
    if not version_file.is_file():
        return None, f"{agents_md.VERSION_FILE.as_posix()} doesn't exist (fleet sync writes it)"
    try:
        return agents_md.parse_version_file(version_file.read_bytes().decode("utf-8", errors="replace")), None
    except ValueError as error:
        return None, f"{error}; run `fleet sync`"


def check_workflows(root: Path, version: str, own: bool) -> tuple[int, list[str]]:
    if not callers.configured(root):
        return 0, []
    try:
        problems = callers.check(root) if own else callers.check_at(root, version)
    except config.ConfigError as error:
        problems = [str(error)]
    except callers.CallersError as error:
        problems = error.problems
    if problems is None:
        problems = [f"can't read fleet's workflow templates at {version} from {identity.describe(agents_md.ROOT)}; run fleet drift from "
                    f"fleet at {version}"]
    return sum(callers.is_generated(path) for path in callers.workflow_files(root)), problems


def drift(root: Path, own: str | None = None) -> tuple[list[str], str]:
    problems: list[str] = []
    parsed, version_problem = read_version_file(root)
    own = own if own is not None else identity.commit(agents_md.ROOT)
    found: dict[str, list[agents_md.Block]] = {}
    for file in agents_md.FILES:
        path = root / file
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        try:
            found[file], block_problems = check_blocks(text, parsed, own, file)
        except agents_md.MarkerError as error:
            return [*problems, str(error)], ""
        problems += block_problems
        if file == agents_md.AGENTS and not path.is_file():
            problems.append(f"{file} doesn't exist (fleet sync writes its blocks)")
        elif file == agents_md.AGENTS and not found[file]:
            problems.append(f"{file} has no fleet block (fleet sync inserts them)")
    content: str | None = parsed.version if parsed else None
    commit: str | None = parsed.commit if parsed else None
    if version_problem:
        problems.append(version_problem)
    if content and commit is None and agents_md.needs_commit(content):
        problems.append(f"{agents_md.VERSION_FILE.as_posix()} names no commit for {content} on its line 2, which "
                        f"tools/fleet runs fleet at; run `fleet sync --to {content}` from fleet at {content}, which writes it")
    versions = {block.version for each in found.values() for block in each} | ({content} if content else set())
    if len(versions) > 1:
        where = [f"{file} " + ", ".join(f"{block.name} {block.version}" for block in each if block.version != content)
                 for file, each in found.items() if any(block.version != content for block in each)]
        problems.append(f"fleet content is at more than one version: {agents_md.VERSION_FILE.as_posix()} {content}, "
                        f"{', '.join(where)}; run `fleet sync` at one version")
    vendored = generated = 0
    if content:
        vendored, vendor_problems = vendor.check(root, content, is_own(parsed, content, own))
        problems += vendor_problems
        problems += marketplace.check(root, content)
        generated, workflow_problems = check_workflows(root, content, is_own(parsed, content, own))
        problems += workflow_problems
    pinned, pin_problems = workflow_pins.pins(root)
    problems += pin_problems
    if content:
        pinned_at, commit_problems = workflow_pins.pinned_commit(root, content)
        problems += commit_problems
        if commit and pinned_at and commit != pinned_at:
            problems.append(f"{agents_md.VERSION_FILE.as_posix()} says fleet {content} is commit {commit}, but the "
                            f"workflow pins at {content} in {', '.join(pinned[content])} name {pinned_at}; run "
                            f"`fleet sync --to {content}`, which takes the pins' commit")
    summary = ""
    if content and len(versions) == 1:
        newer = [pin for pin in pinned if agents_md.version_key(content) > agents_md.version_key(pin)]
        major = [pin for pin in pinned if agents_md.version_key(content)[0] != agents_md.version_key(pin)[0]]
        for pin in sorted(set(newer) | set(major), key=agents_md.version_key):
            why = "is newer than" if pin in newer else "is another major version than"
            problems.append(f"fleet content {content} {why} the workflow pin {pin} in {', '.join(pinned[pin])}")
        pins_text = ", ".join(sorted(pinned, key=agents_md.version_key)) if pinned else "none"
        at = f"{content} (commit {commit})" if commit else f"{content} (no commit: fleet {content} wrote none)"
        blocks = [f"{len(each)} {file} block" + ("s" if len(each) != 1 else "") for file, each in found.items() if each]
        workflows = f", {generated} generated workflow" + ("s" if generated != 1 else "") if generated else ""
        summary = (f"{', '.join(blocks)}, {vendored} vendored files{workflows} and {agents_md.VERSION_FILE.as_posix()} at {at}; "
                   f"fleet workflow pins: {pins_text}")
    return problems, summary


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, help="the consumer's checkout (default: the nearest pyproject.toml up from here)")
    parser.add_argument("--own-commit", metavar="SHA", help="the commit to take as this fleet's own (default: its "
                        "checkout's HEAD, or its install's direct_url.json): content whose .fleet/version names it is "
                        "read from this fleet's files. fleet's self-test passes the made-up commit of its fixture "
                        "consumers, which it syncs from its own tree")


def run(args: argparse.Namespace) -> int:
    if args.own_commit is not None and not agents_md.COMMIT.fullmatch(args.own_commit):
        print(f"fleet drift: --own-commit {args.own_commit[:40]!r} isn't a commit (40 hex digits)", file=sys.stderr)
        return 2
    try:
        root = (args.root or config.find_root(Path.cwd())).resolve()
    except config.ConfigError as error:
        print(f"fleet drift: {error}", file=sys.stderr)
        return 2
    problems, summary = drift(root, args.own_commit)
    for problem in problems:
        print(f"::error::{problem}" if "GITHUB_ACTIONS" in os.environ else problem, file=sys.stderr)
    if problems:
        return 1
    print(f"fleet drift: no drift: {summary}.")
    return 0
