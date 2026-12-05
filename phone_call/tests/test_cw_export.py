import unittest

from cw_export import from_native


class ComplaintExportTests(unittest.TestCase):
    def test_original_complaint_wins_over_professional_rewrite(self):
        values = from_native(
            {
                "subject": "VAT problem",
                "complaint_raw": "Original complaint written by the user.",
                "complaint_professional": "Professionally rewritten complaint.",
            },
            "user@example.com",
        )
        self.assertEqual(
            values["complaint.narrative"],
            "Original complaint written by the user.",
        )

    def test_subject_fills_description_when_complaint_body_is_empty(self):
        values = from_native(
            {
                "subject": "Budget did not include VAT 22% in car rental cost",
                "complaint_raw": "",
                "complaint_professional": "",
            },
            "user@example.com",
        )
        self.assertEqual(
            values["complaint.narrative"],
            "Budget did not include VAT 22% in car rental cost",
        )


if __name__ == "__main__":
    unittest.main()
