"""Who gets what of a payment. Whole piastres only, and the parts always add up."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Split:
    kept: int  # what the penalty takes, for the commission and the payee
    refund: int  # what goes back to the payer
    commission: int
    payee: int


def _share(amount: int, part: int, whole: int) -> int:
    """amount x part / whole, half up."""
    return (2 * amount * part + whole) // (2 * whole)


def split(paid: int, price: int, penalty: int, commission_percent: int) -> Split:
    """Paid is in the charged currency, price and penalty are both in the price's. So the penalty
    counts as a part of the price, and the exchange rate of the day doesn't matter any more."""
    kept = _share(paid, min(price, penalty), price)
    commission, payee = divide(kept, commission_percent)
    return Split(kept=kept, refund=paid - kept, commission=commission, payee=payee)


def divide(kept: int, commission_percent: int) -> tuple[int, int]:
    """(commission, the payee's share) of what is kept."""
    commission = _share(kept, commission_percent, 100)
    return commission, kept - commission
