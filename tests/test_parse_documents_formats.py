from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from tools.parse_documents import parse_one

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "documents"


class ParseDocumentsFormatsTest(unittest.TestCase):
    def test_parse_md_fixture(self) -> None:
        self.assert_parses("sample.md", ".md", expects_sheet=False)

    def test_parse_txt_fixture(self) -> None:
        self.assert_parses("sample.txt", ".txt", expects_sheet=False)

    def test_parse_docx_fixture(self) -> None:
        self.assert_parses("sample.docx", ".docx", expects_sheet=False)

    @unittest.skipIf(importlib.util.find_spec("openpyxl") is None, "openpyxl not installed")
    def test_parse_xlsx_fixture(self) -> None:
        parsed = self.assert_parses("sample.xlsx", ".xlsx", expects_sheet=True)
        self.assertTrue(parsed["tables"])

    @unittest.skipIf(importlib.util.find_spec("fitz") is None, "PyMuPDF not installed")
    def test_parse_pdf_fixture(self) -> None:
        self.assert_parses("sample.pdf", ".pdf", expects_sheet=False)

    def assert_parses(self, filename: str, extension: str, *, expects_sheet: bool) -> dict:
        path = FIXTURE_DIR / filename
        item = {
            "file_id": f"file_{path.stem}",
            "source_path": str(path),
            "relative_path": filename,
            "file_name": filename,
            "extension": extension,
        }
        parsed = parse_one(item)
        self.assertEqual(parsed["file_id"], item["file_id"])
        self.assertTrue(parsed["pages"])
        first_page = parsed["pages"][0]
        self.assertEqual(first_page["file_id"], item["file_id"])
        self.assertEqual(first_page["parse_status"], "parsed")
        self.assertTrue(str(first_page.get("text", "")).strip())
        if expects_sheet:
            self.assertIn("sheet_name", first_page)
        else:
            self.assertIn("page_no", first_page)
        self.assertEqual(parsed["structure"]["parse_status"], "parsed")
        return parsed


if __name__ == "__main__":
    unittest.main()
