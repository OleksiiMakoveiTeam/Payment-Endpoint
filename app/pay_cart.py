"""Charge one cart and store the outcome.

Order of work:
1. Lock the cart and insert a pending payment, then commit.
2. Call the provider only after that commit.
3. In a second transaction, mark the payment succeeded or failed.
   On success, the cart becomes checked_out in that same transaction.

The pending row is committed first so the unique index blocks a second
request before either request can charge the card. The cart lock is not
held while the provider runs.
"""

from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Cart, CartStatus, Payment, PaymentStatus, UserPaymentMethod
from app.provider import ChargeResult
from app.total import EmptyCartError, MixedCurrencyError, calculate_cart_total


class CartNotFound(Exception):
    """No cart exists with this id."""


class CartNotActive(Exception):
    """The cart is checked_out or abandoned, so it cannot be paid."""


class AlreadyPaid(Exception):
    """A pending or succeeded payment already exists for this cart."""


class CartEmpty(Exception):
    """The cart has no lines."""


class MixedCurrency(Exception):
    """The cart lines are priced in more than one currency."""


class PaymentMethodMissing(Exception):
    """The cart's user has no default saved card."""


class ChargeDeclined(Exception):
    """The provider refused the card. The failed payment is attached."""

    def __init__(self, payment: Payment) -> None:
        self.payment = payment


class ProviderError(Exception):
    """The provider call failed unexpectedly. The failed payment is attached."""

    def __init__(self, payment: Payment) -> None:
        self.payment = payment


# token, amount, currency -> provider result. Tests pass their own function.
Charge = Callable[[str, Decimal, str], ChargeResult]


def pay_for_cart(session: Session, cart_id: UUID, charge: Charge) -> Payment:
    """Reserve the cart, charge the default card, and return the succeeded payment.

    A decline or a provider crash is raised with the failed payment attached.
    The cart is left active in both of those cases so the caller can retry.
    """
    try:
        payment, provider_token = _reserve_payment(session, cart_id)
    except Exception:
        # Validation failed before the pending row was committed.
        # Roll back so the cart lock is released.
        session.rollback()
        raise

    try:
        result = charge(provider_token, payment.amount, payment.currency.strip())
    except Exception as exc:
        # Record the failure so the cart is not stuck on pending.
        failed = _record_failure(session, payment.id, "provider_error")
        raise ProviderError(failed) from exc

    if result.failure_reason is not None or result.provider_reference is None:
        reason = result.failure_reason or "provider_error"
        failed = _record_failure(session, payment.id, reason)
        if result.failure_reason is None:
            raise ProviderError(failed)
        raise ChargeDeclined(failed)

    return _record_success(session, payment.id, result.provider_reference)


def _reserve_payment(session: Session, cart_id: UUID) -> tuple[Payment, str]:
    """Lock the cart, check it can be paid, and commit a pending payment.

    Returns the pending row and the card token to send to the provider.
    """
    # Lock this cart so a second request waits, then sees the pending row.
    cart = session.scalar(select(Cart).where(Cart.id == cart_id).with_for_update())
    if cart is None:
        raise CartNotFound
    if cart.status != CartStatus.ACTIVE:
        raise CartNotActive

    open_payment = session.scalar(
        select(Payment.id).where(
            Payment.cart_id == cart_id,
            Payment.status.in_((PaymentStatus.PENDING, PaymentStatus.SUCCEEDED)),
        )
    )
    if open_payment is not None:
        raise AlreadyPaid

    try:
        total = calculate_cart_total(session, cart.id)
    except EmptyCartError as exc:
        raise CartEmpty from exc
    except MixedCurrencyError as exc:
        raise MixedCurrency from exc

    # Newest default card. id is the tie-break when created_at matches.
    method = session.scalar(
        select(UserPaymentMethod)
        .where(
            UserPaymentMethod.user_id == cart.user_id,
            UserPaymentMethod.is_default.is_(True),
        )
        .order_by(UserPaymentMethod.created_at.desc(), UserPaymentMethod.id.desc())
        .limit(1)
    )
    if method is None:
        raise PaymentMethodMissing

    payment = Payment(
        cart_id=cart.id,
        user_id=cart.user_id,
        payment_method_id=method.id,
        amount=total.amount,
        currency=total.currency,
        status=PaymentStatus.PENDING,
    )
    # Copy the token now. The commit below ends this transaction.
    provider_token = method.provider_token
    session.add(payment)
    try:
        session.commit()
    except IntegrityError as exc:
        # The unique index rejected a second pending or succeeded row.
        session.rollback()
        raise AlreadyPaid from exc
    return payment, provider_token


def _record_success(session: Session, payment_id: UUID, provider_reference: str) -> Payment:
    """Mark the payment succeeded and the cart checked_out, in one commit."""
    payment = session.get(Payment, payment_id)
    if payment is None:
        raise RuntimeError("reserved payment disappeared before it could be saved")
    cart = session.get(Cart, payment.cart_id)
    if cart is None:
        raise RuntimeError("cart disappeared before the payment could be saved")
    now = datetime.now(timezone.utc)
    payment.status = PaymentStatus.SUCCEEDED
    payment.provider_reference = provider_reference
    payment.updated_at = now
    cart.status = CartStatus.CHECKED_OUT
    cart.updated_at = now
    session.commit()
    return payment


def _record_failure(session: Session, payment_id: UUID, failure_reason: str) -> Payment:
    """Mark the payment failed and leave the cart active."""
    payment = session.get(Payment, payment_id)
    if payment is None:
        raise RuntimeError("reserved payment disappeared before the failure could be saved")
    payment.status = PaymentStatus.FAILED
    payment.failure_reason = failure_reason
    # A failed row must not keep a provider reference. The check constraint
    # requires failure_reason set and provider_reference empty.
    payment.provider_reference = None
    payment.updated_at = datetime.now(timezone.utc)
    session.commit()
    return payment
