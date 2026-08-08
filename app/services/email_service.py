import base64
import html
import logging
import os
from typing import Dict, List

import resend

from app.core.config import BLUE_MIRAGE_FONT_URL as _BLUE_MIRAGE_FONT_URL, settings

logger = logging.getLogger(__name__)
resend.api_key = settings.resend_api_key

_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "..", "templates")


def _load(filename: str) -> str:
    with open(os.path.join(_TEMPLATE_DIR, filename), encoding="utf-8") as f:
        return f.read()


_REGISTRATION_TEMPLATE = _load("registration_email.html")
_MEMBER_CARD_TEMPLATE = _load("member_card.html")
_TRANSPORT_TEMPLATE = _load("transport_guide_email.html")
_LOGISTICS_TEMPLATE = _load("logistics_email.html")
_CITY_TOUR_CONFIRMATION_TEMPLATE = _load("city_tour_confirmation_email.html")


def _load_bytes(filename: str) -> bytes:
    with open(os.path.join(_TEMPLATE_DIR, filename), "rb") as f:
        return f.read()


_INSTAGRAM_ICON_BYTES = _load_bytes("instagram-icon.png")
_YOUTUBE_ICON_BYTES = _load_bytes("youtube-icon.png")
_WHATSAPP_ICON_BYTES = _load_bytes("whatsapp.png")
_TELEGRAM_ICON_BYTES = _load_bytes("telegram.png")


def _safe(text: str) -> str:
    """Strip CR/LF/NUL (header-injection defense) and HTML-escape."""
    return html.escape(text.replace("\r", "").replace("\n", "").replace("\0", "").strip())


def _mask_email(email: str) -> str:
    local, domain = email.split("@")
    return f"{local[0]}***@{domain}"


def send_combined_qr_email(to_email: str, members_qr: List[Dict], reference: str = "") -> None:
    to = to_email.replace("\r", "").replace("\n", "").strip()
    cards, attachments = [], []

    for item in members_qr:
        name = _safe(item["member_name"])
        ticket = item["ticket_number"].strip()

        if item["qr_bytes"]:
            cid = f"qr-{ticket}"
            qr_html = (
                f'<img src="cid:{cid}" alt="Entry Pass QR Code" width="150" height="150" '
                f'style="display:block; margin:0 auto 16px auto; border-radius:6px;" />'
            )
            attachments.append({
                "filename": f"qrcode-{ticket}.png",
                "content": base64.b64encode(item["qr_bytes"]).decode("utf-8"),
                "content_id": cid,
            })
        else:
            qr_html = (
                '<p style="margin:0 0 16px; color:#9c8eb0; font-size:12px; '
                'font-style:italic;">QR code will be sent in a follow-up email.</p>'
            )

        cards.append(
            _MEMBER_CARD_TEMPLATE
            .replace("{{MEMBER_NAME}}", name)
            .replace("{{MEMBER_NO}}", html.escape(ticket))
            .replace("{{QR_IMAGE}}", qr_html)
        )

    body = (
        _REGISTRATION_TEMPLATE
        .replace("{{MEMBERS_SECTION}}", "\n".join(cards))
        .replace("{{BLUE_MIRAGE_FONT_URL}}", html.escape(_BLUE_MIRAGE_FONT_URL))
        .replace("{{WHATSAPP_URL}}", html.escape(settings.whatsapp_group_url))
        .replace("{{TELEGRAM_URL}}", html.escape(settings.telegram_group_url))
        .replace("{{INSTAGRAM_URL}}", html.escape(settings.instagram_url))
        .replace("{{YOUTUBE_URL}}", html.escape(settings.youtube_url))
        .replace("{{INSTAGRAM_ICON_URL}}", "cid:instagram-icon")
        .replace("{{YOUTUBE_ICON_URL}}", "cid:youtube-icon")
        .replace("{{WHATSAPP_ICON_URL}}", "cid:whatsapp-icon")
        .replace("{{TELEGRAM_ICON_URL}}", "cid:telegram-icon")
    )

    attachments.extend([
        {
            "filename": "instagram-icon.png",
            "content": base64.b64encode(_INSTAGRAM_ICON_BYTES).decode("utf-8"),
            "content_id": "instagram-icon",
        },
        {
            "filename": "youtube-icon.png",
            "content": base64.b64encode(_YOUTUBE_ICON_BYTES).decode("utf-8"),
            "content_id": "youtube-icon",
        },
        {
            "filename": "whatsapp.png",
            "content": base64.b64encode(_WHATSAPP_ICON_BYTES).decode("utf-8"),
            "content_id": "whatsapp-icon",
        },
        {
            "filename": "telegram.png",
            "content": base64.b64encode(_TELEGRAM_ICON_BYTES).decode("utf-8"),
            "content_id": "telegram-icon",
        },
    ])

    first = html.escape(members_qr[0]["member_name"])
    suffix = "" if len(members_qr) == 1 else f" (+{len(members_qr) - 1})"
    subject = f"HPAM Germany 2026 Registration Confirmation - {first}{suffix}"

    payload = {"from": settings.resend_from_email, "to": [to], "subject": subject, "html": body, "attachments": attachments}

    resend.Emails.send(payload)
    logger.info(f"Sent registration email ({len(members_qr)} members) to {_mask_email(to)}")


