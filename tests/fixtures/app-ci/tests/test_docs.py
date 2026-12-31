import unittest
from pathlib import Path

from fixture.money import cents

GUIDE = Path(__file__).resolve().parent.parent / "docs" / "guide.md"


class GuideTest(unittest.TestCase):
    def test_the_guides_example_is_right(self) -> None:
        self.assertIn(f"`1.05` is {cents('1.05')} cents", GUIDE.read_text(encoding="utf-8"))
