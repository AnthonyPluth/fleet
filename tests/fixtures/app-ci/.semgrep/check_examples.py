import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARK = re.compile(r"^\s*# ruleid: ", re.MULTILINE)


def main(semgrep: list[str]) -> int:
    example = HERE / "examples" / "money.py"
    source = example.read_text(encoding="utf-8")
    expected = [source.count("\n", 0, mark.end()) + 2 for mark in MARK.finditer(source)]
    found = subprocess.run([*semgrep, "scan", "--metrics=off", "--disable-version-check", "--quiet", "--json", "--config",
                            str(HERE / "fixture.yml"), str(example)], capture_output=True, text=True, check=True)
    lines = [result["start"]["line"] for result in json.loads(found.stdout)["results"]]
    if lines != expected or not expected:
        print(f"examples/money.py: the rules flag line(s) {lines}, and the examples expect {expected}")
        return 1
    print("The rules and their examples agree.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
