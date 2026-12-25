import argparse
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from fleet_tools import agents_md, config, drift, release

HELP = ("plan the consumer's content sync from its workflow pins, for sync.yml: nothing when the pins and .fleet/version "
        "agree, a `chore: fleet content vX.Y.Z` pull request when the pins are newer in the same major, a migration issue "
        "when they are a newer major; pins that disagree fail naming the files")

BRANCH = "fleet/sync"
NONE = "none"
SYNC = "sync"
MIGRATION = "migration"
PR_TITLE = "chore: fleet content {pin}"
ISSUE_TITLE = "fleet v{major} needs a migration: see CHANGELOG"
RELEASE_HEADING = re.compile(r"^## \[(?P<version>\d+\.\d+\.\d+)\]", re.MULTILINE)
ANY_HEADING = re.compile(r"^## ", re.MULTILINE)
RELEASES = "https://github.com/AnthonyPluth/fleet/releases"


class PlanError(Exception):
    pass


@dataclass(frozen=True)
class Plan:
    action: str
    content: str
    pin: str
    commit: str
    files: tuple[str, ...]
    reason: str

    @property
    def title(self) -> str:
        if self.action == SYNC:
            return PR_TITLE.format(pin=self.pin)
        if self.action == MIGRATION:
            return ISSUE_TITLE.format(major=agents_md.version_key(self.pin)[0])
        return ""


def content_version(root: Path) -> agents_md.Content:
    path = root / agents_md.VERSION_FILE
    if not path.is_file():
        raise PlanError(f"{agents_md.VERSION_FILE.as_posix()} doesn't exist: adopt fleet's content by hand first "
                        "(`fleet sync --to <the pins' version>` from fleet at that version; docs/adopting.md)")
    try:
        return agents_md.parse_version_file(path.read_bytes().decode("utf-8", errors="replace"))
    except ValueError as error:
        raise PlanError(str(error)) from error


def plan(root: Path) -> Plan:
    pinned, problems = drift.pins(root)
    if problems:
        raise PlanError("; ".join(problems))
    if len(pinned) > 1:
        listing = "; ".join(f"{version} in {', '.join(files)}"
                            for version, files in sorted(pinned.items(), key=lambda item: agents_md.version_key(item[0])))
        raise PlanError(f"the fleet pins disagree: {listing}; bump them together (Dependabot's fleet group does)")
    if not pinned:
        return Plan(NONE, "", "", "", (), f"no fleet pin in {drift.WORKFLOWS}; nothing to sync to")
    stored = content_version(root)
    content = stored.version
    pin, files = next(iter(pinned.items()))
    commit, problems = drift.pinned_commit(root, pin)
    if problems:
        raise PlanError("; ".join(problems))
    where = ", ".join(files)
    if commit is None:
        raise PlanError(f"the fleet pins at {pin} ({where}) name no commit (`@<sha>`), which the sync writes into "
                        f"{agents_md.VERSION_FILE.as_posix()}; pin by full commit SHA")
    have, want = agents_md.version_key(content), agents_md.version_key(pin)
    if have == want:
        if stored.commit == commit or (stored.commit is None and not agents_md.needs_commit(content)):
            return Plan(NONE, content, pin, commit, tuple(files), f"the content and the workflow pins agree at {pin}")
        named = f"names {stored.commit}" if stored.commit else "names no commit"
        return Plan(SYNC, content, pin, commit, tuple(files),
                    f"the pins ({where}) are at {pin}, commit {commit}; {agents_md.VERSION_FILE.as_posix()} {named}")
    if have > want:
        raise PlanError(f"fleet content {content} is newer than the workflow pin {pin} in {where}; bump the pins "
                        "(Dependabot) rather than the content")
    if have[0] < want[0]:
        return Plan(MIGRATION, content, pin, commit, tuple(files),
                    f"the pins ({where}) are at {pin}, a newer major than the content's {content}")
    return Plan(SYNC, content, pin, commit, tuple(files), f"the pins ({where}) are at {pin}; the content is at {content}")


def spans(text: str) -> list[tuple[int, int]]:
    try:
        return [(section.start, section.end) for section in release.sections(text)]
    except release.ReleaseError:
        starts = [found.start() for found in ANY_HEADING.finditer(text)]
        return [(start, starts[index + 1] if index + 1 < len(starts) else len(text)) for index, start in enumerate(starts)]


@dataclass(frozen=True)
class Unfolded:
    fragments: tuple[release.Fragment, ...] = ()
    problem: str | None = None


NOTHING_UNFOLDED = Unfolded()


def unfolded(fleet: Path, content: str) -> Unfolded:
    pending, problems = release.fragments(fleet)
    if not pending and not problems:
        return Unfolded()
    if not (fleet / ".git").exists():
        return Unfolded((), f"{fleet.name} isn't a git clone")
    try:
        return Unfolded(tuple(release.added_fragments(fleet, f"refs/tags/{content}", "HEAD")))
    except release.ReleaseError as error:
        return Unfolded((), str(error))


