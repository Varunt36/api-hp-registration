"""Send any email template in app/templates to an address you choose.

A preview/QA tool: it renders a template with sample data (dummy member names,
real generated QR codes, the live config URLs) and sends it through Resend so
you can see exactly how it lands in a real inbox.

Run from the project root (so `app` is importable), with the same env/.env the
API uses:

    python -m scripts.send_test_email

It lists the templates, asks which one, asks for the recipient, then sends
after you confirm. Both answers can be passed as arguments to skip the prompts:

    python -m scripts.send_test_email city_tour you@example.com

Nothing is written to the database and no member data is read — this only ever
sends to the address you type.
"""
from __future__ import annotations

import base64
import html
import os
import re
import sys

import resend

from app.core.config import BLUE_MIRAGE_FONT_URL, settings
from app.services.qr_service import generate_qr_image

resend.api_key = settings.resend_api_key

_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "..", "app", "templates")

# member_card.html is a fragment injected into registration_email.html, not a
# standalone email — it must never show up as a sendable option.
_FRAGMENTS = {"member_card.html"}

# Subjects mirror the production ones in app/services/email_service.py, prefixed
# so a test send is never mistaken for the real thing in an inbox.
_SUBJECTS = {
    "registration_email.html": "HariPrabodham Germany 2026 Registration Confirmation - Test User",
    "transport_guide_email.html": "HariPrabodham Germany 2026 - Transportation Guide",
    "logistics_email.html": "HariPrabodham Germany 2026 - Travel & Transportation",
    "form_reminder_email.html": "Travel & Accommodation details — HariPrabodham Amrut Mahotsav Germany 2026",
    "city_tour_email.html": "HariPrabodham Germany 2026 - City Tour",
}

# Sample data used for the personalised parts of a template.
_SAMPLE_MEMBERS = [
    ("Test User", "HP-2026-TEST-01"),
    ("Second Member", "HP-2026-TEST-02"),
]

# Most templates point at the travel/accommodation form in settings; these ask
# for something else and carry their own link.
_FORM_URLS = {
    "city_tour_email.html": "https://forms.gle/tCGpxMuZDmWJaTjLA",
}

_SAMPLE_CONTACTS = [
    ("Nirmaan Mewada", "+49 176 74715077"),
    ("Varun Thaker", "+49 176 85645884"),
]

_SOCIAL_ICONS = [
    ("INSTAGRAM_ICON_URL", "instagram-icon", "instagram-icon.png"),
    ("YOUTUBE_ICON_URL", "youtube-icon", "youtube-icon.png"),
    ("WHATSAPP_ICON_URL", "whatsapp-icon", "whatsapp.png"),
    ("TELEGRAM_ICON_URL", "telegram-icon", "telegram.png"),
]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _read(filename: str) -> str:
    with open(os.path.join(_TEMPLATE_DIR, filename), encoding="utf-8") as f:
        return f.read()


def _read_bytes(filename: str) -> bytes:
    with open(os.path.join(_TEMPLATE_DIR, filename), "rb") as f:
        return f.read()


def _templates() -> list[str]:
    """Every sendable template, alphabetically."""
    return sorted(
        name
        for name in os.listdir(_TEMPLATE_DIR)
        if name.endswith(".html") and name not in _FRAGMENTS
    )


def _subject(filename: str) -> str:
    known = _SUBJECTS.get(filename)
    if known:
        return f"[TEST] {known}"
    title = filename.removesuffix(".html").removesuffix("_email").replace("_", " ").title()
    return f"[TEST] HariPrabodham Germany 2026 - {title}"


def _contacts_html() -> str:
    rows = []
    for name, phone in _SAMPLE_CONTACTS:
        tel = re.sub(r"[^\d+]", "", phone)  # tel: link — digits and leading '+'
        rows.append(
            '<p style="margin:3px 0; text-align:center; font-size:13px; '
            'line-height:1.6; color:#4a2872;">'
            f'<span style="font-weight:700;">{html.escape(name)}</span> '
            f'&mdash; <a href="tel:{tel}" style="color:#6b3fa0; '
            f'text-decoration:none; font-weight:600;">{html.escape(phone)}</a></p>'
        )
    return "\n".join(rows)


def _members_section() -> tuple[str, list[dict]]:
    """Sample member cards with real QR codes, plus their inline attachments."""
    card_template = _read("member_card.html")
    cards, attachments = [], []

    for name, ticket in _SAMPLE_MEMBERS:
        cid = f"qr-{ticket}"
        attachments.append({
            "filename": f"qrcode-{ticket}.png",
            "content": base64.b64encode(generate_qr_image(ticket)).decode("utf-8"),
            "content_id": cid,
        })
        qr_html = (
            f'<img src="cid:{cid}" alt="Entry Pass QR Code" width="150" height="150" '
            f'style="display:block; margin:0 auto 16px auto; border-radius:6px;" />'
        )
        cards.append(
            card_template
            .replace("{{MEMBER_NAME}}", html.escape(name))
            .replace("{{MEMBER_NO}}", html.escape(ticket))
            .replace("{{QR_IMAGE}}", qr_html)
        )

    return "\n".join(cards), attachments


