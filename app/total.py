"""Payment total for one cart.

The payment endpoint does not add up prices. It asks this service for a
single amount and a single currency, then charges that result.
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CartItem, Product


class EmptyCartError(Exception):
    """The cart has no lines, so there is nothing to total."""


class MixedCurrencyError(Exception):
    """The cart lines are not all in the same currency."""


@dataclass(frozen=True)
class CartTotal:
    amount: Decimal
    currency: str


def calculate_cart_total(session: Session, cart_id: UUID) -> CartTotal:
    """Sum quantity * unit_price for the cart.

    unit_price is stored on the cart line so a later product price change
    does not change this checkout. Currency is read from the product.
    CHAR columns can come back space-padded, so the currency is stripped
    before it is compared or returned.
    """
    rows = session.execute(
        select(CartItem.quantity, CartItem.unit_price, Product.currency)
        .join(Product, Product.id == CartItem.product_id)
        .where(CartItem.cart_id == cart_id)
    ).all()
    if not rows:
        raise EmptyCartError

    currencies = {currency.strip() for _, _, currency in rows}
    if len(currencies) != 1:
        raise MixedCurrencyError

    amount = sum(
        (Decimal(quantity) * unit_price for quantity, unit_price, _ in rows),
        Decimal("0.00"),
    )
    # Money is NUMERIC(12, 2). Keep two decimal places, never a float.
    return CartTotal(amount=amount.quantize(Decimal("0.01")), currency=currencies.pop())
