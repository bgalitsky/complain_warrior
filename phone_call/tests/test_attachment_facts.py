import tempfile
import unittest
from pathlib import Path

from cw_attachment_facts import extract_attachment_facts, enrich_values_from_attachments


class AttachmentFactTests(unittest.TestCase):
    def test_extracts_rental_agreement_without_sensitive_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = root / "rental.txt"
            document.write_text(
                "Rental Agreement Number : 350103025\n"
                "Passport no 666911878\nDriving Licence RUXX9947835368X36\n",
                encoding="utf-8",
            )
            facts, sources = extract_attachment_facts({"docs": [str(document)]}, root)
            self.assertEqual(facts, {"complaint.reference": "350103025"})
            self.assertEqual(sources["complaint.reference"], "rental.txt")
            self.assertNotIn("666911878", facts.values())

    def test_heading_does_not_capture_word_from_following_line(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = root / "budget.txt"
            document.write_text(
                "Rental Agreement\n"
                "Rental Agreement Number : 350103025\n",
                encoding="utf-8",
            )
            facts, _ = extract_attachment_facts({"docs": [str(document)]}, root)
            self.assertEqual(facts["complaint.reference"], "350103025")

    def test_explicit_database_value_wins(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = root / "invoice.txt"
            document.write_text("Invoice Number: NEW-12345", encoding="utf-8")
            values = enrich_values_from_attachments(
                {"docs": [str(document)]},
                {"complaint.reference": "SAVED-999"},
                root,
            )
            self.assertEqual(values["complaint.reference"], "SAVED-999")

    def test_rejects_file_outside_upload_root(self):
        with tempfile.TemporaryDirectory() as allowed, tempfile.TemporaryDirectory() as other:
            document = Path(other) / "rental.txt"
            document.write_text("Rental Agreement Number: 350103025", encoding="utf-8")
            facts, _ = extract_attachment_facts({"docs": [str(document)]}, allowed)
            self.assertEqual(facts, {})


if __name__ == "__main__":
    unittest.main()

