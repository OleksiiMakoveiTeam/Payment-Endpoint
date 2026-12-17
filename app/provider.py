"""Mock stand-in for the external card provider.

The shop already stores a provider_token per saved card. This function is
the only place that "charges" it. Swap it for a real client later without
changing the payment steps.
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4


@dataclass(frozen=True)
class ChargeResult:
    """What the provider says back. Exactly one of the two fields is set."""

    provider_reference: str | None = None
    failure_reason: str | None = None


def charge_card(provider_token: str, amount: Decimal, currency: str) -> ChargeResult:
    """Accept every token except one that contains the lowercase text 'fail'.

    amount and currency are part of the charge request. This mock does not
    use them; a real provider would. No network call is made.
    """
    del amount, currency
    if "fail" in provider_token:
        return ChargeResult(failure_reason="card_declined")
    return ChargeResult(provider_reference=f"ch_{uuid4().hex}")
