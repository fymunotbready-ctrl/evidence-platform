import os
import struct
import tempfile
import unittest
import zipfile

from modules.cybersecurity.questionnaire import _write_xlsx, finalize, read_questions, write_answers

DOCX = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:r><w:t>Security Questionnaire</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>1. Do you encrypt data at rest</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Do you require MFA for all staff?</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Thank you.</w:t></w:r></w:p></w:body></w:document>')
RES = [{"question": "Do you encrypt data?", "answer": "Yes.", "confidence": 0.9, "citations": [{"chunk_id": "p.md#1"}], "needs_review": False},
       {"question": "Pen test frequency?", "answer": "Not found", "confidence": 0.0, "citations": [], "needs_review": True}]
PDF = (b"%PDF-1.4\n1 0 obj << /Length 120 >>\nstream\n"
       b"BT (Do you encrypt data at rest?) Tj ET\n"
       b"BT (Do you require MFA for all staff?) Tj ET\n"
       b"endstream\nendobj\n%%EOF\n")


def _ole_entry(name, etype, start, size, child=0xFFFFFFFF):
    e = bytearray(128)
    raw = name.encode("utf-16-le") + b"\x00\x00"
    e[:len(raw)] = raw
    struct.pack_into("<H", e, 64, len(raw))
    e[66] = etype
    e[67] = 1
    struct.pack_into("<III", e, 68, 0xFFFFFFFF, 0xFFFFFFFF, child)
    struct.pack_into("<I", e, 116, start)
    struct.pack_into("<Q", e, 120, size)
    return bytes(e)


