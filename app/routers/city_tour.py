import logging

from fastapi import APIRouter

from app.core.config import settings
from app.core.exceptions import PaymentConfigError
from app.models.city_tour import CityTourInput
from app.models.payment import CreatePaymentResponse
from app.services import payment_service
from app.services.stripe_service import create_stripe_session, member_label

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/city-tour/create-payment", response_model=CreatePaymentResponse)
def create_city_tour_payment(data: CityTourInput):
    if not settings.stripe_secret_key:
        raise PaymentConfigError()

    count = len(data.members)
    amount = round(settings.city_tour_donation_eur * count, 2)

    intent_id = payment_service.create_intent(
        kind="city_tour",
        provider="stripe",
        payload=data,
        amount=amount,
    )

    payment_url = create_stripe_session(
        intent_id,
        amount,
        # Shown on the Stripe checkout page and receipt, so it says donation.
        product_name=f"HPAM Berlin City Tour — Donation ({member_label(count)})",
        success_path="/city-tour/success",
    )

    logger.info(f"city tour checkout: intent={intent_id} members={count} EUR{amount:.2f}")
    return CreatePaymentResponse(payment_url=payment_url, reference=intent_id)
