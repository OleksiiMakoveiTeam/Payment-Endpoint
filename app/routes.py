"""HTTP entry point for starting a cart payment.

The route owns status codes only. pay_for_cart owns the database work and
the provider call.
"""

from decimal import Decimal
from uuid import UUID

from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from app.models import Payment
from app.pay_cart import (
    AlreadyPaid,
    CartEmpty,
    CartNotActive,
    CartNotFound,
    Charge,
    ChargeDeclined,
    MixedCurrency,
    PaymentMethodMissing,
    ProviderError,
    pay_for_cart,
)

# Request problems that do not create a payment row.
# A decline and a provider crash are handled separately because those do
# create a failed payment, and the response body is that payment.
_CLIENT_ERRORS = {
    CartNotFound: (404, "cart_not_found"),
    CartNotActive: (409, "cart_not_active"),
    AlreadyPaid: (409, "already_paid"),
    CartEmpty: (422, "cart_empty"),
    MixedCurrency: (422, "mixed_currency"),
    PaymentMethodMissing: (422, "payment_method_missing"),
}


def register_routes(
    app: Flask,
    session_factory: sessionmaker[Session],
    charge: Charge,
) -> None:
    """Register POST /carts/<cart_id>/payments."""

    @app.post("/carts/<uuid:cart_id>/payments")
    def start_payment(cart_id: UUID):
        """Charge the cart and return the payment, or an error code.

        The request body is ignored. The amount always comes from the total
        service, so a client cannot send a smaller price.
        """
        session = session_factory()
        try:
            try:
                payment = pay_for_cart(session, cart_id, charge)
            except ChargeDeclined as exc:
                return _payment_body(exc.payment), 402
            except ProviderError as exc:
                return _payment_body(exc.payment), 500
            except tuple(_CLIENT_ERRORS) as exc:
                status, code = _CLIENT_ERRORS[type(exc)]
                return {"error": code}, status
            return _payment_body(payment), 201
        finally:
            # close rolls back anything still open, then returns the connection.
            session.close()


def _payment_body(payment: Payment) -> dict:
    """JSON for one payment. amount is a string so cents are not turned into a float."""
    return {
        "id": str(payment.id),
        "cart_id": str(payment.cart_id),
        "user_id": str(payment.user_id),
        "amount": f"{payment.amount.quantize(Decimal('0.01')):.2f}",
        "currency": payment.currency.strip(),
        "status": payment.status,
        "provider_reference": payment.provider_reference,
        "failure_reason": payment.failure_reason,
    }
