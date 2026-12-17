"""HTTP tests for POST /carts/<cart_id>/payments.

Each test builds its own cart. The default lines are one 45.00 item and
two 12.50 items, which is the 70.00 total from the sample shop data.
"""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import create_app
from app.models import (
    Cart,
    CartItem,
    CartStatus,
    Payment,
    PaymentStatus,
    Product,
    User,
    UserPaymentMethod,
)


def _add_cart(
    session: Session,
    *,
    token: str | None = "tok_test_visa",
    default_card: bool = True,
    status: str = CartStatus.ACTIVE,
    lines: list[tuple[str, Decimal, str, int]] | None = None,
) -> tuple[UUID, UUID]:
    if lines is None:
        lines = [
            ("Blue Kettle", Decimal("45.00"), "USD", 1),
            ("Ceramic Mug", Decimal("12.50"), "USD", 2),
        ]
    user_id = uuid4()
    session.add(User(id=user_id, email=f"{user_id}@example.com", name="Ada"))
    session.flush()
    if token is not None:
        session.add(
            UserPaymentMethod(
                user_id=user_id,
                provider_token=token,
                last_four="4242",
                is_default=default_card,
            )
        )
    cart_id = uuid4()
    session.add(Cart(id=cart_id, user_id=user_id, status=status))
    session.flush()
    for name, price, currency, quantity in lines:
        product_id = uuid4()
        session.add(
            Product(
                id=product_id,
                name=name,
                price=price,
                currency=currency,
                stock_quantity=10,
            )
        )
        session.flush()
        session.add(
            CartItem(
                cart_id=cart_id,
                product_id=product_id,
                quantity=quantity,
                unit_price=price,
            )
        )
    session.commit()
    return cart_id, user_id


def _payments(session: Session, cart_id: UUID) -> list[Payment]:
    session.expire_all()
    return list(session.scalars(select(Payment).where(Payment.cart_id == cart_id)))


def test_pays_active_cart_and_checks_it_out(client, db_session: Session):
    cart_id, user_id = _add_cart(db_session)

    response = client.post(f"/carts/{cart_id}/payments", json={"amount": "1.00"})

    assert response.status_code == 201
    body = response.get_json()
    assert body["cart_id"] == str(cart_id)
    assert body["user_id"] == str(user_id)
    assert body["amount"] == "70.00"
    assert body["currency"] == "USD"
    assert body["status"] == "succeeded"
    assert body["failure_reason"] is None
    assert body["provider_reference"].startswith("ch_")

    db_session.expire_all()
    cart = db_session.get(Cart, cart_id)
    assert cart is not None
    assert cart.status == CartStatus.CHECKED_OUT
    stored = _payments(db_session, cart_id)
    assert len(stored) == 1
    assert stored[0].status == PaymentStatus.SUCCEEDED
    assert stored[0].amount == Decimal("70.00")


def test_provider_decline_keeps_cart_active(client, db_session: Session):
    cart_id, _user_id = _add_cart(db_session, token="tok_fail")

    response = client.post(f"/carts/{cart_id}/payments")

    assert response.status_code == 402
    body = response.get_json()
    assert body["status"] == "failed"
    assert body["failure_reason"] == "card_declined"
    assert body["provider_reference"] is None
    assert body["amount"] == "70.00"

    db_session.expire_all()
    cart = db_session.get(Cart, cart_id)
    assert cart is not None
    assert cart.status == CartStatus.ACTIVE
    stored = _payments(db_session, cart_id)
    assert len(stored) == 1
    assert stored[0].status == PaymentStatus.FAILED


def test_second_success_is_rejected(client, db_session: Session):
    cart_id, _user_id = _add_cart(db_session)

    first = client.post(f"/carts/{cart_id}/payments")
    second = client.post(f"/carts/{cart_id}/payments")

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.get_json() == {"error": "cart_not_active"}
    stored = _payments(db_session, cart_id)
    assert len(stored) == 1
    assert stored[0].status == PaymentStatus.SUCCEEDED