def _xls_workbook(stream):
    """A one-stream OLE2 compound file around BIFF records (test helper)."""
    size = 512
    n = (len(stream) + size - 1) // size
    hdr = bytearray(size)
    hdr[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", hdr, 0x18, 0x003E, 0x0003, 0xFFFE, 9, 6)
    struct.pack_into("<I", hdr, 0x28, 0)
    struct.pack_into("<I", hdr, 0x2C, 1)
    struct.pack_into("<I", hdr, 0x30, 1)
    struct.pack_into("<I", hdr, 0x38, 4096)
    struct.pack_into("<I", hdr, 0x3C, 0xFFFFFFFE)
    struct.pack_into("<I", hdr, 0x40, 0)
    struct.pack_into("<I", hdr, 0x44, 0xFFFFFFFE)
    struct.pack_into("<I", hdr, 0x48, 0)
    struct.pack_into("<I", hdr, 0x4C, 0)
    for i in range(1, 109):
        struct.pack_into("<I", hdr, 0x4C + 4 * i, 0xFFFFFFFF)
    fat = [0xFFFFFFFE, 0xFFFFFFFE]
    for i in range(n):
        fat.append(2 + i + 1 if i + 1 < n else 0xFFFFFFFE)
    fat += [0xFFFFFFFF] * (128 - len(fat))
    directory = (_ole_entry("Root Entry", 5, 0xFFFFFFFE, 0, child=1)
                 + _ole_entry("Workbook", 2, 2, len(stream)) + b"\x00" * 256)
    body = b"".join(struct.pack("<I", x) for x in fat[:128])
    return bytes(hdr) + body + directory + stream + b"\x00" * (n * size - len(stream))


def _biff_workbook(questions):
    def rec(code, data=b""):
        return struct.pack("<HH", code, len(data)) + data
    strings = b""
    for q in questions:
        strings += struct.pack("<HB", len(q), 0) + q.encode("utf-16-le")
    body = rec(0x0809, struct.pack("<HHHHI", 0x0600, 0x0005, 0, 0x0DBB, 0))
    body += rec(0x00FC, struct.pack("<II", len(questions), len(questions)) + strings)
    for i in range(len(questions)):
        body += rec(0x00FD, struct.pack("<HHHI", i + 1, 0, 15, i))
    body += rec(0x000A)
    body += rec(0x1234, b"\x00" * 4096)  # keeps the stream regular, not mini
    return body


class FormatTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def p(self, n):
        return os.path.join(self.d, n)

    def test_xlsx_roundtrip_and_header(self):
        _write_xlsx(self.p("q.xlsx"), [["Question", "Notes"], ["Do you use SSO?", ""], ["Is data backed up & tested?", "x"]])
        self.assertEqual(read_questions(self.p("q.xlsx")), ["Do you use SSO?", "Is data backed up & tested?"])

    def test_docx_questions(self):
        with zipfile.ZipFile(self.p("q.docx"), "w") as z:
            z.writestr("word/document.xml", DOCX)
        self.assertEqual(read_questions(self.p("q.docx")),
                         ["1. Do you encrypt data at rest", "Do you require MFA for all staff?"])

    def test_csv_still_works(self):
        open(self.p("q.csv"), "w").write("Question\nDo you log access?\n")
        self.assertEqual(read_questions(self.p("q.csv")), ["Do you log access?"])

    def test_text_based_pdf_questions(self):
        with open(self.p("q.pdf"), "wb") as f:
            f.write(PDF)
        self.assertEqual(read_questions(self.p("q.pdf")),
                         ["Do you encrypt data at rest?", "Do you require MFA for all staff?"])

    def test_xls_questions(self):
        with open(self.p("q.xls"), "wb") as f:
            f.write(_xls_workbook(_biff_workbook(["Do you log access?", "Is data encrypted?"])))
        self.assertEqual(read_questions(self.p("q.xls")), ["Do you log access?", "Is data encrypted?"])

    def test_spreadsheetml_xls_questions(self):
        xml = ('<?xml version="1.0"?><Workbook '
               'xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
               'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
               '<Worksheet><Table><Row><Cell><Data ss:Type="String">Question</Data></Cell></Row>'
               '<Row><Cell><Data ss:Type="String">Do you log access?</Data></Cell></Row>'
               '</Table></Worksheet></Workbook>')
        with open(self.p("x.xls"), "w") as f:
            f.write(xml)
        self.assertEqual(read_questions(self.p("x.xls")), ["Do you log access?"])

    def test_answers_and_finalize_xlsx(self):
        write_answers(self.p("out.xlsx"), RES)
        items = [{"question": "Pen test frequency?", "status": "edited", "final_answer": "Yearly."}]
        final = finalize(self.p("out.xlsx"), self.p("fin.xlsx"), items)
        self.assertEqual([f[3] for f in final], ["auto", "edited"])
        self.assertEqual(read_questions(self.p("fin.xlsx")), ["Do you encrypt data?", "Pen test frequency?"])

    def test_docx_write_back_roundtrip(self):
        with zipfile.ZipFile(self.p("q.docx"), "w") as z:
            z.writestr("word/document.xml", DOCX)
        res = [{"question": "Do you require MFA for all staff?", "answer": "Yes.",
                "confidence": 0.9, "citations": [{"chunk_id": "p.md#1"}],
                "needs_review": False}]
        write_answers(self.p("out.docx"), res, original=self.p("q.docx"))
        self.assertEqual(read_questions(self.p("out.docx")),
                         ["1. Do you encrypt data at rest", "Do you require MFA for all staff?"])
        with zipfile.ZipFile(self.p("out.docx")) as z:
            xml = z.read("word/document.xml").decode()
        self.assertIn("Yes.", xml)
        # original parts preserved
        with zipfile.ZipFile(self.p("out.docx")) as z:
            self.assertIn("word/document.xml", z.namelist())

    def test_docx_write_back_minimal(self):
        res = [{"question": "Q?", "answer": "A.", "confidence": 0.5,
                "citations": [], "needs_review": True}]
        write_answers(self.p("m.docx"), res)
        with zipfile.ZipFile(self.p("m.docx")) as z:
            xml = z.read("word/document.xml").decode()
        self.assertIn("A.", xml)

    def test_bad_inputs_are_clean_errors(self):
        open(self.p("bad.xlsx"), "w").write("not a zip")
        with self.assertRaises(ValueError):
            read_questions(self.p("bad.xlsx"))
        open(self.p("q.pdf"), "w").write("x")
        with self.assertRaises(ValueError):
            read_questions(self.p("q.pdf"))


if __name__ == "__main__":
    unittest.main()
