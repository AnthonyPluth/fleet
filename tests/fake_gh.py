import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fleet_tools import cli

FAKES = Path(__file__).resolve().parent / "fakes" / "security"
REPO = "example/app"
SHA = "0123456789abcdef0123456789abcdef01234567"


class Fake:
    def __init__(self, test: unittest.TestCase) -> None:
        directory = tempfile.TemporaryDirectory()
        test.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.answers = self.directory / "answers.json"
        self.log = self.directory / "log.jsonl"

    def main(self, answers: dict[str, Any], *argv: str) -> tuple[int, str, str]:
        self.answers.write_text(json.dumps(answers), encoding="utf-8")
        environment = {"PATH": f"{FAKES}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_ANSWERS": str(self.answers),
                       "FAKE_GH_LOG": str(self.log), "GH_TOKEN": "fake"}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, environment), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line]
