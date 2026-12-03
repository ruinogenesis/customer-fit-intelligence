"""Taking payment for an order (T603), and refunding it (T606): one small
interface, and a sandbox.

The sandbox takes no money and needs no account or keys. The app offers
two test cards: SANDBOX_CARD, which the sandbox approves, and
DECLINED_CARD, which it declines, so both paths can be tried on any
device. A payment provider (Stripe or Omise) replaces it once D1 and D2
settle who takes the money; POST /orders stays the same.
"""

from dataclasses import dataclass
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

SANDBOX_CARD = "sandbox_card"
DECLINED_CARD = "sandbox_declined_card"
CARDS: tuple[str, ...] = (SANDBOX_CARD, DECLINED_CARD)

# Where the sandbox's charge ids come from: the same order and card, the
# same id.
_CHARGES = uuid5(NAMESPACE_URL, "https://cfi.invalid/sandbox/charges")

# Where the sandbox's refund ids come from: the same charge and reference,
# the same id.
_REFUNDS = uuid5(NAMESPACE_URL, "https://cfi.invalid/sandbox/refunds")


@dataclass(frozen=True)
class Charge:
    """What a gateway said about one charge."""

    approved: bool
    charge_id: str


@dataclass(frozen=True)
class Refund:
    """What a gateway said about one refund."""

    refund_id: str


class Payments(Protocol):
    gateway: str

    def charge(self, amount: int, card: str, reference: str) -> Charge:
        """Charge amount satang to card, once per reference and card.

        reference is the order: charging it to the same card again answers
        as the first time did and takes nothing more, as a provider's
        idempotency key does. After a decline, the customer may try the
        same order with another card.
        """
        ...

    def refund(self, charge_id: str, amount: int, reference: str) -> Refund:
        """Give amount satang of charge_id back to its card, once per
        reference: refunding the same reference again answers as the first
        time did and gives back nothing more (T606)."""
        ...


class SandboxPayments:
    """Approves every charge but one to DECLINED_CARD, and every refund;
    moves no money."""

    gateway = "sandbox"

    def charge(self, amount: int, card: str, reference: str) -> Charge:
        if amount <= 0:
            raise ValueError("A charge must be for more than nothing.")
        if card not in CARDS:
            raise ValueError(f"The sandbox has no card {card!r}.")
        charge_id = f"sandbox_{uuid5(_CHARGES, f'{reference}:{card}').hex}"
        return Charge(approved=card != DECLINED_CARD, charge_id=charge_id)

    def refund(self, charge_id: str, amount: int, reference: str) -> Refund:
        if amount <= 0:
            raise ValueError("A refund must be for more than nothing.")
        refund_id = f"sandbox_refund_{uuid5(_REFUNDS, f'{charge_id}:{reference}').hex}"
        return Refund(refund_id)
