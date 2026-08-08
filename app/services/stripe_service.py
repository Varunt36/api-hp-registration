"""Stripe Checkout adapter. Intent UUID is carried via `client_reference_id`."""
from __future__ import annotations

import logging

import stripe

from app.core.config import settings
from app.core.exceptions import PaymentError

logger = logging.getLogger(__name__)
stripe.api_key = settings.stripe_secret_key


def member_label(member_count: int) -> str:
    return f"{member_count} member{'s' if member_count > 1 else ''}"


def create_stripe_session(
    intent_id: str,
    amount: float,
    product_name: str,
    success_path: str = "/payment/success",
    allow_promotion_codes: bool = True,
) -> str:
    """Open a Checkout session. `product_name` is what the payer sees on the
    checkout page and on the emailed Stripe receipt, so it carries the
    product framing (registration vs. donation)."""
    try:
        session = stripe.checkout.Session.create(
            line_items=[{
                "price_data": {
                    "currency": "eur",
                    "product_data": {"name": product_name},
                    # round() before int(): int(30.0 * 100) can land on 2999
                    # for amounts that are not exactly representable.
                    "unit_amount": round(amount * 100),
                },
                "quantity": 1,
            }],
            mode="payment",
            allow_promotion_codes=allow_promotion_codes,
            success_url=f"{settings.frontend_url}{success_path}?intent_id={intent_id}",
            cancel_url=f"{settings.frontend_url}/payment/cancel",
            client_reference_id=intent_id,
        )
    except stripe.StripeError:
        logger.exception("Stripe session creation failed")
        raise PaymentError("Payment session could not be created. Please try again.")

    logger.info(f"Stripe session created: intent={intent_id} item={product_name!r} EUR{amount:.2f}")
    return session.url


def verify_stripe_event(payload: bytes, sig_header: str) -> dict:
    return stripe.Webhook.construct_event(payload, sig_header, settings.stripe_webhook_secret)
