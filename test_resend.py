#!/usr/bin/env python3
"""Send a clearly labelled sample email to verify Resend configuration."""
import os
import sys
from html import escape

import requests

API_URL = "https://api.resend.com/emails"
RECIPIENT = os.getenv("ALERT_EMAIL", "chemsseddine.hadiby@gmail.com")
SENDER = os.getenv("EMAIL_FROM") or "onboarding@resend.dev"


def main():
    api_key = os.getenv("RESEND_API_KEY")
    if not api_key:
        raise RuntimeError(
            "RESEND_API_KEY is missing. Add it under Settings > Secrets and variables > Actions."
        )

    # These are deliberately fictional demo values, not a real In'li listing.
    demo = {
        "type": "T2",
        "rent": "1 250",
        "district": "Paris 11e",
        "surface": "42",
        "bedrooms": "1",
        "floor": "3e étage",
        "reference": "DEMO-2026",
    }
    subject = "TEST — In'li Paris Alerts / Resend delivery check"
    text_body = (
        "This is a TEST email. It confirms that the In'li monitor can reach Resend.\n\n"
        "The apartment details below are fictional sample data, not a real listing.\n"
        f"Apartment: {demo['type']}\n"
        f"Rent (charges included): {demo['rent']} € / month\n"
        f"Arrondissement: {demo['district']}\n"
        f"Surface area: {demo['surface']} m²\n"
        f"Bedrooms: {demo['bedrooms']}\n"
        f"Floor: {demo['floor']}\n"
        f"Reference: {demo['reference']}\n\n"
        "No In'li listing was checked and no listing history was changed."
    )
    fields = [
        ("Apartment", demo["type"]),
        ("Arrondissement", demo["district"]),
        ("Surface area", f"{demo['surface']} m²"),
        ("Bedrooms", demo["bedrooms"]),
        ("Floor", demo["floor"]),
        ("Reference", demo["reference"]),
    ]
    rows = "".join(
        "<tr>"
        f"<td style='padding:11px 12px;border-bottom:1px solid #edf0f3;color:#667085;font-size:13px;width:44%;'>{escape(k)}</td>"
        f"<td style='padding:11px 12px;border-bottom:1px solid #edf0f3;color:#182230;font-size:14px;font-weight:600;'>{escape(v)}</td>"
        "</tr>"
        for k, v in fields
    )
    listings_url = "https://www.inli.fr/locations/offres/paris-departement_d:75"
    html_body = (
        "<!doctype html><html><body style='margin:0;padding:24px 12px;background:#f3f5f8;"
        "font-family:Arial,Helvetica,sans-serif;color:#182230;'>"
        "<div style='max-width:620px;margin:0 auto;'>"
        "<div style='padding:18px 22px;background:#182b49;border-radius:14px 14px 0 0;color:#ffffff;'>"
        "<div style='font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:#cbd5e1;'>"
        "IN'LI PARIS ALERT · PREVIEW</div>"
        "<h1 style='margin:8px 0 0;font-size:22px;line-height:1.3;color:#ffffff;'>New apartment alert</h1>"
        "</div>"
        "<div style='background:#ffffff;border:1px solid #e6eaf0;border-top:0;border-radius:0 0 14px 14px;overflow:hidden;'>"
        "<div style='margin:16px 20px 0;padding:12px 14px;background:#fff8e7;border:1px solid #f4dfaa;"
        "border-radius:8px;color:#765719;font-size:12px;line-height:1.5;'>"
        "<strong>TEST EMAIL — NOT A REAL APARTMENT LISTING.</strong> The apartment details below are fictional sample data."
        "</div>"
        "<div style='padding:20px 20px 16px;'>"
        f"<div style='font-size:12px;color:#667085;text-transform:uppercase;letter-spacing:.6px;'>{escape(demo['district'])}</div>"
        f"<h2 style='margin:6px 0 14px;font-size:20px;color:#182230;'>{escape(demo['type'])}</h2>"
        "<div style='padding:14px 16px;background:#f0f5ff;border-radius:10px;'>"
        "<div style='font-size:12px;color:#475467;'>MONTHLY RENT · CHARGES INCLUDED</div>"
        f"<div style='margin-top:4px;font-size:27px;font-weight:700;color:#183b70;'>{escape(demo['rent'])} €</div>"
        "</div></div>"
        f"<table role='presentation' style='width:100%;border-collapse:collapse;'>{rows}</table>"
        "<div style='padding:22px 20px 20px;text-align:center;'>"
        f"<a href='{escape(listings_url, quote=True)}' style='display:inline-block;padding:14px 24px;background:#1769e0;"
        "border-radius:8px;color:#ffffff;text-decoration:none;font-size:15px;font-weight:700;'>"
        "View In'li Paris listings</a>"
        "<p style='margin:12px 0 0;color:#667085;font-size:12px;'>"
        "This preview button opens the monitored listings page. Real alerts link directly to each apartment.</p>"
        "<p style='margin:14px 0 0;color:#98a2b3;font-size:11px;'>"
        "No In'li listing was checked and no listing history was changed.</p>"
        "</div></div></div></body></html>"
    )
    payload = {
        "from": f"In'li Paris Alerts <{SENDER}>",
        "to": [RECIPIENT],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }
    response = requests.post(
        API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )
    if response.status_code not in (200, 201, 202):
        raise RuntimeError(
            f"Resend rejected the test email (HTTP {response.status_code}): {response.text}"
        )
    result = response.json()
    print(f"Resend accepted the test email for {RECIPIENT}.")
    print(f"Resend email ID: {result.get('id', 'not returned')}")
    print("Check your inbox and spam folder. This test did not touch listing history.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
