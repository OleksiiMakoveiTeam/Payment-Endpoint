# Payment endpoint

A small Flask app for the payment part of an online shop. The shop already has users, products, carts, and saved card tokens. This project adds the payments table and one HTTP endpoint that charges a cart.

The endpoint does not calculate the price itself. A total service reads the cart lines and returns the amount. A mock payment provider charges the user's default card token. PostgreSQL stores the attempt.

## What you need

- Python 3.12 or newer
- PostgreSQL 13 or newer (the Compose file uses PostgreSQL 16)
- `psql` on your PATH, so the schema files can be applied

Docker Compose is the easiest way to get the database. User `shop`, password `shop`, database `shop`, port `5432`.

## Run the app

From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

docker compose up -d
psql "postgresql://shop:shop@localhost:5432/shop" -v ON_ERROR_STOP=1 -f schema/001_base.sql
psql "postgresql://shop:shop@localhost:5432/shop" -v ON_ERROR_STOP=1 -f schema/002_payments.sql

export DATABASE_URL=postgresql+psycopg://shop:shop@localhost:5432/shop
flask --app app run
```

Apply both SQL files to an empty database. `schema/001_base.sql` is the supplied shop schema and includes sample data. `schema/002_payments.sql` is the payment migration. Do not edit the base file.

Without Docker, create a PostgreSQL database your user can manage, apply the same two files, and set `DATABASE_URL` to that database.

The app listens on http://127.0.0.1:5000.

## Check a payment by hand

The sample cart belongs to Alice. It contains one Blue Kettle at 45.00 and two Ceramic Mugs at 12.50, so the total is 70.00 USD. Her saved token is `tok_test_alice_visa`, which the mock accepts.

With the app running:

```bash
curl -s -X POST \
  http://127.0.0.1:5000/carts/c1c1c1c1-c1c1-c1c1-c1c1-c1c1c1c1c1c1/payments
```

A first call on that fresh cart returns `201` and a body like:

```json
{
  "id": "generated-uuid",
  "cart_id": "c1c1c1c1-c1c1-c1c1-c1c1-c1c1c1c1c1c1",
  "user_id": "11111111-1111-1111-1111-111111111111",
  "amount": "70.00",
  "currency": "USD",
  "status": "succeeded",
  "provider_reference": "ch_…",
  "failure_reason": null
}
```

The cart status becomes `checked_out`. Stock is left as it was. Confirm both in the database:

```bash
psql "postgresql://shop:shop@localhost:5432/shop" \
  -c "SELECT status, amount, currency FROM payments;" \
  -c "SELECT status FROM carts WHERE id = 'c1c1c1c1-c1c1-c1c1-c1c1-c1c1c1c1c1c1';"
```

Call the same URL again. The response is `409` and `{"error": "cart_not_active"}`. One cart cannot be paid successfully twice.

To try Alice's cart again, drop the tables and reapply both SQL files. That restores the sample rows and sets the cart back to `active`.

A token that contains the lowercase text `fail` is declined. The response is then `402`, the payment row is `failed`, and the cart stays `active`.

## Run the tests

From this directory, with the virtualenv activated and PostgreSQL running:

```bash
pytest
```

You should see 12 passed tests.

Tests use `TEST_DATABASE_URL`, or `postgresql+psycopg://shop:shop@localhost:5432/shop_test` when that variable is unset. They create `shop_test` if it does not exist, reload both SQL files at the start, and delete rows between tests. They do not read `DATABASE_URL`, so the database you use for `flask run` is left alone.

The database user must be allowed to create `shop_test`. The Docker Compose user `shop` can.

## API

`POST /carts/{cart_id}/payments`

No request body is required. Any body is ignored, including an amount. The server decides the amount.

`amount` in the response is a decimal string such as `"70.00"`. The column is `NUMERIC(12, 2)`.

- `201` — the charge succeeded. The cart becomes `checked_out`.
- `402` — the provider declined the card. The payment is `failed` with `failure_reason` `card_declined`. The cart stays `active`.
- `500` — the provider call raised an unexpected error. The payment is `failed` with `failure_reason` `provider_error`. The cart stays `active`, so a later request can retry.
- `404` — `{"error": "cart_not_found"}`.
- `409` — `{"error": "cart_not_active"}` when the cart is not `active`, or `{"error": "already_paid"}` when a `pending` or `succeeded` payment already exists.
- `422` — `{"error": "cart_empty"}`, `{"error": "mixed_currency"}`, or `{"error": "payment_method_missing"}`.

A rejected request does not insert a payment. A decline or a provider crash does insert one, with status `failed`.

## Layout

- `schema/001_base.sql` — supplied users, products, carts, cart items, and saved cards
- `schema/002_payments.sql` — the payments table and the one-success-per-cart rule
- `app/total.py` — turns a cart into one amount and one currency
- `app/provider.py` — mock card charge
- `app/pay_cart.py` — reserves the payment, calls the provider, then saves the outcome
- `app/routes.py` — the HTTP endpoint
- `tests/` — endpoint tests and the database uniqueness test

## Assumptions

- There is no login. Knowing the cart id is enough to start payment. The cart's `user_id` selects the card.
- The client cannot choose the amount.
- The total is the sum of `quantity * unit_price` on the cart lines. Currency comes from the product. If the lines do not share one currency, the request is rejected. That math lives in the total service, not in the payment steps.
- The card charged is the newest saved method with `is_default = true`. If several are marked default, the newest `created_at` wins, and `id` breaks a tie. A card that is not the default is not charged. If no default exists, the request is rejected.
- The mock declines when `provider_token` contains the lowercase text `fail`, for example `tok_fail`. Any other token succeeds and returns a reference that starts with `ch_`. No call is made to a real payment network.
- Status values are `pending`, `succeeded`, and `failed`. The endpoint always reaches `succeeded` or `failed` before it responds. `pending` exists only while the charge is in flight. That row is inserted and committed before the provider is called, so a second request cannot charge the same cart.
- Each attempt is its own row. At most one `pending` or `succeeded` row may exist for a cart. Failed rows do not block a later attempt.
- A second request after success is a `409`. It does not return the original `201` again.
- This project does not change product stock, take a login, issue refunds, receive webhooks, or let the caller pick a non-default card.
- If the process dies after the provider has accepted the charge and before the row is updated, the payment can stay `pending`. Nothing in this app repairs that row.
- The supplied base tables are unchanged. Payments are a separate migration.