def changelog_between(text: str, after: str, upto: str, later: Sequence[str] = (), added: Unfolded | None = None) -> str:
    added = added or NOTHING_UNFOLDED
    low, high = agents_md.version_key(after), agents_md.version_key(upto)
    sections = []
    for source in (text, *later):
        for start, end in spans(source):
            found = RELEASE_HEADING.match(source, start)
            if found is None:
                continue
            version = agents_md.version_key("v" + found.group("version"))
            if not low < version <= high:
                continue
            sections.append((version, source[start:end].rstrip() + "\n"))
    blocks = []
    if added.fragments:
        newest = max((version for version, _ in sections), default=low)
        since = "v" + ".".join(map(str, newest))
        heading = f"## Releases after {since}, up to {upto}" if newest < high else f"## {upto}, beyond its notes"
        blocks.append("\n".join([heading, *release.grouped(added.fragments)]) + "\n")
    if added.problem:
        blocks.append(f"fleet's changelog fragments between {after} and {upto} couldn't be read ({added.problem}); "
                      f"fleet's releases list them: {RELEASES}\n")
    if not sections and not blocks:
        return f"The CHANGELOG at {upto} has no entry between {after} and {upto}.\n"
    return "\n".join([*blocks, *(section for _, section in sorted(sections, key=lambda item: item[0], reverse=True))])


def release_notes(fleet: Path) -> list[str]:
    directory = fleet / release.RELEASE_NOTES
    if directory.is_symlink() or not directory.is_dir():
        return []
    return [path.read_text(encoding="utf-8") for path in sorted(directory.glob("*.md"))
            if path.is_file() and not path.is_symlink()]


def pull_request_body(found: Plan, changelog: str, later: Sequence[str] = (), added: Unfolded | None = None) -> str:
    where = ", ".join(f"`{name}`" for name in found.files)
    return (f"Syncs fleet's content from {found.content} to {found.pin}, the version the workflow pins carry ({where}): "
            "the `AGENTS.md` and `CLAUDE.md` blocks between the fleet markers, the vendored `.claude/` files and `tools/fleet`, "
            "the pull request and issue templates (`.github/pull_request_template.md`, `.github/ISSUE_TEMPLATE/agent-task.md` and "
            "`.github/ISSUE_TEMPLATE/config.yml`; the app's own are replaced), and "
            f"`.fleet/version` (the version, and the pins' commit `{found.commit}`, which `tools/fleet` runs fleet at). "
            "Nothing outside the markers and nothing under `.github/workflows/` changes: Dependabot "
            "bumps the pins, and this pull request follows each bump.\n\n"
            "Opened by fleet's sync workflow with the fleet-bot App, so the pull request's checks run; the branch "
            f"`{BRANCH}` is rewritten by each run until this merges. `fleet drift` lets the content trail the pins "
            "while it is open.\n\n"
            f"## CHANGELOG {found.content} → {found.pin}\n\n{changelog_between(changelog, found.content, found.pin, later, added)}")


def issue_body(found: Plan, changelog: str, later: Sequence[str] = (), added: Unfolded | None = None) -> str:
    where = ", ".join(f"`{name}`" for name in found.files)
    return (f"The workflow pins ({where}) are at {found.pin} and the content (`.fleet/version`) at {found.content}: "
            "another major version. fleet's sync workflow doesn't cross a major, because a major release changes an "
            "input, a status name or an `AGENTS.md` or `CLAUDE.md` block in a way the app has to adapt to first.\n\n"
            "Read the CHANGELOG entries below, make the changes they ask for, then sync the content by hand from fleet "
            f"at the pins' version: `uvx --from \"git+https://github.com/AnthonyPluth/fleet@{found.commit}\" fleet sync "
            f"--to {found.pin}` (the pins' commit, so `.fleet/version` gets it too), and commit `AGENTS.md`, `CLAUDE.md`, "
            "`.fleet/version` and the vendored files together. "
            "`fleet drift` fails until they match; this issue is done when it passes.\n\n"
            f"## CHANGELOG {found.content} → {found.pin}\n\n{changelog_between(changelog, found.content, found.pin, later, added)}")


def body(found: Plan, changelog: str, later: Sequence[str] = (), added: Unfolded | None = None) -> str:
    if found.action == SYNC:
        return pull_request_body(found, changelog, later, added)
    if found.action == MIGRATION:
        return issue_body(found, changelog, later, added)
    return ""


def outputs(found: Plan) -> list[str]:
    return [f"action={found.action}", f"content={found.content}", f"pin={found.pin}", f"commit={found.commit}",
            f"files={', '.join(found.files)}",
            f"title={found.title}", f"branch={BRANCH}", f"reason={found.reason}"]


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, help="the consumer's checkout (default: the nearest pyproject.toml up from here)")
    parser.add_argument("--changelog", type=Path, metavar="CHANGELOG.md", help="fleet's CHANGELOG.md at the pins' version, "
                        "for the body; the release notes beside it, changelog.d/released/X.Y.Z.md (the releases after "
                        f"{release.FROZEN}, when CHANGELOG.md froze), are read too, and, when its folder is a git clone "
                        "holding the content's tag, the changelog fragments the pins' tree adds to that tag's")
    parser.add_argument("--body", type=Path, metavar="FILE", help="write the pull request's or the issue's body here (needs --changelog)")


def run(args: argparse.Namespace) -> int:
    try:
        root = (args.root or config.find_root(Path.cwd())).resolve()
        found = plan(root)
    except (config.ConfigError, PlanError) as error:
        message = f"fleet sync-plan: {error}"
        print(f"::error::{message}" if "GITHUB_ACTIONS" in os.environ else message, file=sys.stderr)
        return 2 if isinstance(error, config.ConfigError) else 1
    if args.body is not None:
        if args.changelog is None:
            print("fleet sync-plan: --body needs --changelog", file=sys.stderr)
            return 2
        fleet = args.changelog.parent
        added = unfolded(fleet, found.content) if found.action in (SYNC, MIGRATION) else NOTHING_UNFOLDED
        args.body.write_text(body(found, args.changelog.read_text(encoding="utf-8"), release_notes(fleet), added),
                             encoding="utf-8")
    for line in outputs(found):
        print(line)
    return 0
