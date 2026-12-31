import html
import importlib
import json
import os
import time
import unittest
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, TypeAlias

NOT_XML = {code: "?" for code in (*range(0x20), *range(0xD800, 0xE000), 0xFFFE, 0xFFFF) if chr(code) not in "\t\n\r"}
KEPT_IN_ATTRIBUTES = {ord(char): f"&#{ord(char)};" for char in "\t\n\r"}
MESSAGE_LENGTH = 200
WORST_FIRST = ("error", "failure", "success", "skipped")

ExcInfo: TypeAlias = tuple[type[BaseException], BaseException, TracebackType] | tuple[None, None, None]


def class_name(test: unittest.TestCase) -> str:
    return f"{type(test).__module__}.{type(test).__qualname__}"


def method_name(test: unittest.TestCase) -> str:
    return str(getattr(test, "_testMethodName", test))


def xml_text(text: str) -> str:
    return html.escape(text.translate(NOT_XML))


def xml_attributes(**values: str) -> str:
    return "".join(f' {name}="{xml_text(value).translate(KEPT_IN_ATTRIBUTES)}"' for name, value in values.items())


@dataclass(frozen=True)
class Case:
    classname: str
    name: str
    seconds: float
    outcome: str
    text: str

    def xml(self) -> str:
        case = f"<testcase{xml_attributes(classname=self.classname, name=self.name, time=f'{self.seconds:.3f}')}"
        if self.outcome == "success":
            return f"{case} />"
        message = self.text.splitlines()[0][:MESSAGE_LENGTH] if self.text else ""
        return f"{case}><{self.outcome}{xml_attributes(message=message)}>{xml_text(self.text)}</{self.outcome}></testcase>"


class JUnitResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cases: list[Case] = []
        self._outcomes: list[tuple[str, str]] | None = None
        self._began = 0.0

    def startTest(self, test: unittest.TestCase) -> None:
        self._outcomes = []
        self._began = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test: unittest.TestCase) -> None:
        seconds = time.perf_counter() - self._began
        super().stopTest(test)
        if self._outcomes:
            self._add_case(test, seconds, self._outcomes)
        self._outcomes = None

    def _record(self, test: unittest.TestCase, kind: str, text: str = "") -> None:
        if self._outcomes is None:
            self._add_case(test, 0.0, [(kind, text)])
        else:
            self._outcomes.append((kind, text))

    def _add_case(self, test: unittest.TestCase, seconds: float, outcomes: list[tuple[str, str]]) -> None:
        worst = min((kind for kind, _ in outcomes), key=WORST_FIRST.index)
        wanted = ("skipped",) if worst == "skipped" else ("error", "failure")
        text = "\n".join(text for kind, text in outcomes if kind in wanted)
        self._cases.append(Case(class_name(test), method_name(test), seconds, worst, text))

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self._record(test, "success")

    def addFailure(self, test: unittest.TestCase, err: ExcInfo) -> None:
        super().addFailure(test, err)
        self._record(test, "failure", self.failures[-1][1])

    def addError(self, test: unittest.TestCase, err: ExcInfo) -> None:
        super().addError(test, err)
        self._record(test, "error", self.errors[-1][1])

    def addSubTest(self, test: unittest.TestCase, subtest: unittest.TestCase, err: ExcInfo | None) -> None:
        super().addSubTest(test, subtest, err)
        if err is not None and err[0] is not None:
            failed = issubclass(err[0], test.failureException)
            self._record(test, "failure" if failed else "error", (self.failures if failed else self.errors)[-1][1])

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        self._record(test, "skipped", str(reason))

    def addExpectedFailure(self, test: unittest.TestCase, err: ExcInfo) -> None:
        super().addExpectedFailure(test, err)
        self._record(test, "success")

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        super().addUnexpectedSuccess(test)
        self._record(test, "failure", "unexpected success")

    def stopTestRun(self) -> None:
        super().stopTestRun()
        directory = os.environ.get("JUNIT_DIR")
        if not directory or not self._cases:
            return
        counts = Counter(case.outcome for case in self._cases)
        suite = xml_attributes(name=os.environ.get("JUNIT_SUITE") or "tests", tests=str(len(self._cases)), failures=str(counts["failure"]),
                               errors=str(counts["error"]), skipped=str(counts["skipped"]))
        text = f"<?xml version='1.0' encoding='utf-8'?>\n<testsuite{suite}>{''.join(case.xml() for case in self._cases)}</testsuite>"
        Path(directory).mkdir(parents=True, exist_ok=True)
        (Path(directory) / f"{uuid.uuid4().hex}.xml").write_text(text, encoding="utf-8")


def app_counters() -> tuple[dict[str, float], list[int]]:
    try:
        shared = importlib.import_module("tests.shared")
    except ModuleNotFoundError as error:
        if error.name not in ("tests", "tests.shared"):
            raise
        return {}, [0]
    return getattr(shared, "PHASES", {}), getattr(shared, "ENDED", [0])


class TimingResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._phases, self._ended = app_counters()
        self._timed: list[dict[str, Any]] = []
        self._run_phases, self._run_ended = dict(self._phases), self._ended[0]
        self._test_phases: dict[str, float] = {}
        self._began = 0.0

    def startTest(self, test: unittest.TestCase) -> None:
        self._test_phases = dict(self._phases)
        self._began = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test: unittest.TestCase) -> None:
        seconds = time.perf_counter() - self._began
        super().stopTest(test)
        added = self._added_since(self._test_phases)
        self._timed.append({"module": type(test).__module__, "class": type(test).__qualname__, "test": method_name(test),
                            "seconds": round(seconds, 4), "phases": {name: spent for name, spent in added.items() if spent}})

    def _added_since(self, before: dict[str, float]) -> dict[str, float]:
        return {name: round(spent - before.get(name, 0.0), 4) for name, spent in self._phases.items()}

    def stopTestRun(self) -> None:
        super().stopTestRun()
        directory = os.environ.get("TIMINGS_DIR")
        if not directory or not self._timed:
            return
        data = {"tests": self._timed, "phases": self._added_since(self._run_phases), "ended": self._ended[0] - self._run_ended}
        Path(directory).mkdir(parents=True, exist_ok=True)
        (Path(directory) / f"{uuid.uuid4().hex}.json").write_text(json.dumps(data), encoding="utf-8")
