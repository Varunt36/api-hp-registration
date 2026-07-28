"""Export one country's members to an Excel (.xlsx) file.

Interactive, in the same spirit as scripts/resend_confirmation.py: it prints the
countries that have members, asks which one you want, then asks for a "yes"
before writing the file — so you can never dump the wrong country by accident.

Columns: Sr No | Registration Number | Full Name | Karyakarta/Ref Name | Email |
Contact Number.  "Registration Number" is the member ticket number
(HP-2026-NNNNN-M1), i.e. the reference with the -M<n> suffix.

Every member is exported by default, paid or not — unpaid/abandoned
registrations included. Pass --paid-only to restrict the export to members whose
registration has a PAID payment.

Run from the project root (so `app` is importable), with the same env/.env the
API uses:

    python -m scripts.export_members            # pick the country at the prompt
    python -m scripts.export_members --country GB
    python -m scripts.export_members --country GB --paid-only
"""
from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.supabase import supabase

SUPABASE_PAGE_SIZE = 1000
OUTPUT_DIR = Path("exports")

COLUMNS = [
    "Sr No",
    "Registration Number",
    "Full Name",
    "Karyakarta/Ref Name",
    "Email",
    "Contact Number",
]


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------

def _fetch_all(build_query: Callable[[], Any]) -> list[dict]:
    """Drain a PostgREST query page by page (see SUPABASE_PAGE_SIZE).

    `build_query` returns a fresh supabase select builder each call — builders
    are single-use, so the same query must be rebuilt for every page.
    """
    rows: list[dict] = []
    while True:
        start = len(rows)
        page = build_query().range(start, start + SUPABASE_PAGE_SIZE - 1).execute().data
        rows.extend(page)
        if len(page) < SUPABASE_PAGE_SIZE:
            return rows


def fetch_country_labels() -> dict[str, str]:
    """country_code -> flagged display label for the terminal.

    country_quotas is the source of truth; unknown codes fall back to the code.
    """
    res = supabase.table("country_quotas").select("country_code, country_name, flag").execute()
    labels: dict[str, str] = {}
    for r in res.data or []:
        code = r["country_code"]
        name = r.get("country_name") or code
        flag = r.get("flag")
        labels[code] = f"{flag} {name}" if flag else name
    return labels


def fetch_members(paid_only: bool) -> list[dict]:
    """Every member row with its registration's country/karyakarta and pay status."""
    rows = _fetch_all(lambda: (
        supabase.table("members")
        # Inner join members -> registrations; payments is embedded (not inner) so
        # registrations that never got a payment row still come back, and we can
        # count/report them instead of silently dropping them.
        .select(
            "ticket_number, first_name, last_name, email, phone, "
            "registrations!inner(reference, country, karyakarta, payments(status))"
        )
        .order("ticket_number")
    ))

    members: list[dict] = []
    for r in rows:
        reg = r.get("registrations") or {}
        members.append({
            "ticket_number": r.get("ticket_number") or "",
            # join+split collapses inner whitespace/newlines a validator missed.
            "full_name": " ".join(f"{r.get('first_name') or ''} {r.get('last_name') or ''}".split()),
            "email": (r.get("email") or "").strip(),
            "phone": (r.get("phone") or "").strip(),
            "reference": reg.get("reference") or "",
            "country": reg.get("country") or "",
            "karyakarta": (reg.get("karyakarta") or "").strip(),
            "paid": _is_paid(reg.get("payments")),
        })

    if paid_only:
        members = [m for m in members if m["paid"]]
    return sorted(members, key=_sort_key)


def _is_paid(payments: Any) -> bool:
    """payments embeds as a list (or a dict, depending on PostgREST's view of the FK)."""
    if isinstance(payments, dict):
        payments = [payments]
    return any((p or {}).get("status") == "paid" for p in (payments or []))


def _sort_key(member: dict) -> tuple[str, int]:
    """Group by registration, then by member number — so -M2 never lands before -M10's parent."""
    ticket = member["ticket_number"]
    match = re.match(r"^(.*)-M(\d+)$", ticket)
    if match:
        return match.group(1), int(match.group(2))
    return ticket, 0


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

