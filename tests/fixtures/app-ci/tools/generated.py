import inspect
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fixture import money, store  # noqa: E402

GENERATED = {
    "feature-map": lambda: [name for name, _ in inspect.getmembers(store.Store, inspect.isfunction) if not name.startswith("_")],
    "api-contract": lambda: {"cents": str(inspect.signature(money.cents))},
}


def main(name: str, *options: str) -> int:
    path = ROOT / "docs" / f"{name}.json"
    text = json.dumps(GENERATED[name](), indent=2) + "\n"
    if options != ("--check",):
        path.write_text(text, encoding="utf-8")
        return 0
    try:
        current = path.read_text(encoding="utf-8")
    except FileNotFoundError, UnicodeDecodeError:
        current = ""
    if current != text:
        print(f"docs/{name}.json is out of date: run python tools/generated.py {name}", file=sys.stderr)
        return 1
    print(f"docs/{name}.json is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
