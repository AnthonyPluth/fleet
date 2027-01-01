import re
from dataclasses import dataclass
from typing import Any

from fleet_tools import config

WORKFLOWS = "workflows"
PLAIN = re.compile(r"[ -~]*")
EXPRESSION = "${{"
WORKFLOW_NAME = re.compile(r"(?!(?i:null)\Z|[0-9]\S*\Z)[A-Za-z0-9_](?:[A-Za-z0-9 _-]*[A-Za-z0-9_-])?")
NAME_TAKES = "a workflow's name, in letters, digits, spaces, `-` and `_`, and not a number (Docker image)"
GROUP = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9._/ -]*[A-Za-z0-9._/-])?\{0\}(?:[A-Za-z0-9._/ -]*[A-Za-z0-9._/-])?")


@dataclass(frozen=True)
class Text:
    pattern: re.Pattern[str]
    takes: str
    several: bool = False

    def check(self, table: str, key: str, value: str) -> str:
        if EXPRESSION in value or not PLAIN.fullmatch(value) or not self.pattern.fullmatch(value):
            raise config.ConfigError(f"[tool.fleet.{table}] {key}: {value[:60]!r} isn't {self.takes}")
        return value


TABLES: dict[str, dict[str, Text]] = {
    WORKFLOWS: {
        "own": Text(re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.ya?ml"), "the name of a file in .github/workflows/ (preview.yml)", several=True),
        "gate-required": Text(WORKFLOW_NAME, NAME_TAKES, several=True),
        "gate-ignored": Text(WORKFLOW_NAME, NAME_TAKES, several=True),
        "cancel-groups": Text(GROUP, "a concurrency group with one {0} where the pull request's number goes (verify-{0})", several=True),
        "runner-variable": Text(re.compile(r"[A-Za-z_][A-Za-z0-9_]*"), "the name of a repository variable (RUNS_ON)"),
    },
}


@dataclass(frozen=True)
class Workflows:
    own: tuple[str, ...]
    gate_required: tuple[str, ...]
    gate_ignored: tuple[str, ...]
    cancel_groups: tuple[str, ...]
    runner_variable: str | None


@dataclass(frozen=True)
class Settings:
    workflows: Workflows


def section(conf: config.Config, table: str) -> dict[str, Any]:
    found = conf.section(table)
    unknown = sorted(set(found) - set(TABLES[table]))
    if unknown:
        raise config.ConfigError(f"[tool.fleet.{table}] has unknown key(s) {', '.join(map(repr, unknown))}; it takes {', '.join(TABLES[table])}")
    return found


def text(found: dict[str, Any], table: str, key: str) -> str | None:
    value = found.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise config.ConfigError(f"[tool.fleet.{table}] {key} must be a string")
    return TABLES[table][key].check(table, key, value)


def texts(found: dict[str, Any], table: str, key: str) -> tuple[str, ...]:
    value = found.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise config.ConfigError(f"[tool.fleet.{table}] {key} must be a list of strings")
    return tuple(TABLES[table][key].check(table, key, entry) for entry in value)


def load(conf: config.Config) -> Settings:
    found = section(conf, WORKFLOWS)
    return Settings(workflows=Workflows(
        own=texts(found, WORKFLOWS, "own"),
        gate_required=texts(found, WORKFLOWS, "gate-required"),
        gate_ignored=texts(found, WORKFLOWS, "gate-ignored"),
        cancel_groups=texts(found, WORKFLOWS, "cancel-groups"),
        runner_variable=text(found, WORKFLOWS, "runner-variable"),
    ))