def write_workbook(members: list[dict], country: str, path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = country[:31] or "Members"

    header_fill = PatternFill("solid", fgColor="1F3864")
    header_font = Font(bold=True, color="FFFFFF")
    ws.append(COLUMNS)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for i, m in enumerate(members, start=1):
        ws.append([
            i,
            m["ticket_number"],
            m["full_name"],
            m["karyakarta"],
            m["email"],
            m["phone"],
        ])

    phone_col = get_column_letter(COLUMNS.index("Contact Number") + 1)
    for cell in ws[phone_col][1:]:
        cell.alignment = Alignment(horizontal="left")
        cell.number_format = "@"  # force text so +49… and leading zeros survive

    # Width each column to its longest value (capped, so one long email can't
    # blow the sheet out sideways).
    for idx, name in enumerate(COLUMNS, start=1):
        longest = max([len(name)] + [len(str(ws.cell(row=r, column=idx).value or ""))
                                     for r in range(2, ws.max_row + 1)])
        ws.column_dimensions[get_column_letter(idx)].width = min(longest + 3, 42)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{ws.max_row}"

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_country_table(members: list[dict], labels: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    unpaid: dict[str, int] = defaultdict(int)
    for m in members:
        counts[m["country"]] += 1
        if not m["paid"]:
            unpaid[m["country"]] += 1

    print()
    print("  Countries with members")
    print("  " + "-" * 54)
    print(f"  {'CODE':<6} {'MEMBERS':>7} {'UNPAID':>7}   COUNTRY")
    print("  " + "-" * 54)
    for code in sorted(counts, key=lambda c: (-counts[c], c)):
        print(f"  {code:<6} {counts[code]:>7} {unpaid[code]:>7}   {labels.get(code, code)}")
    print("  " + "-" * 54)
    print(f"  {'ALL':<6} {len(members):>7} {sum(unpaid.values()):>7}   (every country in one file)")
    print()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export one country's members to an Excel file.")
    parser.add_argument("--country", help="Country code (e.g. GB). Omit to pick at the prompt. "
                                          "Use ALL for every country in one file.")
    parser.add_argument("--paid-only", action="store_true", dest="paid_only",
                        help="Only members whose registration has a paid payment "
                             "(default: everyone, paid and unpaid).")
    parser.add_argument("-o", "--output", help="Output .xlsx path (default: exports/members_<CODE>_<date>.xlsx)")
    args = parser.parse_args()

    scope = "paid only" if args.paid_only else "all members (paid + unpaid)"
    print(f"\nFetching members from Supabase... (scope: {scope})")
    members = fetch_members(args.paid_only)
    if not members:
        print("No members found. Nothing to export.")
        return 1

    labels = fetch_country_labels()
    counts = print_country_table(members, labels)

    country = (args.country or input("Enter the country code to export (or ALL): ")).strip().upper()
    if not country:
        print("No country code provided. Aborting.")
        return 1

    if country == "ALL":
        selected = members
        label = "all countries"
    else:
        if country not in counts:
            print(f"\n❌ No members found for country '{country}'. Pick a code from the table above.")
            return 1
        selected = [m for m in members if m["country"] == country]
        label = labels.get(country, country)

    if args.output:
        path = Path(args.output)
    else:
        stamp = datetime.now().strftime("%Y%m%d")
        path = OUTPUT_DIR / f"members_{country}_{stamp}.xlsx"

    unpaid_count = sum(1 for m in selected if not m["paid"])

    print()
    print(f'Download excel file with {len(selected)} members for {label}?')
    if unpaid_count:
        print(f"   ({unpaid_count} of them have no paid payment — included)")
    print(f"   File: {path}")
    if path.exists():
        print("   ⚠️  This file already exists and will be overwritten.")
    answer = input('Type "yes" to proceed: ').strip().lower()
    if answer != "yes":
        print("Aborted — no file written.")
        return 0

    write_workbook(selected, country, path)
    print(f"\n✅ Done — {len(selected)} members written to {path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
