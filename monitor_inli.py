#!/usr/bin/env python3
"""Watch In'li Paris listings, extract structured details, and monitor Resend events."""
import json
import os
import re
import sys
import time
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import requests

PAGE_URL = "https://www.inli.fr/locations/offres/paris-departement_d:75"
ALERT_EMAIL = os.getenv("ALERT_EMAIL", "chemsseddine.hadiby@gmail.com")
STATE_FILE = Path("data/inli_seen.json")
DELIVERY_FILE = Path("data/email_delivery.json")
DETAIL_PATH = re.compile(r"/location-[^/]+/[A-Za-z0-9-]+/?$")
USER_AGENT = "Mozilla/5.0 (compatible; InliListingWatcher/1.1; +https://github.com)"
RESEND_API = "https://api.resend.com"


class ListingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = {}
        self.current_href = None
        self.current_text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href", "")
            if DETAIL_PATH.search(urlparse(href).path):
                self.current_href = urljoin(PAGE_URL, href)
                self.current_text = []

    def handle_data(self, data):
        if self.current_href:
            value = " ".join(data.split())
            if value:
                self.current_text.append(value)

    def handle_endtag(self, tag):
        if tag == "a" and self.current_href:
            title = " ".join(self.current_text).strip()
            self.items[self.current_href] = title or self.current_href.rsplit("/", 1)[-1]
            self.current_href = None
            self.current_text = []


class PageDataParser(HTMLParser):
    """Collect readable text and JSON-bearing script blocks."""
    def __init__(self):
        super().__init__()
        self.text_parts = []
        self.json_blocks = []
        self._script_type = ""
        self._script_data = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            self._script_type = attrs.get("type", "").lower()
            self._script_data = []

    def handle_data(self, data):
        value = " ".join(data.split())
        if value:
            self.text_parts.append(value)
        if self._script_type:
            self._script_data.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            raw = "".join(self._script_data).strip()
            if raw and (
                "ld+json" in self._script_type
                or "json" in self._script_type
                or raw.startswith("{")
                or raw.startswith("[")
            ):
                self.json_blocks.append(raw)
            self._script_type = ""
            self._script_data = []


def get_page(url, attempts=3):
    """Fetch a page with bounded retries for transient network/server failures."""
    last_error = None
    for attempt in range(attempts):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=40) as response:
                return response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            last_error = exc
            if exc.code not in (408, 425, 429, 500, 502, 503, 504):
                raise
        except (URLError, TimeoutError, OSError) as exc:
            last_error = exc
        if attempt < attempts - 1:
            delay = 2 ** attempt
            print(f"Fetch failed ({last_error}); retrying in {delay}s.", file=sys.stderr)
            time.sleep(delay)
    raise RuntimeError(f"Could not fetch {url} after {attempts} attempts: {last_error}")


def fetch_listings():
    page_html = get_page(PAGE_URL)
    parser = ListingParser()
    parser.feed(page_html)
    if not parser.items:
        raise RuntimeError(
            "No listing links found. In'li may have changed its markup; saved history was not changed."
        )
    return parser.items


