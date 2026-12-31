import argparse
import contextlib
import importlib
import json
import os
import sys
import unittest
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from fleet_tools import config

HELP = ("split an app's unittest suite over CI's runners by class, on measured seconds: run one shard through unittest-parallel, "
        "prove that the shards that ran chose every test exactly once, and write the weights file from a run's timings")
SECONDS_PER_UNKNOWN_TEST = 0.5
SECONDS_PER_TEST_OVERHEAD = 0.05
SECONDS_PER_CLASS_OVERHEAD = 0.1
FEWEST_JOBS = 4
MOST_JOBS = 16
CHECKED_TOTALS = range(1, 13)
PROBLEMS_SHOWN = 20
WORST_STATUS = 255
START_DIRECTORY = "tests"

Discover = Callable[..., unittest.TestSuite]


class NoTests(Exception):
    pass


@dataclass(frozen=True)
class Part:
    key: str
    weight: float
    suite: unittest.TestSuite


def class_suites(suite: unittest.TestSuite) -> Iterator[unittest.TestSuite]:
    if any(isinstance(item, unittest.TestCase) for item in suite):
        yield suite
        return
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from class_suites(item)


def suite_cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from suite_cases(item)
        else:
            yield item


def class_name(suite: unittest.TestSuite) -> str:
    first = type(next(suite_cases(suite)))
    return f"{first.__module__}.{first.__qualname__}"


def case_ids(suites: Iterable[unittest.TestSuite]) -> Counter[str]:
    return Counter(case.id() for suite in suites for case in suite_cases(suite))


def numbered(names: Iterable[str]) -> list[str]:
    seen: Counter[str] = Counter()
    out = []
    for name in names:
        seen[name] += 1
        out.append(name if seen[name] == 1 else f"{name}#{seen[name]}")
    return out


def class_weight(name: str, tests: int, weights: dict[str, float]) -> float:
    measured = weights.get(name, tests * SECONDS_PER_UNKNOWN_TEST)
    return measured + tests * SECONDS_PER_TEST_OVERHEAD + SECONDS_PER_CLASS_OVERHEAD


def assign(weighted: dict[str, float], total: int) -> dict[str, int]:
    loads = [0.0] * total
    owner: dict[str, int] = {}
    for key, weight in sorted(weighted.items(), key=lambda item: (-item[1], item[0])):
        lightest = min(range(total), key=lambda index: (loads[index], index))
        loads[lightest] += weight
        owner[key] = lightest
    return owner


def deal(suite: unittest.TestSuite, total: int, weights: dict[str, float], split_from: int) -> list[list[Part]]:
    classes = [part for part in class_suites(suite) if part.countTestCases()]
    parts = [Part(key, class_weight(class_name(part), part.countTestCases(), weights), part)
             for key, part in zip(numbered(map(class_name, classes)), classes, strict=True)]
    split: dict[str, list[tuple[str, unittest.TestCase]]] = {}
    weighted: dict[str, float] = {}
    for part in parts:
        cases = list(suite_cases(part.suite))
        if split_from and len(cases) >= split_from:
            split[part.key] = list(zip(numbered(f"{part.key}: {case.id()}" for case in cases), cases, strict=True))
            weighted.update((name, part.weight / len(cases)) for name, _ in split[part.key])
        else:
            weighted[part.key] = part.weight
    owner = assign(weighted, total)
    shards: list[list[Part]] = [[] for _ in range(total)]
    for part in parts:
        if part.key not in split:
            shards[owner[part.key]].append(part)
            continue
        shares: dict[int, list[unittest.TestCase]] = defaultdict(list)
        for name, case in split[part.key]:
            shares[owner[name]].append(case)
        for index, share in shares.items():
            weight = part.weight * len(share) / len(split[part.key])
            shards[index].append(Part(part.key, weight, unittest.TestSuite(share)))
    return [sorted(shard, key=lambda part: (-part.weight, part.key)) for shard in shards]


def plan(suite: unittest.TestSuite, total: int, weights: dict[str, float], split_from: int) -> list[list[unittest.TestSuite]]:
    return [[part.suite for part in shard] for shard in deal(suite, total, weights, split_from)]


def describe(suite: unittest.TestSuite, total: int, weights: dict[str, float], split_from: int) -> list[str]:
    return [f"shard {index}: {len(shard)} classes, {sum(part.suite.countTestCases() for part in shard)} tests, "
            f"about {sum(part.weight for part in shard):.0f} test-seconds, "
            f"longest class {max((part.weight for part in shard), default=0.0):.0f}s"
            for index, shard in enumerate(deal(suite, total, weights, split_from), 1)]


