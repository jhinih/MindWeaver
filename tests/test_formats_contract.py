import unittest

from fastapi.testclient import TestClient

from backend import api


class TestSupportedFormats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(api.app)
        response = cls.client.get("/api/formats")
        cls.status = response.status_code
        cls.data = response.json()

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def test_document_extensions_are_complete_and_sorted(self):
        self.assertEqual(self.status, 200)
        expected = {
            ".md", ".markdown", ".txt", ".html", ".htm", ".docx",
            ".pdf", ".png", ".jpg", ".jpeg", ".bmp",
        }
        self.assertEqual(set(self.data["formats"]), expected)
        self.assertEqual(self.data["formats"], sorted(self.data["formats"]))

    def test_import_formats_match_supported_mindmap_types(self):
        self.assertEqual(set(self.data["import_formats"]), {
            "json", "markdown", "opml", "xmind", "freemind", "puml",
        })
        self.assertEqual(self.data["import_formats"]["opml"], "OPML")

    def test_upload_limit_and_ocr_hint_are_exposed(self):
        self.assertEqual(self.data["max_upload_mb"], 20)
        self.assertEqual(self.data["max_upload_mb"] * 1024 * 1024, api.MAX_UPLOAD)
        self.assertIn("OCR", self.data["hint"])


if __name__ == "__main__":
    unittest.main()
