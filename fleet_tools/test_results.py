import importlib
import json
import os
import re
import time
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from types import TracebackType
from typing import Any, TypeAlias

NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
MESSAGE_LENGTH = 200
WORST_FIRST = ("error", "failure", "success", "skipped")

ExcInfo: TypeAlias = tuple[type[BaseException], BaseException, TracebackType] | tuple[None, None, None]


def class_name(test: unittest.TestCase) -> str:
    return f"{type(test).__module__}.{type(test).__qualname__}"


def method_name(test: unittest.TestCase) -> str:
    return str(getattr(test, "_testMethodName", test))


def xml_text(text: str) -> str:
    return NOT_XML.sub("?", text)


class JUnitResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cases: list[ET.Element] = []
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
        case = ET.Element("testcase", classname=class_name(test), name=xml_text(method_name(test)), time=f"{seconds:.3f}")
        worst = min((kind for kind, _ in outcomes), key=WORST_FIRST.index)
        if worst != "success":
            wanted = ("skipped",) if worst == "skipped" else ("error", "failure")
            text = xml_text("\n".join(text for kind, text in outcomes if kind in wanted))
            ET.SubElement(case, worst, message=text.splitlines()[0][:MESSAGE_LENGTH] if text else "").text = text
        self._cases.append(case)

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
        self._record(test, "skipped", reason)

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
        counts = {plural: str(sum(case.find(kind) is not None for case in self._cases))
                  for plural, kind in (("failures", "failure"), ("errors", "error"), ("skipped", "skipped"))}
        suite = ET.Element("testsuite", {"name": os.environ.get("JUNIT_SUITE") or "tests", "tests": str(len(self._cases)), **counts})
        suite.extend(self._cases)
        Path(directory).mkdir(parents=True, exist_ok=True)
        ET.ElementTree(suite).write(Path(directory) / f"{uuid.uuid4().hex}.xml", encoding="utf-8", xml_declaration=True)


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