def walk_json(value):
    """Yield every dictionary nested in decoded JSON."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_json(child)


def structured_objects(html):
    """Decode JSON-LD and JSON script blocks; malformed blocks are safely skipped."""
    parser = PageDataParser()
    parser.feed(html)
    objects = []
    for raw in parser.json_blocks:
        try:
            objects.extend(walk_json(json.loads(raw)))
        except (json.JSONDecodeError, TypeError):
            continue
    return objects, " ".join(parser.text_parts)


def normalize_text(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return " ".join(value.replace("\\u00a0", " ").split()).strip() or None
    return None


def first_match(pattern, text, flags=re.IGNORECASE):
    match = re.search(pattern, text or "", flags)
    return normalize_text(match.group(1)) if match else None


def number_value(value):
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"\d+(?:[,.]\d+)?", value.replace(" ", ""))
        if match:
            return float(match.group(0).replace(",", "."))
    return None


def find_value(objects, keys):
    wanted = {key.lower() for key in keys}
    for obj in objects:
        for key, value in obj.items():
            if key.lower() in wanted and value not in (None, "", [], {}):
                return value
    return None


def extract_listing_details_from_html(url, card_text, page_html):
    """Prefer JSON-LD/embedded JSON, then fill missing fields from visible text."""
    objects, visible_text = structured_objects(page_html)
    combined = f"{card_text or ''} {visible_text}"
    address_parts = []
    for obj in objects:
        address = obj.get("address")
        if isinstance(address, dict):
            locality = address.get("addressLocality")
            region = address.get("addressRegion")
            postal = address.get("postalCode")
            address_parts.extend(x for x in (locality, region, postal) if isinstance(x, str))
    structured_address = " ".join(address_parts)

    rent = find_value(objects, ("price", "lowPrice", "rent", "monthlyRent"))
    currency = find_value(objects, ("priceCurrency", "currency"))
    surface = find_value(objects, ("floorSize", "surface", "surfaceArea", "livingArea"))
    if isinstance(surface, dict):
        surface = surface.get("value")
    unit = find_value(objects, ("unitText",))
    if isinstance(surface, dict):
        surface = surface.get("value")

    apartment_type = find_value(objects, ("name", "category", "additionalType"))
    if isinstance(apartment_type, list):
        apartment_type = " ".join(map(str, apartment_type))
    apartment_type = normalize_text(apartment_type)
    # A generic page title is not necessarily the apartment type.
    if apartment_type and not re.search(r"\b(studio|T\s?\d+|\d+\s*pièces?)\b", apartment_type, re.I):
        apartment_type = None

    district = first_match(r"(Paris\s+\d{1,2}(?:er|ème|e))", structured_address + " " + combined)
    rent_value = number_value(rent)
    surface_value = number_value(surface)
    if surface_value is not None and unit and str(unit).lower() in ("sqft", "square foot", "square feet"):
        surface_value *= 0.092903

    details = {
        "type": apartment_type or first_match(r"\b((?:Studio|T\s?\d+|\d+\s+pièces?))\b", combined),
        "surface": str(surface_value).rstrip("0").rstrip(".") if surface_value is not None else first_match(r"(\d+(?:[,.]\d+)?)\s*m²", combined),
        "arrondissement": district,
        "rent_cc": str(int(rent_value)) if rent_value is not None and rent_value.is_integer() else (str(rent_value) if rent_value is not None else first_match(r"(\d[\d\s.,]*)\s*€\s*(?:cc|/)", combined)),
        "rent_currency": normalize_text(currency) or "EUR",
        "rent_excluding_charges": first_match(r"Loyer hors charges\s+(\d[\d\s.,]*)\s*€", combined),
        "charges": first_match(r"(?:Provisions de charges|Charges)\s+(\d[\d\s.,]*)\s*€", combined),
        "bedrooms": first_match(r"(\d+)\s+chambre", combined),
        "floor": first_match(r"(\d+(?:er|ème|e)?\s+étage)", combined),
        "reference": first_match(r"(?:Référence logement|Référence)\s*[:#]?\s*([A-Z0-9 -]{3,})", combined),
        "features": [feature for feature in ("Parking", "Ascenseur", "Meublé") if re.search(feature, combined, re.I)],
        "description": first_match(r"À propos de ce bien\s+(.*?)(?:Diagnostic de performance|Le quartier)", combined) or None,
        "extraction_source": "structured+visible" if objects else "visible-text-fallback",
    }
    details["description"] = details["description"][:650] if details["description"] else None
    return details


def extract_listing_details(url, card_text):
    try:
        page_html = get_page(url)
        return extract_listing_details_from_html(url, card_text, page_html)
    except Exception as exc:
        print(f"Detail-page extraction failed for {url}: {exc}", file=sys.stderr)
        # Keep the card as a limited fallback, but explicitly mark incomplete fields.
        return extract_listing_details_from_html(url, card_text, "<html></html>")


def validate_listing(url, details):
    """Return warnings rather than inventing values or rejecting an otherwise valid URL."""
    warnings = []
    if not url.startswith("https://www.inli.fr/"):
        warnings.append("Unexpected listing URL domain")
    if details.get("rent_cc") and number_value(details["rent_cc"]) is None:
        warnings.append("Rent value could not be parsed as a number")
    rent = number_value(details.get("rent_cc"))
    if rent is not None and not 100 <= rent <= 10000:
        warnings.append("Rent is outside the plausibility range 100–10000 EUR/month")
    area = number_value(details.get("surface"))
    if area is not None and not 8 <= area <= 500:
        warnings.append("Surface area is outside the plausibility range 8–500 m²")
    if details.get("arrondissement"):
        n = first_match(r"Paris\s+(\d{1,2})", details["arrondissement"])
        if n and not 1 <= int(n) <= 20:
            warnings.append("Invalid Paris arrondissement")
    return warnings


def display(value, suffix=""):
    return f"{value}{suffix}" if value else "Not specified by In'li"


def send_email(to_address, subject, body, html_body):
    api_key = os.getenv("RESEND_API_KEY")
    sender = os.getenv("EMAIL_FROM") or "onboarding@resend.dev"
    if not api_key:
        raise RuntimeError("RESEND_API_KEY is missing; refusing to save history without sending the alert.")
    payload = {
        "from": f"In'li Paris Alerts <{sender}>",
        "to": [to_address],
        "subject": subject,
        "text": body,
        "html": html_body,
    }
    response = requests.post(
        f"{RESEND_API}/emails",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    if response.status_code not in (200, 201, 202):
        raise RuntimeError(f"Resend API failed ({response.status_code}): {response.text}")
    result = response.json()
    email_id = result.get("id")
    if not email_id:
        raise RuntimeError(f"Resend accepted the request but returned no email ID: {result}")
    print(f"Resend accepted email for {to_address}; email ID: {email_id}")
    return email_id


def monitor_delivery_status():
    """Poll Resend's email endpoint for the last known event on previously sent emails."""
    if not DELIVERY_FILE.exists():
        return
    api_key = os.getenv("RESEND_API_KEY")
    if not api_key:
        print("Skipping delivery status checks: RESEND_API_KEY is missing.", file=sys.stderr)
        return
    data = json.loads(DELIVERY_FILE.read_text(encoding="utf-8"))
    changed = False
    for item in data.get("emails", []):
        if item.get("last_event") in ("delivered", "bounced", "complained"):
            continue
        email_id = item.get("id")
        if not email_id:
            continue
        try:
            response = requests.get(
                f"{RESEND_API}/emails/{email_id}",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=20,
            )
            if response.status_code == 404:
                print(f"Resend no longer has email record {email_id}.")
                continue
            response.raise_for_status()
            info = response.json()
            event = info.get("last_event")
            if event and event != item.get("last_event"):
                item["last_event"] = event
                item["last_checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                changed = True
                print(f"Delivery status for {email_id}: {event}")
        except requests.RequestException as exc:
            print(f"Could not check delivery status for {email_id}: {exc}", file=sys.stderr)
    if changed:
        DELIVERY_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def record_email(email_id, subject, count):
    DELIVERY_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {"emails": []}
    if DELIVERY_FILE.exists():
        data = json.loads(DELIVERY_FILE.read_text(encoding="utf-8"))
    data.setdefault("emails", []).append({
        "id": email_id,
        "subject": subject,
        "listing_count": count,
        "accepted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "last_event": "accepted",
    })
    data["emails"] = data["emails"][-100:]
    DELIVERY_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")



def configured_max_rent():
    """Read an optional maximum monthly rent in EUR; blank means no filter."""
    raw = os.getenv("MAX_RENT_EUR", "").strip()
    if not raw:
        return None
    try:
        value = float(raw.replace(",", "."))
    except ValueError as exc:
        raise ValueError("MAX_RENT_EUR must be a positive number in euros, or left blank.") from exc
    if value <= 0:
        raise ValueError("MAX_RENT_EUR must be greater than zero, or left blank.")
    return value


def passes_price_filter(details, max_rent):
    """Keep unknown-price listings; exclude only listings proven above the cap."""
    if max_rent is None:
        return True
    rent = number_value(details.get("rent_cc"))
    return rent is None or rent <= max_rent


def format_listing(url, title):
    details = extract_listing_details(url, title)
    warnings = validate_listing(url, details)
    if warnings:
        print(f"Data-quality warnings for {url}: {'; '.join(warnings)}", file=sys.stderr)
    rows = [
        ("Apartment", display(details["type"])),
        ("Arrondissement", display(details["arrondissement"])),
        ("Surface area", display(details["surface"], " m²")),
        ("Bedrooms", display(details["bedrooms"])),
        ("Floor", display(details["floor"])),
        ("Rent excluding charges", display(details["rent_excluding_charges"], " €")),
        ("Monthly charges", display(details["charges"], " €")),
        ("Reference", display(details["reference"])),
        ("Features", ", ".join(details["features"]) if details["features"] else "Not specified"),
    ]
    text_lines = [
        f"NEW APARTMENT — {details['type'] or 'Apartment'}",
        f"Monthly rent (charges included): {display(details['rent_cc'], ' €')}",
        "",
    ]
    text_lines.extend(f"{label}: {value}" for label, value in rows)
    if warnings:
        text_lines.extend(["", "Data-quality notes: " + "; ".join(warnings)])
    if details["description"]:
        text_lines.extend(["", "Description:", details["description"]])
    text_lines.extend(["", f"VIEW APARTMENT: {url}"])
    text_lines.extend(["", f"Monitored page: {PAGE_URL}"])

    html_rows = "".join(
        "<tr>"
        f"<td style='padding:11px 12px;border-bottom:1px solid #edf0f3;color:#667085;font-size:13px;width:44%;'>{escape(label)}</td>"
        f"<td style='padding:11px 12px;border-bottom:1px solid #edf0f3;color:#182230;font-size:14px;font-weight:600;'>{escape(str(value))}</td>"
        "</tr>"
        for label, value in rows
    )
    rent = escape(display(details["rent_cc"], " €"))
    location = escape(details["arrondissement"] or "Paris")
    title_text = escape(details["type"] or "New apartment")
    warning_html = (
        "<div style='margin-top:14px;padding:12px 14px;background:#fff8e7;border:1px solid #f4dfaa;"
        "border-radius:8px;color:#765719;font-size:12px;line-height:1.5;'>"
        f"<strong>Data-quality notes:</strong> {escape('; '.join(warnings))}</div>"
        if warnings else ""
    )
    description_html = (
        "<div style='padding:16px 20px 4px;color:#475467;font-size:14px;line-height:1.6;'>"
        "<strong style='color:#182230;'>About this apartment</strong>"
        f"<p style='margin:8px 0 0;'>{escape(details['description'])}</p></div>"
        if details["description"] else ""
    )
    safe_url = escape(url, quote=True)
    html_body = (
        "<!doctype html><html><body style='margin:0;padding:24px 12px;background:#f3f5f8;"
        "font-family:Arial,Helvetica,sans-serif;color:#182230;'>"
        "<div style='max-width:620px;margin:0 auto;'>"
        "<div style='padding:18px 22px;background:#182b49;border-radius:14px 14px 0 0;color:#ffffff;'>"
        "<div style='font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:#cbd5e1;'>"
        "IN'LI PARIS ALERT</div>"
        "<h1 style='margin:8px 0 0;font-size:22px;line-height:1.3;color:#ffffff;'>A new apartment is available</h1>"
        "</div>"
        "<div style='background:#ffffff;border:1px solid #e6eaf0;border-top:0;border-radius:0 0 14px 14px;"
        "overflow:hidden;'>"
        "<div style='padding:22px 20px 16px;'>"
        f"<div style='font-size:12px;color:#667085;text-transform:uppercase;letter-spacing:.6px;'>{location}</div>"
        f"<h2 style='margin:6px 0 14px;font-size:20px;color:#182230;'>{title_text}</h2>"
        "<div style='padding:14px 16px;background:#f0f5ff;border-radius:10px;'>"
        "<div style='font-size:12px;color:#475467;'>MONTHLY RENT · CHARGES INCLUDED</div>"
        f"<div style='margin-top:4px;font-size:27px;font-weight:700;color:#183b70;'>{rent}</div>"
        "</div></div>"
        f"<table role='presentation' style='width:100%;border-collapse:collapse;padding:0 8px;'>{html_rows}</table>"
        f"{description_html}"
        "<div style='padding:22px 20px 20px;text-align:center;'>"
        f"<a href='{safe_url}' style='display:inline-block;padding:14px 24px;background:#1769e0;"
        "border-radius:8px;color:#ffffff;text-decoration:none;font-size:15px;font-weight:700;'>"
        "View apartment on In'li</a>"
        "<p style='margin:12px 0 0;color:#667085;font-size:12px;'>"
        "Open the listing to see the full details and apply on In'li.</p>"
        f"{warning_html}"
        "</div></div>"
        "<div style='padding:18px 8px;text-align:center;color:#98a2b3;font-size:11px;line-height:1.6;'>"
        "You received this automatic alert because a new listing matched your In'li Paris monitor.<br>"
        f"<a href='{escape(PAGE_URL, quote=True)}' style='color:#667085;'>View monitored listings</a>"
        "</div></div></body></html>"
    )
    return "\n".join(text_lines), html_body, details


def main():
    monitor_delivery_status()
    current = fetch_listings()
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    if STATE_FILE.exists():
        previous = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        known_urls = set(previous.get("urls", []))
        new_items = {url: title for url, title in current.items() if url not in known_urls}
        if new_items:
            max_rent = configured_max_rent()
            if max_rent is not None:
                print(f"Maximum monthly rent filter enabled: {max_rent:g} EUR")
            text_blocks, html_blocks = [], []
            matched_count = 0
            for url, title in sorted(new_items.items()):
                body, html_body, details = format_listing(url, title)
                if not passes_price_filter(details, max_rent):
                    print(
                        f"Skipped above-budget listing ({details.get('rent_cc')} EUR > "
                        f"{max_rent:g} EUR): {url}"
                    )
                    continue
                if max_rent is not None and number_value(details.get("rent_cc")) is None:
                    print(f"Kept listing because rent could not be extracted: {url}")
                matched_count += 1
                text_blocks.append(body)
                html_blocks.append(html_body)
                print(f"New matching listing: {title} | {url} | source={details['extraction_source']}")
            if matched_count:
                subject = f"In'li Paris: {matched_count} new apartment(s)"
                body = (
                    f"{matched_count} new apartment(s) found on In'li Paris.\n\n"
                    + "\n\n------------------------------\n\n".join(text_blocks)
                    + f"\n\nPage monitored: {PAGE_URL}"
                )
                html_body = (
                    f"<h1>{matched_count} new apartment(s) on In'li Paris</h1>"
                    + "".join(html_blocks)
                    + f"<hr><p><a href='{escape(PAGE_URL, quote=True)}'>Monitored In'li page</a></p>"
                )
                email_id = send_email(ALERT_EMAIL, subject, body, html_body)
                record_email(email_id, subject, matched_count)
                print(f"Processed {matched_count} matching new listing(s).")
            else:
                print("New URLs were found, but none passed the active price filter.")
        else:
            print(f"No new listings. Currently tracking {len(current)}.")
    else:
        print(f"Initial baseline saved: {len(current)} existing listing(s); no email sent.")

    STATE_FILE.write_text(
        json.dumps({"urls": sorted(current)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
