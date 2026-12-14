from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Expense:
    description: str
    paid_by: str
    amount: Decimal  # rupees, two decimal places
    split_among: tuple[str, ...]  # who shares the cost equally (may include the payer)
