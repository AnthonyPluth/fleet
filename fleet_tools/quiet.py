import argparse
import contextlib
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

HELP = ("run a command and print one line when it passes; when it fails, only the lines that say why (unittest, pytest, "
        "vitest, ruff, mypy, eslint, svelte-check, tsc, make), at most --max-lines of them, and the file holding the "
        "full output; exits with the command's code")

MAX_LINES = 150
FALLBACK_LINES = 40
BLOCK_LINES = 60
TAIL_LINES = 5
WIDTH = 400
LABEL_WIDTH = 200

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
SEPARATOR = re.compile(r"^\s*(?:={10,}|-{10,}|⎯{10,}|_{10,}|~{10,})\s*$")
CONTEXT = re.compile(r"^\S+\.\w+(?::\d+:\d+)?$")
NEEDS_CONTEXT = (
    re.compile(r"^\s+\d+:\d+\s+error\s"),
    re.compile(r"^Error: "),
)
LINES = (
    re.compile(r"^FAILED \("),
    re.compile(r"^Ran \d+ tests? in "),
    re.compile(r"^(?:FAILED|ERROR) \S+::"),
    re.compile(r"^=+ .*\b(?:failed|errors?)\b.* =+$"),
    re.compile(r"^E\s{2,}\S"),
    re.compile(r"^_{3,} \S.* _{3,}$"),
    re.compile(r"^\S+\.py:\d+: \w*(?:Error|Exception)\b"),
    re.compile(r"^[^\s:][^:]*:\d+:(?:\d+:)? (?:error|note): "),
    re.compile(r"^Found \d+ errors? in \d+ files?"),
    re.compile(r"^[^\s:][^:]*:\d+:\d+: [A-Z]+\d+ "),
    re.compile(r"^[A-Z]{1,4}\d{2,4} "),
    re.compile(r"^\s*--> \S+:\d+"),
    re.compile(r"^help: "),
    re.compile(r"^Found \d+ errors?\."),
    re.compile(r"^(?:unformatted|Would reformat): "),
    re.compile(r"^\d+ files? would be reformatted"),
    re.compile(r"^\s+\d+:\d+\s+error\s"),
    re.compile(r"^✖ \d+ problems?"),
    re.compile(r"^Error: "),
    re.compile(r"^svelte-check found \d+ errors?"),
    re.compile(r"^\d+ ERROR "),
    re.compile(r"^\s*[\u00d7\u2717]\s"),
    re.compile(r"^\s*→ \S"),
    re.compile(r"^\s*\u276f .*\bfailed\b"),
    re.compile(r"^\s*(?:Test Files|Tests)\s+.*\bfailed\b"),
    re.compile(r"^\S+\(\d+,\d+\): error TS\d+:"),
    re.compile(r"^\S+:\d+:\d+ - error TS\d+:"),
    re.compile(r"^make(?:\[\d+\])?: \*\*\* "),
    re.compile(r"^npm (?:ERR!|error) "),
    re.compile(r"^(?:ERROR|error|fatal)(?:\[[\w-]+\])?: "),
    re.compile(r"##\[error\]"),
)
BLOCKS: tuple[tuple[re.Pattern[str], re.Pattern[str] | None], ...] = (
    (re.compile(r"^(?:FAIL|ERROR): \S+ \("), re.compile(r"^(?:={20,}$|Ran \d+ tests? in )")),
    (re.compile(r"^\s*FAIL\s+\S"), re.compile(r"⎯{3,}")),
    (re.compile(r"^Traceback \(most recent call last\):"), None),
)


@dataclass(frozen=True)
class Result:
    label: str
    code: int
    seconds: float
    output: str

    @property
    def ok(self) -> bool:
        return self.code == 0


def clean(text: str) -> list[str]:
    lines = []
    for line in text.split("\n"):
        line = ANSI.sub("", line.rstrip("\r").rsplit("\r", 1)[-1])
        lines.append(line.rstrip())
    while lines and not lines[-1]:
        lines.pop()
    return lines


def block_end(lines: list[str], start: int, end: re.Pattern[str] | None) -> int:
    stop = min(len(lines), start + BLOCK_LINES)
    for index in range(start + 1, stop):
        if end is None:
            if lines[index] and not lines[index][0].isspace():
                return index + 1
        elif end.search(lines[index]):
            return index
    return stop


