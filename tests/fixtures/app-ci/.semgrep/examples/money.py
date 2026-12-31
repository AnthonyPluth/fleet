from fixture.money import cents


def total(amount: str) -> int:
    # ok: fixture-no-float-money
    return cents(amount)


def rounded(amount: str) -> float:
    # ruleid: fixture-no-float-money
    return float(amount)
