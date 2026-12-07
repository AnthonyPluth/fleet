import argparse
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fleet_tools import config, drift, quiet
from fleet_tools.checks import runner

HELP = ("the fast local gate to run before every push: `fleet checks --commits BASE..HEAD`, `fleet drift` and the "
        "commands in the app's [tool.fleet.prepush], each run quietly, one line per step and only the failures' output; "
        "--install-hook makes it git's pre-push hook")

TABLE = "prepush"
DEFAULT_BASE = "origin/main"
HOOK_MARK = "# fleet prepush hook: written by `fleet prepush --install-hook`, which may rewrite it; it never overwrites another hook"
HOOK = f"""#!/bin/sh
{HOOK_MARK}
cd "$(git rev-parse --show-toplevel)" || exit 1
if [ -x tools/fleet ]; then
  exec tools/fleet prepush
fi
if command -v fleet >/dev/null 2>&1; then
  exec fleet prepush
fi
echo "pre-push: neither tools/fleet nor a fleet command is here, so fleet prepush didn't run" >&2
"""


@dataclass(frozen=True)
class Step:
    label: str
    action: Callable[[], quiet.Result]


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)


def default_base(root: Path) -> str:
    found = git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    branch = found.stdout.strip()
    return branch if found.returncode == 0 and branch else DEFAULT_BASE


def commands(conf: config.Config) -> list[str]:
    table = conf.section(TABLE)
    value = table.get("commands", [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise config.ConfigError(f"[tool.fleet.{TABLE}] commands must be a list of commands (non-empty strings)")
    return list(value)


def fleet_step(label: str, configure: Callable[[argparse.ArgumentParser], None],
               run: Callable[[argparse.Namespace], int], argv: list[str]) -> Step:
    parser = argparse.ArgumentParser(prog=label)
    configure(parser)
    args = parser.parse_args(argv)
    return Step(label, lambda: quiet.capture(label, lambda: run(args)))


def shell_step(root: Path, command: str) -> Step:
    return Step(command, lambda: quiet.execute(["sh", "-c", command], cwd=root, label=command))


def steps(root: Path, base: str, extra: list[str]) -> list[Step]:
    return [
        fleet_step(f"fleet checks --commits {base}..HEAD", runner.configure, runner.run,
                   ["--root", str(root), "--commits", f"{base}..HEAD"]),
        fleet_step("fleet drift", drift.configure, drift.run, ["--root", str(root)]),
        *(shell_step(root, command) for command in extra),
    ]


def gate(planned: list[Step], max_lines: int) -> int:
    started = time.monotonic()
    results: list[quiet.Result] = []
    for step in planned:
        result = step.action()
        results.append(result)
        print(quiet.headline(result), flush=True)
    failed = [result for result in results if not result.ok]
    for result in failed:
        print()
        print("\n".join(quiet.report(result, max_lines)))
    took = quiet.seconds(time.monotonic() - started)
    if failed:
        print(f"\nfleet prepush: {len(failed)} of {len(results)} steps failed ({took}): "
              f"{', '.join(result.label for result in failed)}")
        return 1
    print(f"fleet prepush: all {len(results)} steps passed ({took})")
    return 0


def hook_path(root: Path) -> Path:
    found = git(root, "rev-parse", "--git-path", "hooks/pre-push")
    if found.returncode != 0 or not found.stdout.strip():
        raise config.ConfigError(f"{root} isn't in a git repository: {found.stderr.strip()[:200]}")
    return (root / found.stdout.strip()).resolve()


def install_hook(root: Path) -> int:
    path = hook_path(root)
    try:
        existing = path.read_text(encoding="utf-8") if path.exists() else None
    except (OSError, UnicodeDecodeError) as error:
        print(f"fleet prepush: can't read {path} ({type(error).__name__}), so it isn't replaced", file=sys.stderr)
        return 1
    if existing is not None and HOOK_MARK not in existing.splitlines():
        print(f"fleet prepush: {path} is another pre-push hook (it has no `{HOOK_MARK[:20]}…` line), so it isn't "
              "overwritten: call `tools/fleet prepush` from it yourself, or move it away and run --install-hook again",
              file=sys.stderr)
        return 1
    if existing == HOOK:
        print(f"fleet prepush: the pre-push hook is already installed at {path}")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HOOK, encoding="utf-8")
    path.chmod(0o755)
    print(f"fleet prepush: {'updated' if existing is not None else 'installed'} the pre-push hook at {path}")
    return 0


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, help="the app's checkout (default: the nearest pyproject.toml up from here)")
    parser.add_argument("--base", metavar="REF", help="where the branch left (default: origin's default branch, "
                        "refs/remotes/origin/HEAD, else origin/main)")
    parser.add_argument("--max-lines", type=quiet.positive, default=quiet.MAX_LINES, metavar="N",
                        help=f"print at most N lines of each failed step's output (default {quiet.MAX_LINES})")
    parser.add_argument("--install-hook", action="store_true", help="write the git pre-push hook (in the common git "
                        "directory, which every worktree shares) that runs `tools/fleet prepush`, instead of running "
                        "the steps; a pre-push hook fleet didn't write is never overwritten")


def run(args: argparse.Namespace) -> int:
    try:
        root = (args.root or config.find_root(Path.cwd())).resolve()
        if args.install_hook:
            return install_hook(root)
        extra = commands(config.load(root))
        planned = steps(root, args.base or default_base(root), extra)
    except config.ConfigError as error:
        print(f"fleet prepush: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"fleet prepush: {error}", file=sys.stderr)
        return 2
    return gate(planned, args.max_lines)
