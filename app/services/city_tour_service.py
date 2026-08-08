"""Berlin City Tour: post-payment orchestration.

Runs only from the Stripe webhook, via payment_service.dispatch_completion.
The ordering mirrors complete_payment so both completers fail the same way.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.core.supabase import supabase
from app.models.city_tour import CityTourInput
from app.services.email_service import send_city_tour_confirmation_email
from app.services.payment_service import (
    get_pending_intent,
    mark_intent_consumed,
    mark_intent_failed,
)

logger = logging.getLogger(__name__)

_SAVE_FAILED = ("Your payment succeeded but we could not save the booking. "
                "Our team has been notified — please contact support.")


def _delete_registration(registration_id: str) -> None:
    """Best-effort rollback; a failure here must not mask the original error."""
    try:
        supabase.table("city_tour_registrations").delete().eq("id", registration_id).execute()
    except Exception:
        logger.exception(f"Rollback delete failed for city tour registration {registration_id}")


def _booking_exists(transaction_id: str) -> bool:
    return bool(
        supabase.table("city_tour_registrations").select("id")
        .eq("transaction_id", transaction_id).execute().data
    )


def complete_city_tour_payment(intent_id: str, transaction_id: str, paid_amount: float | None = None) -> None:
    """Finalize a city tour booking after a successful payment webhook. Idempotent."""
    ctx = f"city_tour txn={transaction_id} intent={intent_id}"

    if _booking_exists(transaction_id):
        logger.info(f"[SKIP] already processed: {ctx}")
        return

    intent = get_pending_intent(intent_id)
    if not intent:
        logger.warning(f"[FAIL] intent not pending: {ctx}")
        return

    data = CityTourInput(**intent["payload"])
    # paid_amount reflects any promotion code; fall back to the quoted amount.
    amount = paid_amount if paid_amount is not None else float(intent["amount"])
    ctx = f"{ctx} country={data.country} members={len(data.members)}"

    try:
        result = supabase.table("city_tour_registrations").insert({
            "email": data.email,
            "country": data.country,
            "phone": data.phone,
            "member_count": len(data.members),
            "amount": amount,
            "currency": intent.get("currency", "EUR"),
            "payment_method": intent.get("provider", "stripe"),
            "transaction_id": transaction_id,
            "intent_id": intent_id,
            "paid_at": datetime.now(timezone.utc).isoformat(),
        }).execute()
    except Exception:
        # Two webhooks can both pass the checks above and race to insert. The
        # loser trips transaction_id UNIQUE — that means the booking DID
        # succeed, so it must not tell the user their payment failed.
        if _booking_exists(transaction_id):
            logger.info(f"[SKIP] booking inserted concurrently: {ctx}")
            return
        logger.exception(f"[FAIL] booking insert: {ctx}")
        mark_intent_failed(intent_id, _SAVE_FAILED)
        return

    registration_id = result.data[0]["id"]
    reference = result.data[0]["reference"]  # generated column, returned by the insert
    ctx = f"{ctx} ref={reference}"

    if not mark_intent_consumed(intent_id, reference):
        logger.info(f"[SKIP] intent consumed concurrently, rolling back: {ctx}")
        _delete_registration(registration_id)
        return

    try:
        # One bulk insert, not a loop: nothing in the DB enforces
        # member_count == COUNT(members), so a single statement is what
        # prevents a partial write. See sql/city_tour.sql.
        supabase.table("city_tour_members").insert([
            {"registration_id": registration_id, "member_index": i, "full_name": m.full_name}
            for i, m in enumerate(data.members, start=1)
        ]).execute()
    except Exception:
        logger.exception(f"[FAIL] member insert, rolling back: {ctx}")
        _delete_registration(registration_id)
        # Not reverted to pending first: mark_intent_failed would overwrite it
        # anyway. The payment stands, so this needs a human, not a retry.
        mark_intent_failed(intent_id, _SAVE_FAILED)
        return

    logger.info(f"[OK] city tour booking completed: {ctx} EUR{amount:.2f}")

    # The booking stands from here; a failed email is not a lost sale.
    try:
        send_city_tour_confirmation_email(
            data.email,
            reference=reference,
            member_names=[m.full_name for m in data.members],
            amount=amount,
        )
        supabase.table("city_tour_registrations").update({"emails_sent": True}).eq("id", registration_id).execute()
    except Exception:
        logger.exception(f"[FAIL] confirmation email: {ctx} - booking saved, retry manually")