def send_transport_guide_email(to_email: str) -> None:
    to = to_email.replace("\r", "").replace("\n", "").strip()

    body = _TRANSPORT_TEMPLATE.replace(
        "{{BLUE_MIRAGE_FONT_URL}}", html.escape(_BLUE_MIRAGE_FONT_URL)
    )

    subject = "HariPrabodham Germany 2026 - Transportation Guide"

    payload = {"from": settings.resend_from_email, "to": [to], "subject": subject, "html": body}

    resend.Emails.send(payload)
    logger.info(f"Sent transport guide email to {_mask_email(to)}")


def send_city_tour_confirmation_email(to_email: str, reference: str, member_names: List[str], amount: float) -> None:
    to = to_email.replace("\r", "").replace("\n", "").strip()

    rows = "\n".join(
        f'<tr><td style="padding:5px 0;line-height:1.5">'
        f'<span style="color:#c89a52">&#10022;</span>&nbsp;{_safe(name)}</td></tr>'
        for name in member_names
    )

    body = (
        _CITY_TOUR_CONFIRMATION_TEMPLATE
        .replace("{{MEMBERS_SECTION}}", rows)
        .replace("{{REFERENCE}}", html.escape(reference))
        .replace("{{AMOUNT}}", f"{amount:.2f}")
        .replace("{{BLUE_MIRAGE_FONT_URL}}", html.escape(_BLUE_MIRAGE_FONT_URL))
    )

    subject = f"Berlin City Tour Confirmed - {reference}"
    payload = {"from": settings.resend_from_email, "to": [to], "subject": subject, "html": body}

    resend.Emails.send(payload)
    logger.info(f"Sent city tour confirmation ({reference}) to {_mask_email(to)}")


def send_logistics_email(to_email: str) -> None:
    """Second email sent after registration: travel/accommodation form + transportation guide."""
    to = to_email.replace("\r", "").replace("\n", "").strip()

    body = (
        _LOGISTICS_TEMPLATE
        .replace("{{FORM_URL}}", html.escape(settings.form_url))
        .replace("{{BLUE_MIRAGE_FONT_URL}}", html.escape(_BLUE_MIRAGE_FONT_URL))
    )

    subject = "HPAM Germany 2026 - Travel, Transportation & City Tour"

    payload = {"from": settings.resend_from_email, "to": [to], "subject": subject, "html": body}

    resend.Emails.send(payload)
    logger.info(f"Sent logistics email to {_mask_email(to)}")
