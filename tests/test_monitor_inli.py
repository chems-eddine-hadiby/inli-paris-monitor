import unittest
from pathlib import Path

from monitor_inli import (
    extract_listing_details_from_html,
    structured_objects,
    validate_listing,
)


class StructuredExtractionTests(unittest.TestCase):
    def test_saved_fixture_is_parseable(self):
        fixture = Path(__file__).parent / "fixtures" / "listing_structured.html"
        html = fixture.read_text(encoding="utf-8")
        details = extract_listing_details_from_html(
            "https://www.inli.fr/location-paris/t2-fixture", "T2 42 m²", html
        )
        self.assertEqual(details["surface"], "42")
        self.assertEqual(details["rent_cc"], "1250")
        self.assertEqual(details["arrondissement"], "Paris 11e")

    def test_jsonld_fields_are_preferred(self):
        html = """
        <html><head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "Apartment",
          "name": "T2 apartment",
          "floorSize": {"@type": "QuantitativeValue", "value": 42, "unitText": "MTR"},
          "offers": {"@type": "Offer", "price": "1250", "priceCurrency": "EUR"},
          "address": {"@type": "PostalAddress", "addressLocality": "Paris 11e"}
        }
        </script></head><body><p>Visible fallback: Studio 18 m²</p></body></html>
        """
        details = extract_listing_details_from_html(
            "https://www.inli.fr/location-paris/t2-demo", "Studio 18 m²", html
        )
        self.assertEqual(details["type"], "T2 apartment")
        self.assertEqual(details["surface"], "42")
        self.assertEqual(details["arrondissement"], "Paris 11e")
        self.assertEqual(details["rent_cc"], "1250")
        self.assertEqual(details["extraction_source"], "structured+visible")

    def test_visible_text_fallback(self):
        html = "<html><body><p>T3 Paris 15e 64 m² 1 800 € cc/mois</p></body></html>"
        details = extract_listing_details_from_html(
            "https://www.inli.fr/location-paris/t3-demo",
            "T3 Paris 15e 64 m² 1 800 € cc/mois",
            html,
        )
        self.assertEqual(details["type"], "T3")
        self.assertEqual(details["surface"], "64")
        self.assertEqual(details["arrondissement"], "Paris 15e")
        self.assertIn("1 800", details["rent_cc"])
        self.assertEqual(details["extraction_source"], "visible-text-fallback")

    def test_malformed_json_is_ignored(self):
        objects, _ = structured_objects(
            '<script type="application/ld+json">{ definitely not json }</script>'
        )
        self.assertEqual(objects, [])

    def test_validation_warns_on_implausible_values(self):
        details = {"rent_cc": "15000", "surface": "4", "arrondissement": "Paris 25e"}
        warnings = validate_listing("https://www.inli.fr/location-paris/demo", details)
        self.assertTrue(any("Rent" in warning for warning in warnings))
        self.assertTrue(any("Surface" in warning for warning in warnings))
        self.assertTrue(any("arrondissement" in warning for warning in warnings))

    def test_validation_accepts_plausible_values(self):
        details = {"rent_cc": "1250", "surface": "42", "arrondissement": "Paris 11e"}
        self.assertEqual(
            validate_listing("https://www.inli.fr/location-paris/demo", details), []
        )


if __name__ == "__main__":
    unittest.main()
