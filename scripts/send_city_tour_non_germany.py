"""One-off: send the City Tour email (city_tour_email.html) to ALL members
whose registration country is NOT Germany (DE).

Deliberately does not touch form_reminder_sends — that table tracks the
travel/accommodation form campaign, and the city tour is a separate one.
A within-run guard plus the CSV receipt (send_report_city_tour.csv, flushed
per row) is the record of who got it; the CSV can be used to resume manually
if a run is interrupted.

Run from the repo root:
    python -m scripts.send_city_tour_non_germany --dry-run
    python -m scripts.send_city_tour_non_germany
"""

import argparse
import csv
import html
import os
import sys
import time
from typing import Any

import resend

from app.core.config import BLUE_MIRAGE_FONT_URL, settings
from app.core.supabase import supabase
from scripts.send_form_non_germany import (
    Member,
    Outcome,
    SendResult,
    _configure_logging,
    _csv_cell,
    _fetch_all,
    _mask_email,
    logger,
)

EXCLUDED_COUNTRY = "DE"
EMAIL_SUBJECT = "HariPrabodham Germany 2026 - City Tour"
# The city-tour interest form (mirrors scripts/send_test_email.py).
CITY_TOUR_FORM_URL = "https://forms.gle/tCGpxMuZDmWJaTjLA"
REPORT_FILE = "send_report_city_tour.csv"
SEND_DELAY_SECONDS = 1.0

_TEMPLATE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "app", "templates", "city_tour_email.html"
)
with open(_TEMPLATE_PATH, encoding="utf-8") as _f:
    _EMAIL_HTML = (
        _f.read()
        .replace("{{BLUE_MIRAGE_FONT_URL}}", BLUE_MIRAGE_FONT_URL)
        .replace("{{FORM_URL}}", html.escape(CITY_TOUR_FORM_URL))
    )

resend.api_key = settings.resend_api_key


def fetch_members_excluding_country(country: str) -> list[Member]:
    """All members whose registration.country != `country`, deduped by email —
    same shape as fetch_members_by_country, with the filter inverted."""
    logger.info("Fetching members with country != %s from Supabase...", country)
    rows = _fetch_all(lambda: (
        supabase.table("members")
        .select("id, first_name, last_name, email, registrations!inner(country)")
        .neq("registrations.country", country)
        .order("id")
    ))
    members: dict[str, Member] = {}
    for r in rows:
        email = (r.get("email") or "").strip()
        if not email or email.lower() in members:
            continue
        members[email.lower()] = Member(
            member_id=r["id"],
            email=email,
            full_name=" ".join(f"{r.get('first_name') or ''} {r.get('last_name') or ''}".split()),
            country=(r.get("registrations") or {}).get("country", ""),
        )
    return sorted(members.values(), key=lambda m: m.full_name.lower())


def send_to_member(member: Member) -> SendResult:
    try:
        resend.Emails.send({
            "from": settings.resend_from_email,
            "to": [member.email],
            "subject": EMAIL_SUBJECT,
            "html": _EMAIL_HTML,
        })
        logger.info("email -> %s: OK", _mask_email(member.email))
        return SendResult(Outcome.OK)
    except Exception as exc:
        logger.warning("email -> %s: FAILED: %s", _mask_email(member.email), exc)
        logger.debug("Traceback for email send", exc_info=True)
        return SendResult(Outcome.FAILED, str(exc))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    _configure_logging(args.verbose)

    members = fetch_members_excluding_country(EXCLUDED_COUNTRY)
    logger.info("Found %d unique recipient(s) outside %s.", len(members), EXCLUDED_COUNTRY)
    if args.dry_run:
        for m in members:
            logger.info("  %s | %s | %s", m.full_name, m.email, m.country)
        logger.info("Dry run — nothing sent.")
        return

    done: set[str] = set()
    failed = 0
    with open(REPORT_FILE, "w", newline="", encoding="utf-8") as report:
        writer = csv.DictWriter(report, fieldnames=["name", "email", "country", "status"], delimiter=";")
        writer.writeheader()
        for i, member in enumerate(members, start=1):
            logger.info("[%d/%d] %s <%s>", i, len(members), member.full_name, _mask_email(member.email))
            if member.email.lower() in done:
                result = SendResult(Outcome.SKIPPED, "duplicate in run")
            else:
                result = send_to_member(member)
                if result.outcome is Outcome.OK:
                    done.add(member.email.lower())
                elif result.outcome is Outcome.FAILED:
                    failed += 1
            writer.writerow({
                "name": _csv_cell(member.full_name),
                "email": _csv_cell(member.email),
                "country": member.country,
                "status": result.render(),
            })
            report.flush()
            if result.outcome is not Outcome.SKIPPED and i < len(members):
                time.sleep(SEND_DELAY_SECONDS)

    logger.info("Done. %d processed, %d failed. Report: %s", len(members), failed, REPORT_FILE)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