def load_weights(path: Path | None) -> dict[str, float]:
    if path is None:
        return {}
    try:
        return {str(name): float(seconds) for name, seconds in json.loads(path.read_text(encoding="utf-8")).items()}
    except FileNotFoundError:
        print(f"No weights file at {path}: each class counts by its number of tests", file=sys.stderr)
        return {}
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise config.ConfigError(f"{path} isn't a weights file, a JSON object of classes and their seconds: {error}") from None


def write_weights(directory: Path, destination: Path) -> int:
    measured: defaultdict[str, float] = defaultdict(float)
    for path in sorted(directory.glob("**/*.json")):
        try:
            tests = [(f"{test['module']}.{test['class']}", float(test["seconds"]))
                     for test in json.loads(path.read_text(encoding="utf-8"))["tests"]]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise config.ConfigError(f"{path} isn't a timing file: {error!r}") from None
        print(f"{path.name}: {len(tests)} tests, {sum(spent for _, spent in tests):.0f} test-seconds")
        for name, spent in tests:
            measured[name] += spent
    if not measured:
        print(f"fleet shard-tests: no timings in {directory}, so {destination} is left as it is", file=sys.stderr)
        return 1
    text = json.dumps({name: round(spent, 2) for name, spent in measured.items()}, indent=0, sort_keys=True)
    destination.write_text(text + "\n", encoding="utf-8")
    print(f"{len(measured)} classes, {sum(measured.values()):.0f} test-seconds in {destination}")
    return 0


