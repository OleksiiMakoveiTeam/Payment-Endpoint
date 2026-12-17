-- Payments for a cart.
-- Apply this file after schema/001_base.sql.
--
-- A cart may have many failed attempts. It may have only one payment that
-- is still in flight (pending) or that succeeded. The unique index is what
-- makes a second successful charge impossible, including under concurrency.
-- The application inserts pending and commits before calling the provider,
-- so only the request that won this index can charge the card.

CREATE TABLE payments (
    id                 UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
    cart_id            UUID           NOT NULL REFERENCES carts(id),
    user_id            UUID           NOT NULL REFERENCES users(id),
    payment_method_id  UUID           NOT NULL REFERENCES user_payment_methods(id),
    amount             NUMERIC(12, 2) NOT NULL CHECK (amount >= 0),
    currency           CHAR(3)        NOT NULL,
    status             TEXT           NOT NULL CHECK (status IN ('pending', 'succeeded', 'failed')),
    provider_reference TEXT,
    failure_reason     TEXT,
    created_at         TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_payments_status_payload CHECK (
        (status = 'succeeded' AND provider_reference IS NOT NULL AND failure_reason IS NULL)
        OR (status = 'failed' AND failure_reason IS NOT NULL AND provider_reference IS NULL)
        OR (status = 'pending' AND provider_reference IS NULL AND failure_reason IS NULL)
    )
);

CREATE UNIQUE INDEX ux_payments_one_open_or_succeeded_per_cart
    ON payments (cart_id)
    WHERE status IN ('pending', 'succeeded');
