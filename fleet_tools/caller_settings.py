import re
from dataclasses import dataclass
from typing import Any

from fleet_tools import ci_changes, config

WORKFLOWS = "workflows"
CI = ci_changes.TABLE
DOCS = "docs"
IMAGE = "image"
SCREENSHOTS = "screenshots"
SMOKE = "smoke"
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


@dataclass(frozen=True)
class Number:
    least: int
    most: int

    def check(self, table: str, key: str, value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not self.least <= value <= self.most:
            raise config.ConfigError(f"[tool.fleet.{table}] {key} must be a whole number from {self.least} to {self.most}")
        return value


def segments(more: str = "") -> str:
    segment = rf"(?!\.\.?(?:/|\Z))[A-Za-z0-9._{more}-]+"
    return rf"(?!-){segment}(?:/{segment})*"


PATH = re.compile(rf"{segments()}/?")
FILE = re.compile(segments())
PATH_TAKES = "a file, or a directory with a / at its end, from the repository's root (frontend/src/)"
FILE_TAKES = "one file's path from the repository's root"
TARGET = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
TARGET_TAKES = "the name of a `make` target (docs-build)"

TABLES: dict[str, dict[str, Text]] = {
    WORKFLOWS: {
        "own": Text(re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.ya?ml"), "the name of a file in .github/workflows/ (preview.yml)", several=True),
        "runner-variable": Text(re.compile(r"[A-Za-z_][A-Za-z0-9_]*"), "the name of a repository variable (RUNS_ON)"),
    },
    CI: {
        "python": Text(re.compile(r"3\.[0-9]{1,2}(?:\.[0-9]{1,2})?"), "a version of Python 3 (3.14)"),
        "node-version-file": Text(FILE, f"{FILE_TAKES} (.nvmrc)"),
    },
    DOCS: {
        "paths": Text(PATH, PATH_TAKES, several=True),
        "make-target": Text(TARGET, TARGET_TAKES),
        "npm-lockfiles": Text(FILE, f"{FILE_TAKES} (docs/package-lock.json)", several=True),
        "browser": Text(re.compile(r"chromium|firefox|webkit"), "chromium, firefox or webkit"),
    },
    IMAGE: {
        "name": Text(re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*"), "a lowercase image name, without its owner (runway)", required=True),
    },
    SCREENSHOTS: {
        "dir": Text(PATH, "a directory, from the repository's root (screenshots/)", required=True),
    },
    SMOKE: {
        "name": Text(re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(?: [A-Za-z0-9_-]+)*"), "a workflow's name in letters, digits, spaces, - and _ (Control smoke)",
                     required=True),
        "make-target": Text(TARGET, TARGET_TAKES, required=True),
        "paths": Text(PATH, PATH_TAKES, several=True, required=True),
        "poetry-install-args": Text(re.compile(r"--[a-z]+(?:-[a-z]+)*(?: (?:--)?[a-z0-9][a-z0-9,_-]*)*"), "options of `poetry install` (--only main)"),
        "apt-packages": Text(re.compile(r"[a-z0-9](?:[a-z0-9.+-]*[a-z0-9.+])?"), "the name of a Debian package (libheif1)", several=True),
    },
}
NUMBERS: dict[str, dict[str, Number]] = {
    SMOKE: {"timeout-minutes": Number(1, 360)},
}
READ_ELSEWHERE: dict[str, tuple[str, ...]] = {
    CI: (*ci_changes.PATHS, *ci_changes.SWITCHES),
    SCREENSHOTS: ("names", "verify", "flows"),
}


@dataclass(frozen=True)
class Workflows:
    own: tuple[str, ...]
    runner_variable: str | None


@dataclass(frozen=True)
class Ci:
    python: str | None
    node_version_file: str | None


@dataclass(frozen=True)
class Docs:
    paths: tuple[str, ...]
    make_target: str | None
    npm_lockfiles: tuple[str, ...]
    browser: str | None


@dataclass(frozen=True)
class Image:
    name: str


@dataclass(frozen=True)
class Screenshots:
    dir: str


@dataclass(frozen=True)
class Smoke:
    name: str
    make_target: str
    paths: tuple[str, ...]
    timeout_minutes: int | None
    poetry_install_args: str | None
    apt_packages: tuple[str, ...]


@dataclass(frozen=True)
class Settings:
    workflows: Workflows
    ci: Ci
    docs: Docs | None
    image: Image | None
    screenshots: Screenshots | None
    smoke: Smoke | None


def keys(table: str) -> tuple[str, ...]:
    return (*TABLES[table], *NUMBERS.get(table, {}), *READ_ELSEWHERE.get(table, ()))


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


def needed(found: dict[str, Any], table: str, key: str) -> str:
    value = text(found, table, key)
    assert value is not None
    return value


def texts(found: dict[str, Any], table: str, key: str) -> tuple[str, ...]:
    value = found.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise config.ConfigError(f"[tool.fleet.{table}] {key} must be a list of strings")
    return tuple(TABLES[table][key].check(table, key, entry) for entry in value)


def number(found: dict[str, Any], table: str, key: str) -> int | None:
    return NUMBERS[table][key].check(table, key, found[key]) if key in found else None


def workflows(conf: config.Config) -> Workflows:
    found = section(conf, WORKFLOWS)
    return Workflows(own=texts(found, WORKFLOWS, "own"), runner_variable=text(found, WORKFLOWS, "runner-variable"))


def ci(conf: config.Config) -> Ci:
    found = section(conf, CI)
    return Ci(python=text(found, CI, "python"), node_version_file=text(found, CI, "node-version-file"))


def docs(conf: config.Config) -> Docs | None:
    found = section(conf, DOCS)
    if not conf.has(DOCS):
        return None
    return Docs(paths=texts(found, DOCS, "paths"), make_target=text(found, DOCS, "make-target"),
                npm_lockfiles=texts(found, DOCS, "npm-lockfiles"), browser=text(found, DOCS, "browser"))


def image(conf: config.Config) -> Image | None:
    found = section(conf, IMAGE)
    return Image(name=needed(found, IMAGE, "name")) if conf.has(IMAGE) else None


def screenshots(conf: config.Config) -> Screenshots | None:
    found = section(conf, SCREENSHOTS)
    return Screenshots(dir=needed(found, SCREENSHOTS, "dir")) if conf.has(SCREENSHOTS) else None


def smoke(conf: config.Config) -> Smoke | None:
    found = section(conf, SMOKE)
    if not conf.has(SMOKE):
        return None
    return Smoke(name=needed(found, SMOKE, "name"), make_target=needed(found, SMOKE, "make-target"), paths=texts(found, SMOKE, "paths"),
                 timeout_minutes=number(found, SMOKE, "timeout-minutes"), poetry_install_args=text(found, SMOKE, "poetry-install-args"),
                 apt_packages=texts(found, SMOKE, "apt-packages"))


def load(conf: config.Config) -> Settings:
    return Settings(workflows=workflows(conf), ci=ci(conf), docs=docs(conf), image=image(conf), screenshots=screenshots(conf), smoke=smoke(conf))