def write_shard_ids(directory: Path, index: int, total: int, discovered: list[str], selected: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    record = {"index": index, "total": total, "discovered": discovered, "selected": selected}
    (directory / f"shard-{index}.json").write_text(json.dumps(record, indent=0) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Record:
    total: int
    discovered: Counter[str]
    selected: Counter[str]


def read_records(directory: Path) -> tuple[dict[int, Record], list[str]]:
    records: dict[int, Record] = {}
    problems: list[str] = []
    for path in sorted(directory.glob("**/shard-*.json")):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
            index = int(found["index"])
            record = Record(int(found["total"]), Counter(found["discovered"]), Counter(found["selected"]))
        except (OSError, ValueError, KeyError, TypeError) as error:
            problems.append(f"{path.name}: unreadable ({error!r})")
            continue
        if path.stem != f"shard-{index}":
            problems.append(f"{path.name}: says it is shard {index}")
        elif index in records:
            problems.append(f"{path.name}: a second file for shard {index}")
        else:
            records[index] = record
    if not records and not problems:
        problems.append(f"no shard files in {directory}")
    return records, problems


def covered(directory: Path, total: int) -> list[str]:
    records, problems = read_records(directory)
    if not records:
        return problems
    totals = sorted({record.total for record in records.values()})
    if len(totals) > 1:
        problems.append(f"the shards disagree on the total: {totals}")
    elif totals != [total]:
        problems.append(f"the shard files say there are {totals[0]} shards, not {total}")
    problems += [f"shard {index} of {total} wrote no file" for index in range(1, total + 1) if index not in records]
    problems += [f"shard {index} is outside 1..{total}" for index in sorted(records) if not 1 <= index <= total]
    first = min(records)
    reference = records[first].discovered
    selected: Counter[str] = Counter()
    for index, record in sorted(records.items()):
        selected.update(record.selected)
        if record.discovered != reference:
            differing = sorted(set(record.discovered.items()) ^ set(reference.items()))
            problems.append(f"shard {index} discovered different tests than shard {first}, e.g. {[name for name, _ in differing[:3]]}")
    return problems + [f"{name}: discovered {reference[name]} time(s), chosen {selected[name]} time(s) across the shards"
                       for name in sorted(reference | selected) if reference[name] != selected[name]]


@contextlib.contextmanager
def choosing(choose: Callable[[unittest.TestSuite], unittest.TestSuite]) -> Iterator[None]:
    original: Discover = unittest.TestLoader.discover

    def discover(self: unittest.TestLoader, *args: Any, **kwargs: Any) -> unittest.TestSuite:
        unittest.TestLoader.discover = original  # type: ignore[method-assign]
        return choose(original(self, *args, **kwargs))

    unittest.TestLoader.discover = discover  # type: ignore[method-assign]
    try:
        yield
    finally:
        unittest.TestLoader.discover = original  # type: ignore[method-assign]


def select(suite: unittest.TestSuite, index: int, total: int, weights: dict[str, float], split_from: int) -> unittest.TestSuite:
    if not suite.countTestCases():
        raise NoTests(f"no tests found, so none to split over {total} shards")
    selected = unittest.TestSuite(plan(suite, total, weights, split_from)[index - 1])
    if not selected.countTestCases():
        raise NoTests(f"shard {index} of {total} has no tests: lower the number of shards")
    return selected


def exit_status(code: object) -> int:
    if code is None:
        return 0
    if not isinstance(code, int):
        print(code, file=sys.stderr)
        return 1
    return min(code, WORST_STATUS) if code >= 0 else 1


def run_shard(index: int, total: int, arguments: list[str], weights: dict[str, float], split_from: int, ids_dir: Path | None) -> int:
    chosen: list[unittest.TestSuite] = []

    def choose(suite: unittest.TestSuite) -> unittest.TestSuite:
        selected = select(suite, index, total, weights, split_from)
        chosen.append(selected)
        print(f"Shard {index} of {total}: {selected.countTestCases()} of {suite.countTestCases()} tests", file=sys.stderr)
        if ids_dir is not None:
            write_shard_ids(ids_dir, index, total, sorted(case_ids([suite]).elements()), sorted(case_ids([selected]).elements()))
        return selected

    try:
        parallel = importlib.import_module("unittest_parallel.main")
    except ModuleNotFoundError as error:
        raise config.ConfigError(f"{sys.executable} has no {error.name}: run this with the app's own Python") from None
    status = 0
    with choosing(choose):
        try:
            parallel.main(arguments)
        except NoTests as error:
            print(error, file=sys.stderr)
            return 1
        except SystemExit as stop:
            status = exit_status(stop.code)
    if status == 0 and not chosen:
        print(f"shard {index} of {total} ended before it chose any tests", file=sys.stderr)
        return 1
    return status


def find_tests(loader: unittest.TestLoader) -> unittest.TestSuite:
    return loader.discover(START_DIRECTORY, top_level_dir=".")


def verify(everything: Counter[str], total: int, weights: dict[str, float], split_from: int) -> list[str]:
    problems = []
    union: Counter[str] = Counter()
    for index in range(1, total + 1):
        choose = partial(select, index=index, total=total, weights=weights, split_from=split_from)
        try:
            with choosing(choose):
                union.update(case_ids([find_tests(unittest.TestLoader())]))
        except NoTests as error:
            problems.append(str(error))
    return problems + [f"{name}: discovered {everything[name]} time(s), run {union[name]} time(s) across {total} shards"
                       for name in sorted(everything | union) if everything[name] != union[name]]


def check_shards(totals: Sequence[int], weights: dict[str, float], split_from: int) -> int:
    loader = unittest.TestLoader()
    suite = find_tests(loader)
    if loader.errors:
        for problem in loader.errors:
            print(problem, file=sys.stderr)
        print(f"fleet shard-tests: {len(loader.errors)} test module(s) can't be imported by {sys.executable}, so their tests are unknown",
              file=sys.stderr)
        return 1
    if not suite.countTestCases():
        print(f"fleet shard-tests: no tests found in {START_DIRECTORY}/", file=sys.stderr)
        return 1
    everything = case_ids([suite])
    failed = False
    for total in totals:
        problems = verify(everything, total, weights, split_from)
        show(f"{total} shards: every test runs exactly once", f"{total} shards: FAILED", problems)
        failed = failed or bool(problems)
    print("\n".join(describe(suite, max(totals), weights, split_from)))
    return 1 if failed else 0


def show(passed: str, failed: str, problems: list[str]) -> None:
    print(failed if problems else passed)
    for problem in problems[:PROBLEMS_SHOWN]:
        print(f"  {problem}")
    if len(problems) > PROBLEMS_SHOWN:
        print(f"  and {len(problems) - PROBLEMS_SHOWN} more")


def jobs(cpus: int) -> int:
    return max(FEWEST_JOBS, min(MOST_JOBS, cpus))


def cpus() -> int:
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or FEWEST_JOBS


def enter(root: Path) -> None:
    if not root.is_dir():
        raise config.ConfigError(f"--root {root} isn't a directory")
    os.chdir(root)
    sys.path.insert(0, str(Path.cwd()))


def run_command(args: argparse.Namespace) -> int:
    if args.index > args.total:
        raise config.ConfigError(f"INDEX runs from 1 to TOTAL, and {args.index} is over {args.total}")
    enter(args.root)
    return run_shard(args.index, args.total, args.arguments, load_weights(args.weights), args.split_from, args.ids_dir)


def check_command(args: argparse.Namespace) -> int:
    enter(args.root)
    return check_shards(args.totals or CHECKED_TOTALS, load_weights(args.weights), args.split_from)


def covered_command(args: argparse.Namespace) -> int:
    problems = covered(args.directory, args.total)
    show("every shard found the same tests and every test was chosen by exactly one shard", "FAILED", problems)
    return 1 if problems else 0


def weights_command(args: argparse.Namespace) -> int:
    return write_weights(args.directory, args.to)


def jobs_command(args: argparse.Namespace) -> int:
    print(jobs(cpus()))
    return 0


def whole(least: int) -> Callable[[str], int]:
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} isn't a whole number") from None
        if value < least:
            raise argparse.ArgumentTypeError(f"must be {least} or more")
        return value
    return parse


class Parser(argparse.ArgumentParser):
    passes_on = False

    def parse_known_args(self, args: Any = None, namespace: Any = None) -> Any:
        given = list(args or [])
        if not self.passes_on or "--" not in given:
            return super().parse_known_args(given, namespace)
        cut = given.index("--")
        parsed, unknown = super().parse_known_args(given[:cut], namespace)
        parsed.arguments = given[cut + 1:]
        return parsed, unknown


def plan_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, required=True, metavar="DIR",
                        help="the app's checkout: the command changes to it, so every other relative path is read from there")
    parser.add_argument("--weights", type=Path, metavar="FILE",
                        help="the seconds each class takes, as `weights` writes them; without it, or for a class it lacks, the number of tests counts")
    parser.add_argument("--split-from", type=whole(0), default=0, metavar="N",
                        help="deal a class of N tests or more test by test (default 0: never split a class)")


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="action", required=True, metavar="<action>", parser_class=Parser)
    one = commands.add_parser("run", help="run one shard with unittest-parallel, under the app's own Python",
                              usage="%(prog)s INDEX TOTAL --root DIR [--weights FILE] [--split-from N] [--ids-dir DIR] -- ARGUMENTS...")
    one.passes_on = True
    one.add_argument("index", type=whole(1), metavar="INDEX", help="which shard, from 1")
    one.add_argument("total", type=whole(1), metavar="TOTAL", help="how many shards there are")
    plan_options(one)
    one.add_argument("--ids-dir", type=Path, metavar="DIR", help="write shard-INDEX.json there: the tests this shard found and chose")
    one.epilog = "After --, unittest-parallel's own arguments, such as `-t . -s tests --level class -j 4`."
    one.set_defaults(arguments=[], action_run=run_command)
    chosen = commands.add_parser("covered", help="prove from the shards' --ids-dir files that every test was chosen exactly once")
    chosen.add_argument("directory", type=Path, metavar="DIR", help="where the shard-N.json files are, at any depth")
    chosen.add_argument("--total", type=whole(1), required=True, metavar="N", help="how many shards ran")
    chosen.set_defaults(action_run=covered_command)
    check = commands.add_parser("check", help="find the tests in tests/ as each shard's run would, run none, and prove that each count of shards chooses each exactly once")
    check.add_argument("totals", type=whole(1), nargs="*", metavar="TOTALS", help="the counts to prove (default: 1 to 12)")
    plan_options(check)
    check.set_defaults(action_run=check_command)
    weights = commands.add_parser("weights", help="write the weights file from the files the TimingResult class wrote")
    weights.add_argument("directory", type=Path, metavar="TIMINGS_DIR", help="where the timing files are, at any depth")
    weights.add_argument("--to", type=Path, required=True, metavar="FILE", help="the weights file to write")
    weights.set_defaults(action_run=weights_command)
    count = commands.add_parser("jobs", help=f"print how many test processes suit this machine: its CPUs, from {FEWEST_JOBS} to {MOST_JOBS}")
    count.set_defaults(action_run=jobs_command)


def run(args: argparse.Namespace) -> int:
    action: Callable[[argparse.Namespace], int] = args.action_run
    try:
        return action(args)
    except config.ConfigError as error:
        print(f"fleet shard-tests: {error}", file=sys.stderr)
        return 2
