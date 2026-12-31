import unittest
from collections.abc import Callable

from fixture.store import Store
from tests.shared import URL


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(URL)
        self.addCleanup(self.store.close)


class TotalTest(Case):
    def test_an_empty_store_has_nothing(self) -> None:
        self.assertEqual(self.store.total(), 0)

    def test_amounts_add_up(self) -> None:
        for amount in ("1.05", "2", "0.5"):
            self.store.add(amount)
        self.assertEqual(self.store.total(), 356 if URL else 355)


class ManyAmountsTest(Case):
    pass


def adds(number: int) -> Callable[[Case], None]:
    def test(self: Case) -> None:
        self.store.add(str(number))
        self.assertEqual(self.store.total(), number * 100)

    return test


for number in range(60):
    setattr(ManyAmountsTest, f"test_{number:02}_is_that_many_hundred_cents", adds(number))
