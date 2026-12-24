from pathlib import Path

from fleet_tools.checks.context import Check, Context, files_named
from fleet_tools.checks.skills import exempt
from fleet_tools.config import ConfigError

KEY = "agents-md-max-bytes"
NAME = "AGENTS.md"
OVERRIDE = "AGENTS.override.md"
ADVICE = ("an agent that stops at its own limit (Codex's project_doc_max_bytes, 32768 by default) never reads the end; move "
          "what only some tasks need into a file it links to (the fleet-agent-instructions skill)")


def by_directory(paths: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in paths:
        directory, _, name = path.rpartition("/")
        if name == OVERRIDE or directory not in found:
            found[directory] = path
    return found


def chain(directory: str, files: dict[str, str]) -> list[str]:
    parts = directory.split("/") if directory else []
    above = ["/".join(parts[:end]) for end in range(len(parts) + 1)]
    return [files[each] for each in above if each in files]


def check_sizes(root: Path, limit: int) -> list[str]:
    files = by_directory([path for path in files_named(root, NAME, OVERRIDE) if not exempt(path, [])])
    if not files:
        return [f"{NAME}: [tool.fleet] {KEY} is set, but there is no {NAME} to measure"]
    problems = []
    for directory in sorted(files):
        read = chain(directory, files)
        sizes = [(root / path).stat().st_size for path in read]
        if sum(sizes) <= limit or sum(sizes[:-1]) > limit:
            continue
        what = f"{read[0]} is" if len(read) == 1 else (f"{' + '.join(read)}, which a session started in {directory} reads "
                                                       "together, are")
        problems.append(f"{what} {sum(sizes)} bytes, over the {limit} that [tool.fleet] {KEY} sets: {ADVICE}")
    return problems


def applies(context: Context) -> bool:
    return context.config.has(KEY)


def run(context: Context) -> list[str]:
    limit = context.config.get(KEY)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ConfigError(f"[tool.fleet] {KEY} must be a positive whole number of bytes")
    return check_sizes(context.root, limit)


CHECK = Check("agents-md-size", "AGENTS.md within its size limit", applies, run)