def useful(lines: list[str]) -> list[str]:
    keep: set[int] = set()
    context: int | None = None
    for index, line in enumerate(lines):
        if not line.strip():
            context = None
            continue
        block = next(((start, end) for start, end in BLOCKS if start.search(line)), None)
        if block is not None:
            keep.update(range(index, block_end(lines, index, block[1])))
        elif any(pattern.search(line) for pattern in LINES):
            keep.add(index)
            if context is not None and any(pattern.search(line) for pattern in NEEDS_CONTEXT):
                keep.add(context)
        if CONTEXT.match(line):
            context = index
    return [lines[index] for index in sorted(keep) if lines[index].strip() and not SEPARATOR.match(lines[index])]


def excerpt(lines: list[str], max_lines: int, fallback: int = FALLBACK_LINES,
            weak: re.Pattern[str] | None = None) -> list[str]:
    selected = useful(lines)
    note: list[str] = []
    if weak is not None and all(weak.search(line) for line in selected):
        selected = []
    if not selected:
        filled = [line for line in lines if line.strip()]
        selected = filled[-min(fallback, max_lines):]
        if len(filled) > len(selected):
            note = [f"(no known failure pattern; the last {len(selected)} of {len(filled)} lines)"]
    selected = [line if len(line) <= WIDTH else line[:WIDTH] + " …" for line in selected]
    if len(selected) <= max_lines:
        return note + selected
    tail = min(TAIL_LINES, max_lines // 4)
    head = max_lines - tail
    dropped = len(selected) - max_lines
    return [*note, *selected[:head], f"… {dropped} more lines dropped (--max-lines {max_lines}) …",
            *(selected[len(selected) - tail:] if tail else [])]


def seconds(value: float) -> str:
    return f"{value:.1f}s"


def one_line(label: str) -> str:
    line = " ".join(label.split())
    return line if len(line) <= LABEL_WIDTH else line[:LABEL_WIDTH] + " …"


def headline(result: Result) -> str:
    if result.ok:
        return f"ok: {one_line(result.label)} ({seconds(result.seconds)})"
    return f"FAILED (exit {result.code}): {one_line(result.label)} ({seconds(result.seconds)})"


def save(result: Result, lines: list[str]) -> Path:
    words = [word.rstrip("/").rsplit("/", 1)[-1] for word in result.label.split()[:4]]
    slug = re.sub(r"[^A-Za-z0-9]+", "-", "-".join(words)).strip("-")[:30] or "output"
    handle, name = tempfile.mkstemp(prefix=f"fleet-quiet-{slug}-", suffix=".log")
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write("".join(line + "\n" for line in lines))
    return Path(name)


def report(result: Result, max_lines: int = MAX_LINES) -> list[str]:
    if result.ok:
        return [headline(result)]
    lines = clean(result.output)
    shown = excerpt(lines, max_lines)
    try:
        where = f"full output ({len(lines)} lines): {save(result, lines)}"
    except OSError as error:
        where = f"full output not saved: {error}"
    return [headline(result), *shown, where]


def execute(argv: Sequence[str], cwd: Path | None = None, label: str | None = None) -> Result:
    name = label or shlex.join(argv)
    started = time.monotonic()
    try:
        done = subprocess.run(list(argv), cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, check=False)
    except OSError as error:
        code = 127 if isinstance(error, FileNotFoundError) else 126
        return Result(name, code, time.monotonic() - started, f"{argv[0]}: {error.strerror or error}\n")
    code = done.returncode if done.returncode >= 0 else 128 - done.returncode
    return Result(name, code, time.monotonic() - started, done.stdout.decode("utf-8", "replace"))


def capture(label: str, action: Callable[[], int]) -> Result:
    buffer = io.StringIO()
    started = time.monotonic()
    try:
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = action()
    except SystemExit as error:
        code = 0 if error.code is None else error.code if isinstance(error.code, int) else 1
    except Exception:
        buffer.write(traceback.format_exc())
        code = 1
    return Result(label, code, time.monotonic() - started, buffer.getvalue())


def positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} isn't a number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-lines", type=positive, default=MAX_LINES, metavar="N",
                        help=f"print at most N lines of a failure's output (default {MAX_LINES})")
    parser.add_argument("argv", nargs=argparse.REMAINDER, metavar="-- CMD [ARGS...]", help="the command to run")


def run(args: argparse.Namespace) -> int:
    argv = list(args.argv)
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        print("fleet quiet: name the command after --, as in `fleet quiet -- make test`", file=sys.stderr)
        return 2
    result = execute(argv)
    sys.stdout.write("".join(line + "\n" for line in report(result, args.max_lines)))
    return result.code
