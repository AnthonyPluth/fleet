import re
from dataclasses import dataclass
from pathlib import Path

from fleet_tools import agents_md

WORKFLOWS = ".github/workflows"
PIN = re.compile(r"^[ \t]*(?:-[ \t]*)?uses:[ \t]*AnthonyPluth/fleet/[^@\s]+@(?P<ref>\S+)(?P<rest>.*)$",
                 re.MULTILINE | re.IGNORECASE)
PIN_VERSION = re.compile(r"#\s*(v\d+\.\d+\.\d+)\b")


@dataclass(frozen=True)
class Pin:
    file: str
    ref: str
    version: str | None


def in_text(name: str, text: str) -> list[Pin]:
    found = []
    for pin in PIN.finditer(text):
        version = PIN_VERSION.search(pin.group("rest"))
        found.append(Pin(name, pin.group("ref"), version.group(1) if version else None))
    return found


def find_pins(root: Path) -> list[Pin]:
    return [pin for path in sorted((root / WORKFLOWS).glob("*.y*ml"))
            for pin in in_text(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))]


def pins(root: Path) -> tuple[dict[str, list[str]], list[str]]:
    found: dict[str, list[str]] = {}
    problems = []
    for pin in find_pins(root):
        if pin.version:
            found.setdefault(pin.version, []).append(pin.file)
        else:
            problems.append(f"{pin.file}: the fleet pin @{pin.ref} has no version in a comment (`# vX.Y.Z`)")
    return found, problems


def disagreement(pinned: dict[str, list[str]]) -> str:
    listing = "; ".join(f"{version} in {', '.join(files)}"
                        for version, files in sorted(pinned.items(), key=lambda item: agents_md.version_key(item[0])))
    return f"the fleet pins disagree: {listing}; bump them together (Dependabot's fleet group does)"


def pinned_commit(root: Path, version: str) -> tuple[str | None, list[str]]:
    commits: dict[str, list[str]] = {}
    problems = []
    for pin in find_pins(root):
        if pin.version != version:
            continue
        if agents_md.COMMIT.fullmatch(pin.ref):
            commits.setdefault(pin.ref, []).append(pin.file)
        else:
            problems.append(f"{pin.file}: the fleet pin at {version} is @{pin.ref[:40]}, a ref that can move; pin it by "
                            "full commit SHA (`@<sha>   # vX.Y.Z`)")
    if len(commits) > 1:
        listing = "; ".join(f"{commit} in {', '.join(files)}" for commit, files in sorted(commits.items()))
        problems.append(f"the fleet pins at {version} name more than one commit: {listing}; bump them together "
                        "(Dependabot's fleet group does)")
    if problems:
        return None, problems
    return next(iter(commits), None), []
