import re
from dataclasses import dataclass
from typing import Any

from fleet_tools import config

WORKFLOWS = "workflows"
REVIEW = "review"
SECURITY = "security"
PLAIN = re.compile(r"[ -~]*")
EXPRESSION = "${{"


@dataclass(frozen=True)
class Text:
    pattern: re.Pattern[str]
    takes: str
    several: bool = False
    required: bool = False

    def check(self, table: str, key: str, value: str) -> str:
        if EXPRESSION in value or not PLAIN.fullmatch(value) or not self.pattern.fullmatch(value):
            raise config.ConfigError(f"[tool.fleet.{table}] {key}: {value[:60]!r} isn't {self.takes}")
        return value


def segments(more: str = "") -> str:
    segment = rf"(?!\.\.?(?:/|\Z))[A-Za-z0-9._{more}-]+"
    return rf"(?!-){segment}(?:/{segment})*"


PATH = re.compile(rf"{segments()}/?")
FILE = re.compile(segments())
GLOB = re.compile(rf"!?{segments('*?')}")
PATH_TAKES = "a file, or a directory with a / at its end, from the repository's root (frontend/src/)"
FILE_TAKES = "one file's path from the repository's root"

TABLES: dict[str, dict[str, Text]] = {
    WORKFLOWS: {
        "own": Text(re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.ya?ml"), "the name of a file in .github/workflows/ (preview.yml)", several=True),
        "runner-variable": Text(re.compile(r"[A-Za-z_][A-Za-z0-9_]*"), "the name of a repository variable (RUNS_ON)"),
    },
    REVIEW: {
        "generated": Text(FILE, f"{FILE_TAKES} (docs/openapi.json)", several=True),
        "second-review-paths": Text(GLOB, "a glob that matches files from the repository's root (app/mcp_*.py, .semgrep/**, !docs/**)", several=True),
    },
    SECURITY: {
        "code-paths": Text(PATH, PATH_TAKES, several=True, required=True),
        "semgrep-paths": Text(PATH, PATH_TAKES, several=True, required=True),
        "image-paths": Text(PATH, PATH_TAKES, several=True),
        "image-ignore-file": Text(FILE, f"{FILE_TAKES} (.trivyignore.yaml)"),
    },
}
SWITCHES: dict[str, tuple[str, ...]] = {
    SECURITY: ("sarif-upload", "fail-on-findings", "scorecard"),
}


@dataclass(frozen=True)
class Workflows:
    own: tuple[str, ...]
    runner_variable: str | None


@dataclass(frozen=True)
class Review:
    generated: tuple[str, ...]
    second_review_paths: tuple[str, ...]


@dataclass(frozen=True)
class Security:
    code_paths: tuple[str, ...]
    semgrep_paths: tuple[str, ...]
    image_paths: tuple[str, ...]
    image_ignore_file: str | None
    sarif_upload: bool | None
    fail_on_findings: bool | None
    scorecard: bool | None


@dataclass(frozen=True)
class Settings:
    workflows: Workflows
    review: Review
    security: Security | None


def keys(table: str) -> tuple[str, ...]:
    return (*TABLES[table], *SWITCHES.get(table, ()))


def section(conf: config.Config, table: str) -> dict[str, Any]:
    found = conf.section(table)
    unknown = sorted(set(found) - set(keys(table)))
    if unknown:
        raise config.ConfigError(f"[tool.fleet.{table}] has unknown key(s) {', '.join(map(repr, unknown))}; it takes {', '.join(keys(table))}")
    missing = [key for key, kind in TABLES[table].items() if kind.required and found.get(key) in (None, [])]
    if missing and conf.has(table):
        raise config.ConfigError(f"[tool.fleet.{table}] needs {' and '.join(missing)}")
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


def switch(found: dict[str, Any], table: str, key: str) -> bool | None:
    value = found.get(key)
    if value is not None and not isinstance(value, bool):
        raise config.ConfigError(f"[tool.fleet.{table}] {key} must be true or false")
    return value


def workflows(conf: config.Config) -> Workflows:
    found = section(conf, WORKFLOWS)
    return Workflows(own=texts(found, WORKFLOWS, "own"), runner_variable=text(found, WORKFLOWS, "runner-variable"))


def review(conf: config.Config) -> Review:
    found = section(conf, REVIEW)
    return Review(generated=texts(found, REVIEW, "generated"), second_review_paths=texts(found, REVIEW, "second-review-paths"))


def security(conf: config.Config) -> Security | None:
    found = section(conf, SECURITY)
    if not conf.has(SECURITY):
        return None
    return Security(code_paths=texts(found, SECURITY, "code-paths"), semgrep_paths=texts(found, SECURITY, "semgrep-paths"),
                    image_paths=texts(found, SECURITY, "image-paths"), image_ignore_file=text(found, SECURITY, "image-ignore-file"),
                    sarif_upload=switch(found, SECURITY, "sarif-upload"), fail_on_findings=switch(found, SECURITY, "fail-on-findings"),
                    scorecard=switch(found, SECURITY, "scorecard"))


def load(conf: config.Config) -> Settings:
    return Settings(workflows=workflows(conf), review=review(conf), security=security(conf))