def render(filename: str) -> tuple[str, list[dict]]:
    """Fill a template with sample data. Returns (html_body, attachments)."""
    body = _read(filename)
    attachments: list[dict] = []

    # The font URL is substituted raw: it sits inside <style>, an HTML raw-text
    # context where entities are never decoded, so escaping would corrupt any
    # '&' the signed URL may gain in the future. Everything else lands in an
    # attribute or text node and is escaped.
    body = body.replace("{{BLUE_MIRAGE_FONT_URL}}", BLUE_MIRAGE_FONT_URL)

    replacements = {
        "{{FORM_URL}}": html.escape(_FORM_URLS.get(filename, settings.form_url)),
        "{{WHATSAPP_URL}}": html.escape(settings.whatsapp_group_url),
        "{{TELEGRAM_URL}}": html.escape(settings.telegram_group_url),
        "{{INSTAGRAM_URL}}": html.escape(settings.instagram_url),
        "{{YOUTUBE_URL}}": html.escape(settings.youtube_url),
        "{{MEMBER_NAME}}": html.escape(_SAMPLE_MEMBERS[0][0]),
        "{{CONTACTS}}": _contacts_html(),
    }

    if "{{MEMBERS_SECTION}}" in body:
        section, qr_attachments = _members_section()
        replacements["{{MEMBERS_SECTION}}"] = section
        attachments.extend(qr_attachments)

    for token, icon_cid, icon_file in _SOCIAL_ICONS:
        if "{{" + token + "}}" in body:
            replacements["{{" + token + "}}"] = f"cid:{icon_cid}"
            attachments.append({
                "filename": icon_file,
                "content": base64.b64encode(_read_bytes(icon_file)).decode("utf-8"),
                "content_id": icon_cid,
            })

    for token, value in replacements.items():
        body = body.replace(token, value)

    return body, attachments


def _choose_template(argv: list[str]) -> str | None:
    names = _templates()
    if not names:
        print(f"❌ No templates found in {os.path.normpath(_TEMPLATE_DIR)}.")
        return None

    # An argument may be the full filename or a fragment of it ("city_tour").
    if argv:
        wanted = argv[0].strip().removesuffix(".html")
        matches = [n for n in names if wanted == n.removesuffix(".html") or wanted in n]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            print(f"❌ No template matches '{argv[0]}'.\n")
        else:
            print(f"❌ '{argv[0]}' matches {len(matches)} templates: {', '.join(matches)}\n")

    print("\nWhich template do you want to send?\n")
    for i, name in enumerate(names, start=1):
        print(f"   {i}. {name}")
    print()

    while True:
        answer = input(f"Pick a number (1-{len(names)}), or blank to abort: ").strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            return names[int(answer) - 1]
        print(f"   Please enter a number between 1 and {len(names)}.")


def _choose_recipient(argv: list[str]) -> str | None:
    if len(argv) > 1:
        candidate = argv[1].strip()
        if _EMAIL_RE.match(candidate):
            return candidate
        print(f"❌ '{candidate}' does not look like an email address.\n")

    while True:
        answer = input("Recipient email address (blank to abort): ").strip()
        if not answer:
            return None
        if _EMAIL_RE.match(answer):
            return answer
        print("   That does not look like an email address — try again.")


def main() -> int:
    argv = sys.argv[1:]

    filename = _choose_template(argv)
    if filename is None:
        print("Aborted — no email sent.")
        return 1

    to = _choose_recipient(argv)
    if to is None:
        print("Aborted — no email sent.")
        return 1

    body, attachments = render(filename)

    leftover = sorted(set(re.findall(r"{{[A-Z0-9_]+}}", body)))
    if leftover:
        print(f"\n❌ {filename} has placeholders this script does not know how to fill:")
        for token in leftover:
            print(f"     {token}")
        print("\n   Add them to render() in scripts/send_test_email.py, then re-run.")
        print("   Nothing sent — the email would have gone out broken.")
        return 1

    subject = _subject(filename)

    print()
    print(f"   Template:    {filename}")
    print(f"   To:          {to}")
    print(f"   From:        {settings.resend_from_email}")
    print(f"   Subject:     {subject}")
    print(f"   Attachments: {len(attachments)} inline image(s)")
    print()

    answer = input('Send this email now? Type "yes" to proceed: ').strip().lower()
    if answer != "yes":
        print("Aborted — no email sent.")
        return 0

    try:
        resend.Emails.send({
            "from": settings.resend_from_email,
            "to": [to],
            "subject": subject,
            "html": body,
            "attachments": attachments,
        })
    except Exception as exc:
        print(f"\n❌ Resend rejected the send: {exc}")
        return 1

    print(f"\n✅ Sent {filename} to {to}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
