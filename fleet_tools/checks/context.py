import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from fleet_tools.config import Config


@dataclass(frozen=True)
class Commits:
    base: str
    head: str
    log: list[tuple[str, str]] = field(default_factory=list)

    @property
    def messages(self) -> list[str]:
        return [message for _, message in self.log]


@dataclass(frozen=True)
class PullRequest:
    body: str
    author: str
    draft: bool


@dataclass(frozen=True)
class Context:
    root: Path
    config: Config
    commits: Commits | None = None
    pull_request: PullRequest | None = None


class Advisory(str):
    pass


@dataclass(frozen=True)
class Check:
    name: str
    passed: str
    applies: Callable[[Context], bool]
    run: Callable[[Context], list[str]]


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


def show(root: Path, rev: str, path: str) -> str | None:
    try:
        return git(root, "show", f"{rev}:./{path}")
    except subprocess.CalledProcessError:
        return None


def files_named(root: Path, *names: str) -> list[str]:
    try:
        listing = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
                                 check=True, capture_output=True).stdout.split(b"\0")
        paths = [os.fsdecode(path) for path in listing]
    except (OSError, subprocess.CalledProcessError):
        paths = [path.relative_to(root).as_posix() for name in names for path in root.rglob(name)
                 if ".git" not in path.relative_to(root).parts]
    return sorted({path for path in paths if path.rsplit("/", 1)[-1] in names and (root / path).is_file()})


def relative(root: Path, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()
