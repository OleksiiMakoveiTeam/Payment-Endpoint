"""Database rule: one cart cannot have two succeeded payments.

A failed row is allowed to sit beside a later success. A second success
is rejected by ux_payments_one_open_or_succeeded_per_cart.
"""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Cart, CartStatus, Payment, PaymentStatus, User, UserPaymentMethod


def test_failed_payment_can_be_retried_and_second_success_is_rejected(db_session: Session):
    user_id = uuid4()
    cart_id = uuid4()
    method_id = uuid4()
    db_session.add(User(id=user_id, email=f"{user_id}@example.com", name="Ada"))
    db_session.flush()
    db_session.add(
        UserPaymentMethod(
            id=method_id,
            user_id=user_id,
            provider_token="tok_test_visa",
            last_four="4242",
            is_default=True,
        )
    )
    db_session.add(Cart(id=cart_id, user_id=user_id, status=CartStatus.ACTIVE))
    db_session.commit()

    db_session.add(
        Payment(
            id=uuid4(),
            cart_id=cart_id,
            user_id=user_id,
            payment_method_id=method_id,
            amount=Decimal("70.00"),
            currency="USD",
            status=PaymentStatus.FAILED,
            failure_reason="card_declined",
        )
    )
    db_session.commit()

    succeeded_id = uuid4()
    db_session.add(
        Payment(
            id=succeeded_id,
            cart_id=cart_id,
            user_id=user_id,
            payment_method_id=method_id,
            amount=Decimal("70.00"),
            currency="USD",
            status=PaymentStatus.SUCCEEDED,
            provider_reference="ch_ok",
        )
    )
    db_session.commit()

    stored = db_session.get(Payment, succeeded_id)
    assert stored is not None
    assert stored.status == PaymentStatus.SUCCEEDED
    assert stored.amount == Decimal("70.00")
    assert stored.currency.strip() == "USD"

    db_session.add(
        Payment(
            id=uuid4(),
            cart_id=cart_id,
            user_id=user_id,
            payment_method_id=method_id,
            amount=Decimal("70.00"),
            currency="USD",
            status=PaymentStatus.SUCCEEDED,
            provider_reference="ch_duplicate",
        )
    )
    with pytest.raises(IntegrityError) as caught:
        db_session.commit()

    assert "ux_payments_one_open_or_succeeded_per_cart" in str(caught.value)
