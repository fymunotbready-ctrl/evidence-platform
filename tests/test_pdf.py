import os
import tempfile
import unittest
import zlib

from core.ingest import _read_pdf_builtin, load_file, read_pdf


def make_pdf(lines, compress=True):
    """Minimal PDF with one text page. Enough for the built-in extractor."""
    content = ["BT /F1 12 Tf 50 700 Td 14 TL"]
    for line in lines:
        escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        content.append("(%s) Tj T*" % escaped)
    content.append("ET")
    raw = "\n".join(content).encode("latin-1")
    stream = zlib.compress(raw) if compress else raw
    obj4 = (b"<< /Length %d%s >>\nstream\n" % (len(stream), b" /Filter /FlateDecode" if compress else b"")
            + stream + b"\nendstream")
    body = (b"%PDF-1.4\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>\nendobj\n"
            b"4 0 obj\n" + obj4 + b"\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")
    return body


class PdfIngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def write(self, data, name="policy.pdf"):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_flate_pdf_text_is_extracted(self):
        path = self.write(make_pdf(["All customer data is encrypted at rest with AES-256.",
                                    "Backups run daily and are retained for 35 days."]))
        text = _read_pdf_builtin(path)
        self.assertIn("encrypted at rest with AES-256", text)
        self.assertIn("Backups run daily", text)

    def test_uncompressed_pdf_text_is_extracted(self):
        path = self.write(make_pdf(["MFA is required for all staff."], compress=False))
        self.assertIn("MFA is required", _read_pdf_builtin(path))

    def test_parentheses_and_escapes_survive(self):
        path = self.write(make_pdf([r"Access reviews (quarterly) use least-privilege."]))
        self.assertIn("Access reviews (quarterly)", _read_pdf_builtin(path))

    def test_pdf_chunks_carry_the_filename_as_source(self):
        path = self.write(make_pdf(["We require MFA for all staff accounts."]), "security.pdf")
        chunks = load_file(path)
        self.assertTrue(chunks)
        self.assertTrue(all(c["source"] == "security.pdf" for c in chunks))

    def test_non_pdf_is_rejected_clearly(self):
        path = self.write(b"not a pdf at all")
        with self.assertRaises(RuntimeError):
            read_pdf(path)

    def test_pdf_without_text_says_ocr_is_needed(self):
        # A page with no text operators, only an image placeholder.
        body = (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
                b"4 0 obj\n<< /Length 8 >>\nstream\nq 0 0 0 0 re f\nendstream\nendobj\n"
                b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")
        with self.assertRaises(RuntimeError) as cm:
            read_pdf(self.write(body))
        self.assertIn("Could not extract text", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
