import json
import re
import subprocess
from pathlib import Path
from typing import Any

REMOTE = re.compile(r"[:/]([^/:\s]+)/([^/\s]+?)(?:\.git)?/?$")
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
STATUS = re.compile(r"\bHTTP (\d{3})\b")
SHA = re.compile(r"^[0-9a-f]{40}$")


class GhError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def documents(text: str) -> list[Any]:
    decoder = json.JSONDecoder()
    found: list[Any] = []
    index = 0
    text = text.strip()
    while index < len(text):
        document, index = decoder.raw_decode(text, index)
        found.append(document)
        while index < len(text) and text[index].isspace():
            index += 1
    return found


def combine(left: Any, right: Any) -> Any:
    if isinstance(left, list) and isinstance(right, list):
        return left + right
    if isinstance(left, dict) and isinstance(right, dict):
        return {key: combine(left[key], right[key]) if key in left and key in right else right.get(key, left.get(key))
                for key in {**left, **right}}
    return right


def api(path: str, *, method: str = "GET", fields: dict[str, str | int] | None = None, body: Any = None,
        paginate: bool = False, raw: bool = False) -> Any:
    argv = ["gh", "api", path]
    if method != "GET":
        argv += ["-X", method]
    if paginate:
        argv.append("--paginate")
    for key, value in (fields or {}).items():
        argv += ["-F" if isinstance(value, int) else "-f", f"{key}={value}"]
    if body is not None:
        argv += ["--input", "-"]
    try:
        done = subprocess.run(argv, input=None if body is None else json.dumps(body), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False)
    except FileNotFoundError:
        raise GhError("gh isn't installed (it is GitHub's CLI, signed in with `gh auth login` or GH_TOKEN)") from None
    if done.returncode != 0:
        message = " ".join((done.stderr or done.stdout).split())[:300]
        found = STATUS.search(message)
        raise GhError(f"`gh api {path}` ({method}) failed: {message}", int(found.group(1)) if found else None)
    if raw:
        return done.stdout
    try:
        pages = documents(done.stdout)
    except ValueError:
        raise GhError(f"`gh api {path}` ({method}) answered something that isn't JSON") from None
    merged: Any = None
    for index, page in enumerate(pages):
        merged = page if index == 0 else combine(merged, page)
    return merged


def repository(root: Path, given: str | None = None) -> str:
    if given is not None:
        if not REPOSITORY.match(given):
            raise GhError(f"--repo {given[:100]!r} isn't OWNER/NAME")
        return given
    try:
        done = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True, check=False)
    except OSError as error:
        raise GhError(f"can't run git: {error}") from None
    found = REMOTE.search(done.stdout.strip()) if done.returncode == 0 else None
    if not found:
        raise GhError("can't tell the repository from `git remote get-url origin`; pass --repo OWNER/NAME")
    return f"{found.group(1)}/{found.group(2)}"


def is_bot(login: object, kind: object) -> bool:
    return kind == "Bot" or (isinstance(login, str) and login.endswith("[bot]"))