def test_retry_after_decline_succeeds(client, db_session: Session):
    cart_id, user_id = _add_cart(db_session, token="tok_fail")

    declined = client.post(f"/carts/{cart_id}/payments")
    assert declined.status_code == 402

    method = db_session.scalar(
        select(UserPaymentMethod).where(UserPaymentMethod.user_id == user_id)
    )
    assert method is not None
    method.provider_token = "tok_test_visa"
    db_session.commit()

    paid = client.post(f"/carts/{cart_id}/payments")

    assert paid.status_code == 201
    assert paid.get_json()["amount"] == "70.00"
    stored = _payments(db_session, cart_id)
    assert sorted(payment.status for payment in stored) == [
        PaymentStatus.FAILED,
        PaymentStatus.SUCCEEDED,
    ]
    db_session.expire_all()
    cart = db_session.get(Cart, cart_id)
    assert cart is not None
    assert cart.status == CartStatus.CHECKED_OUT


def test_missing_cart(client):
    response = client.post(f"/carts/{uuid4()}/payments")

    assert response.status_code == 404
    assert response.get_json() == {"error": "cart_not_found"}


def test_inactive_cart(client, db_session: Session):
    cart_id, _user_id = _add_cart(db_session, status=CartStatus.ABANDONED)

    response = client.post(f"/carts/{cart_id}/payments")

    assert response.status_code == 409
    assert response.get_json() == {"error": "cart_not_active"}
    assert _payments(db_session, cart_id) == []


def test_empty_cart(client, db_session: Session):
    cart_id, _user_id = _add_cart(db_session, lines=[])

    response = client.post(f"/carts/{cart_id}/payments")

    assert response.status_code == 422
    assert response.get_json() == {"error": "cart_empty"}
    assert _payments(db_session, cart_id) == []


def test_missing_default_card(client, db_session: Session):
    cart_id, _user_id = _add_cart(db_session, default_card=False)

    response = client.post(f"/carts/{cart_id}/payments")

    assert response.status_code == 422
    assert response.get_json() == {"error": "payment_method_missing"}
    assert _payments(db_session, cart_id) == []


def test_mixed_currency(client, db_session: Session):
    cart_id, _user_id = _add_cart(
        db_session,
        lines=[
            ("Blue Kettle", Decimal("45.00"), "USD", 1),
            ("Wool Blanket", Decimal("89.99"), "EUR", 1),
        ],
    )

    response = client.post(f"/carts/{cart_id}/payments")

    assert response.status_code == 422
    assert response.get_json() == {"error": "mixed_currency"}
    assert _payments(db_session, cart_id) == []


def test_pending_payment_blocks_another_charge(client, db_session: Session):
    cart_id, user_id = _add_cart(db_session)
    method = db_session.scalar(
        select(UserPaymentMethod).where(UserPaymentMethod.user_id == user_id)
    )
    assert method is not None
    db_session.add(
        Payment(
            cart_id=cart_id,
            user_id=user_id,
            payment_method_id=method.id,
            amount=Decimal("70.00"),
            currency="USD",
            status=PaymentStatus.PENDING,
        )
    )
    db_session.commit()

    response = client.post(f"/carts/{cart_id}/payments")

    assert response.status_code == 409
    assert response.get_json() == {"error": "already_paid"}
    stored = _payments(db_session, cart_id)
    assert len(stored) == 1
    assert stored[0].status == PaymentStatus.PENDING
    db_session.expire_all()
    cart = db_session.get(Cart, cart_id)
    assert cart is not None
    assert cart.status == CartStatus.ACTIVE


def test_provider_exception_records_failure_and_allows_retry(engine, client, db_session: Session):
    cart_id, _user_id = _add_cart(db_session)

    def explode(provider_token: str, amount: Decimal, currency: str) -> None:
        del provider_token, amount, currency
        raise RuntimeError("network down")

    broken = create_app(engine=engine, charge=explode).test_client()
    failed = broken.post(f"/carts/{cart_id}/payments")

    assert failed.status_code == 500
    assert failed.get_json()["status"] == "failed"
    assert failed.get_json()["failure_reason"] == "provider_error"
    db_session.expire_all()
    cart = db_session.get(Cart, cart_id)
    assert cart is not None
    assert cart.status == CartStatus.ACTIVE

    retried = client.post(f"/carts/{cart_id}/payments")

    assert retried.status_code == 201
    stored = _payments(db_session, cart_id)
    assert sorted(payment.status for payment in stored) == [
        PaymentStatus.FAILED,
        PaymentStatus.SUCCEEDED,
    ]
