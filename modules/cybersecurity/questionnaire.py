import csv
import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from core.ingest import read_pdf
from core.verify import export_fields

HEADERS = ("question", "questions", "control", "requirement")
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NUMBERED = re.compile(r"^\s*(\d+[\.\)]|Q\d+[\.\):]?)\s+\S")
BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
MAX_PART = 20 * 1024 * 1024  # a 20 MB upload must not expand without bound


def _part(z, name):
    if z.getinfo(name).file_size > MAX_PART:
        raise ValueError("File is too large once unpacked (max 20 MB)")
    return z.read(name)


def _ext(path):
    return os.path.splitext(str(path))[1].lower()


def _col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _col_letters(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _xlsx_rows(path):
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ValueError(f"{os.path.basename(str(path))} is not a valid .xlsx file")
    with z:
        sst = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(_part(z, "xl/sharedStrings.xml"))
            sst = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in root.iter(NS + "si")]
        sheets = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[0]))
        if not sheets:
            raise ValueError("No worksheet found in the .xlsx file")
        root = ET.fromstring(_part(z, sheets[0]))
        out = []
        for row in root.iter(NS + "row"):
            cells, nxt = {}, 0
            for c in row.iter(NS + "c"):
                ref = c.get("r") or ""
                m = re.match(r"([A-Za-z]+)", ref)
                idx = _col_index(m.group(1)) if m else nxt
                nxt = idx + 1
                t, v = c.get("t"), c.find(NS + "v")
                if t == "s" and v is not None and v.text is not None:
                    val = sst[int(v.text)] if int(v.text) < len(sst) else ""
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(NS + "t"))
                else:
                    val = v.text if v is not None and v.text else ""
                cells[idx] = val
            if cells:
                out.append([cells.get(i, "") for i in range(max(cells) + 1)])
        return out


def _write_xlsx(path, rows):
    def cell(r, c, v):
        v = BAD_XML.sub("", str(v))
        return f'<c r="{_col_letters(c)}{r}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>'
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><cols>'
             '<col min="1" max="1" width="60" customWidth="1"/><col min="2" max="2" width="80" customWidth="1"/>'
             '</cols><sheetData>' +
             "".join(f'<row r="{r}">' + "".join(cell(r, c, v) for c, v in enumerate(row)) + "</row>"
                     for r, row in enumerate(rows, 1)) + "</sheetData></worksheet>")
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Answers" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)


def _docx_questions(path):
    try:
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(_part(z, "word/document.xml"))
    except (zipfile.BadZipFile, KeyError):
        raise ValueError(f"{os.path.basename(str(path))} is not a valid .docx file")
    qs = []
    for p in root.iter(W + "p"):
        t = re.sub(r"\s+", " ", "".join(x.text or "" for x in p.iter(W + "t"))).strip()
        if t and (t.endswith("?") or NUMBERED.match(t)) and len(t) > 10:
            qs.append(t)
    return qs


def _docx_answer_text(r):
    ans = r.get("final_answer") if r.get("final_answer") is not None else r.get("answer", "")
    if r.get("needs_review"):
        status = "needs_review"
    elif r.get("reused"):
        status = "reused"
    else:
        status = "ok"
    return f"Answer: {ans} [{status}]"


def _write_docx_answers(original_path, out_path, results):
    """Copy an original .docx and append an answer paragraph after each
    question paragraph, preserving the original layout and all other parts."""
    ET.register_namespace("w", "http://schemas.openxmlformats.org/wordprocessingml/2006/main")
    ans_map = {}
    for r in results or []:
        q = str(r.get("question") or "").strip()
        if q:
            ans_map[q] = _docx_answer_text(r)
    with zipfile.ZipFile(original_path) as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    root = ET.fromstring(data["word/document.xml"])
    body = root.find(W + "body")
    if body is None:
        raise ValueError("Invalid .docx: missing body")
    new_children = []
    for child in list(body):
        new_children.append(child)
        if child.tag == W + "p":
            text = re.sub(r"\s+", " ", "".join(x.text or "" for x in child.iter(W + "t"))).strip()
            matched = None
            for q, ans_text in ans_map.items():
                if text == q or (q and (q in text or text in q)):
                    matched = ans_text
                    break
            if matched:
                p = ET.Element(W + "p")
                r_el = ET.SubElement(p, W + "r")
                t_el = ET.SubElement(r_el, W + "t")
                t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                t_el.text = matched
                new_children.append(p)
    for c in list(body):
        body.remove(c)
    for c in new_children:
        body.append(c)
    data["word/document.xml"] = ET.tostring(root, xml_declaration=True, encoding="UTF-8")
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names:
            zout.writestr(n, data[n])


def _write_docx_minimal(out_path, results):
    """Fallback when no original is available: a valid .docx with Q&A."""
    body = ['<w:body>']
    for r in results or []:
        q = BAD_XML.sub("", str(r.get("question") or ""))
        body.append(f'<w:p><w:r><w:t xml:space="preserve">{escape(q)}</w:t></w:r></w:p>')
        body.append(f'<w:p><w:r><w:t xml:space="preserve">{_docx_answer_text(r)}</w:t></w:r></w:p>')
    body.append('</w:body>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           + "".join(body) + '</w:document>')
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": doc,
    }
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)


# --- PDF questionnaires -------------------------------------------------

def _text_questions(text):
    """Question-shaped lines from extracted text (PDF or DOCX)."""
    qs = []
    for line in (text or "").splitlines():
        t = re.sub(r"\s+", " ", line).strip()
        if t and len(t) > 10 and (t.endswith("?") or NUMBERED.match(t)):
            qs.append(t)
    return qs


def _pdf_questions(path):
    """Text-based PDF only. Scanned PDFs get a clear, actionable error."""
    try:
        text = read_pdf(path)
    except (RuntimeError, OSError, ValueError) as e:
        raise ValueError(str(e) or "Could not read the PDF")
    return _text_questions(text)


# --- Legacy .xls questionnaires -----------------------------------------
# .xls is either an OLE2 compound file holding BIFF records or the XML
# SpreadsheetML dialect. Both are read with the standard library, so no
# optional package is needed for a text questionnaire.

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_END_CHAIN = 0xFFFFFFFA

_BIFF_BOF = 0x0809
_BIFF_SST = 0x00FC
_BIFF_CONTINUE = 0x003C
_BIFF_LABELSST = 0x00FD
_BIFF_LABEL = 0x0204
_BIFF_NUMBER = 0x0203
_BIFF_RK = 0x027E
_BIFF_MULRK = 0x00BD
_BIFF_BOOLERR = 0x0205


def _ole_stream(data, names):
    """Read one named stream out of an OLE2 compound file."""
    if len(data) < 512 or not data.startswith(_OLE_MAGIC):
        raise ValueError("not a valid .xls file")
    shift = struct.unpack_from("<H", data, 0x1E)[0]
    if shift not in (9, 12):
        raise ValueError("not a valid .xls file")
    size = 1 << shift
    fat_count = struct.unpack_from("<I", data, 0x2C)[0]
    dir_start = struct.unpack_from("<I", data, 0x30)[0]
    mini_cutoff = struct.unpack_from("<I", data, 0x38)[0]
    mini_start = struct.unpack_from("<I", data, 0x3C)[0]
    difat_start = struct.unpack_from("<I", data, 0x44)[0]
    difat_count = struct.unpack_from("<I", data, 0x48)[0]

    def sector(n):
        off = (n + 1) * size
        return data[off:off + size]

    difat = list(struct.unpack_from("<109I", data, 0x4C))
    nxt = difat_start
    seen = set()
    for _ in range(min(difat_count, len(data) // size + 1)):
        if nxt >= _END_CHAIN or nxt in seen:
            break
        seen.add(nxt)
        entries = struct.unpack("<%dI" % (size // 4), sector(nxt))
        difat.extend(entries[:-1])
        nxt = entries[-1]

    fat = []
    for n in difat[:fat_count]:
        if n >= _END_CHAIN:
            continue
        fat.extend(struct.unpack("<%dI" % (size // 4), sector(n)))

    def chain(start, table):
        out, used, n = [], set(), start
        while n < _END_CHAIN and n not in used and n < len(table):
            used.add(n)
            out.append(n)
            n = table[n]
        return out

    directory = b"".join(sector(n) for n in chain(dir_start, fat))
    entries, root = {}, None
    for i in range(0, len(directory) - 127, 128):
        e = directory[i:i + 128]
        name_len = struct.unpack_from("<H", e, 64)[0]
        if name_len < 2 or name_len > 64:
            continue
        name = e[:name_len - 2].decode("utf-16-le", "replace")
        etype = e[66]
        start = struct.unpack_from("<I", e, 116)[0]
        length = struct.unpack_from("<Q", e, 120)[0]
        if etype == 5:
            root = (start, length)
        elif etype == 2:
            entries[name] = (start, length)
    name = next((n for n in names if n in entries), None)
    if name is None:
        raise ValueError("No Excel workbook found in the .xls file")
    start, length = entries[name]
    if length < mini_cutoff:
        if root is None:
            raise ValueError("No Excel workbook found in the .xls file")
        mini_fat = []
        for n in chain(mini_start, fat):
            mini_fat.extend(struct.unpack("<%dI" % (size // 4), sector(n)))
        container = b"".join(sector(n) for n in chain(root[0], fat))
        blob = b"".join(container[n * 64:(n + 1) * 64] for n in chain(start, mini_fat))
    else:
        blob = b"".join(sector(n) for n in chain(start, fat))
    return blob[:length]


class _SstReader:
    """Read the shared string table across SST/CONTINUE record chunks."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.ci = 0
        self.pos = 0
        self.compressed = True

    def _next(self):
        while self.ci < len(self.chunks):
            chunk = self.chunks[self.ci]
            if self.pos < len(chunk):
                return True
            self.ci += 1
            self.pos = 0
            if self.ci < len(self.chunks) and self.chunks[self.ci]:
                self.compressed = bool(self.chunks[self.ci][0] & 1)
                self.pos = 1
        return False

    def read(self, n):
        out = bytearray()
        while n > 0 and self._next():
            chunk = self.chunks[self.ci]
            take = min(n, len(chunk) - self.pos)
            out += chunk[self.pos:self.pos + take]
            self.pos += take
            n -= take
        return bytes(out)

    def skip(self, n):
        while n > 0:
            part = self.read(min(n, 4096))
            if not part:
                break
            n -= len(part)

    def read_char(self):
        while self._next():
            chunk = self.chunks[self.ci]
            if self.compressed:
                b = chunk[self.pos]
                self.pos += 1
                return chr(b) if b else ""
            if self.pos + 1 < len(chunk):
                c = struct.unpack_from("<H", chunk, self.pos)[0]
                self.pos += 2
                return chr(c) if c else ""
            self.ci += 1
            self.pos = 0
            if self.ci < len(self.chunks) and self.chunks[self.ci]:
                self.compressed = bool(self.chunks[self.ci][0] & 1)
                self.pos = 1
        return ""


def _xls_string_table(chunks):
    if not chunks:
        return []
    reader = _SstReader(chunks)
    head = reader.read(8)
    if len(head) < 8:
        return []
    _total, unique = struct.unpack("<II", head)
    out = []
    for _ in range(min(unique, 100000)):
        hdr = reader.read(3)
        if len(hdr) < 3:
            break
        cch = struct.unpack_from("<H", hdr, 0)[0]
        flags = hdr[2]
        reader.compressed = bool(flags & 1)
        text = "".join(reader.read_char() for _ in range(cch))
        if flags & 0x08:
            b = reader.read(2)
            reader.skip(4 * (struct.unpack("<H", b)[0] if len(b) == 2 else 0))
        if flags & 0x04:
            b = reader.read(4)
            reader.skip(struct.unpack("<I", b)[0] if len(b) == 4 else 0)
        out.append(text)
    return out


def _xls_rk(value):
    if value & 0x02:
        n = value >> 2
        if n & 0x20000000:
            n -= 0x40000000
        num = float(n)
    else:
        num = struct.unpack("<d", struct.pack("<Q", (value & 0xFFFFFFFC) << 32))[0]
    if value & 0x01:
        num /= 100.0
    return num


def _xls_num(num):
    if isinstance(num, float):
        return str(int(num)) if num.is_integer() else ("%.12g" % num)
    return str(num)


def _biff_rows(stream):
    records, i = [], 0
    while i + 4 <= len(stream):
        code, length = struct.unpack_from("<HH", stream, i)
        if i + 4 + length > len(stream):
            break
        records.append((code, stream[i + 4:i + 4 + length]))
        i += 4 + length
    if not records:
        raise ValueError("No workbook records found in the .xls file")
    biff8 = True
    for code, data in records:
        if code == _BIFF_BOF and len(data) >= 2:
            biff8 = struct.unpack_from("<H", data, 0)[0] >= 0x0600
            break

    sst, idx = [], 0
    while idx < len(records):
        code, data = records[idx]
        if code == _BIFF_SST:
            chunks = [data]
            j = idx + 1
            while j < len(records) and records[j][0] == _BIFF_CONTINUE:
                chunks.append(records[j][1])
                j += 1
            sst = _xls_string_table(chunks)
            idx = j
            continue
        idx += 1

    cells = {}

    def put(row, col, value):
        if value not in ("", None):
            cells.setdefault(row, {}).setdefault(col, str(value))

    for code, data in records:
        try:
            if code == _BIFF_LABELSST and len(data) >= 10:
                row, col = struct.unpack_from("<HH", data, 0)
                k = struct.unpack_from("<I", data, 6)[0]
                put(row, col, sst[k] if k < len(sst) else "")
            elif code == _BIFF_LABEL and len(data) >= 9:
                row, col = struct.unpack_from("<HH", data, 0)
                cch = struct.unpack_from("<H", data, 6)[0]
                if biff8:
                    flags = data[8]
                    start = 9
                    if flags & 1:
                        put(row, col, data[start:start + 2 * cch].decode("utf-16-le", "replace"))
                    else:
                        put(row, col, data[start:start + cch].decode("latin-1", "replace"))
                else:
                    put(row, col, data[8:8 + cch].decode("latin-1", "replace"))
            elif code == _BIFF_NUMBER and len(data) >= 14:
                row, col = struct.unpack_from("<HH", data, 0)
                put(row, col, _xls_num(struct.unpack_from("<d", data, 6)[0]))
            elif code == _BIFF_RK and len(data) >= 10:
                row, col = struct.unpack_from("<HH", data, 0)
                put(row, col, _xls_num(_xls_rk(struct.unpack_from("<I", data, 6)[0])))
            elif code == _BIFF_MULRK and len(data) >= 12:
                row = struct.unpack_from("<H", data, 0)[0]
                first = struct.unpack_from("<H", data, 2)[0]
                count = (len(data) - 6) // 6
                for k in range(max(0, count)):
                    value = struct.unpack_from("<I", data, 6 + k * 6)[0]
                    put(row, first + k, _xls_num(_xls_rk(value)))
            elif code == _BIFF_BOOLERR and len(data) >= 8:
                row, col = struct.unpack_from("<HH", data, 0)
                if not data[7]:
                    put(row, col, "TRUE" if data[6] else "FALSE")
        except (struct.error, IndexError):
            continue

    rows = []
    for row in sorted(cells):
        line = cells[row]
        rows.append([line.get(c, "") for c in range(max(line) + 1)])
    return rows


def _spreadsheetml_rows(data):
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise ValueError("not a valid .xls file")
    rows = []
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "Row":
            continue
        cells, next_col = [], 0
        for cell in elem:
            if cell.tag.rsplit("}", 1)[-1] != "Cell":
                continue
            idx = None
            for key, value in cell.attrib.items():
                if key.rsplit("}", 1)[-1] == "Index":
                    try:
                        idx = int(value) - 1
                    except ValueError:
                        idx = None
            if idx is not None:
                while len(cells) < idx:
                    cells.append("")
                next_col = idx
            while len(cells) < next_col:
                cells.append("")
            text = "".join(t.text or "" for t in cell.iter()
                           if t.tag.rsplit("}", 1)[-1] == "Data")
            cells.append(text)
            next_col += 1
        if cells:
            rows.append(cells)
    return rows


def _xls_rows(path):
    with open(path, "rb") as f:
        data = f.read()
    if data.startswith(_OLE_MAGIC):
        return _biff_rows(_ole_stream(data, ("Workbook", "Book")))
    head = data[:4096]
    if b"<Workbook" in head or b"urn:schemas-microsoft-com:office:spreadsheet" in head:
        return _spreadsheetml_rows(data)
    raise ValueError(f"{os.path.basename(str(path))} is not a valid .xls file")


def _load_rows(path):
    ext = _ext(path)
    if ext == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as f:
            return [r for r in csv.reader(f) if r and any(c.strip() for c in r)]
    if ext == ".xlsx":
        return [r for r in _xlsx_rows(path) if any(str(c).strip() for c in r)]
    if ext == ".xls":
        return [r for r in _xls_rows(path) if any(str(c).strip() for c in r)]
    raise ValueError(f"Unsupported questionnaire type '{ext}'. Use .csv, .xlsx, .xls or .docx")


def _write_xls(path, rows):
    """Write a SpreadsheetML .xls file (readable by Excel and by read_questions)."""
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"',
            ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">',
            '<Worksheet><Table>']
    for row in rows:
        body.append("<Row>")
        for v in row:
            body.append('<Cell><Data ss:Type="String">%s</Data></Cell>' % escape(BAD_XML.sub("", str(v))))
        body.append("</Row>")
    body.append("</Table></Worksheet></Workbook>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(body))


def _save_rows(path, rows):
    ext = _ext(path)
    if ext == ".xlsx":
        _write_xlsx(path, rows)
    elif ext == ".xls":
        _write_xls(path, rows)
    else:
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)


def read_questions(path):
    ext = _ext(path)
    if ext == ".docx":
        return _docx_questions(path)
    if ext == ".pdf":
        return _pdf_questions(path)
    rows = _load_rows(path)
    if not rows:
        return []
    header = [str(c).strip().lower() for c in rows[0]]
    col = 0
    for name in HEADERS:
        if name in header:
            col = header.index(name)
            rows = rows[1:]
            break
    return [str(r[col]).strip() for r in rows if len(r) > col and str(r[col]).strip()]


def write_answers(path, results, original=None):
    """Write answers with each answer's verification outcome and the provider
    that was used, so an export always says how it was checked."""
    if _ext(path) == ".docx":
        if original and os.path.isfile(str(original)):
            _write_docx_answers(str(original), str(path), results)
        else:
            _write_docx_minimal(str(path), results)
        return
    info = export_fields()
    try:
        from . import frameworks as _fw
    except Exception:
        _fw = None
    rows = [["question", "answer", "confidence", "source", "status",
             "verification", "provider_mode", "local_only", "frameworks"]]
    for r in results:
        src = r["citations"][0]["chunk_id"] if r["citations"] else ""
        fws = r.get("frameworks")
        if fws is None and _fw is not None:
            fws = _fw.tag(r["question"], r["answer"])
        if r.get("needs_review"):
            status = "needs_review"
        elif r.get("reused"):
            status = "reused"
        else:
            status = "ok"
        rows.append([r["question"], r["answer"], r["confidence"], src, status,
                     r.get("verification", "skipped"), info["provider_mode"], info["local_only"],
                     ",".join(fws or [])])
    _save_rows(path, rows)


def finalize(out_csv, final_csv, queue_items):
    """Merge human review decisions into the answered file (.csv or .xlsx).

    The provider mode and local-only flag come from the answers file (the run
    that produced them); they are recorded in the final export too.
    """
    info = export_fields()
    data = _load_rows(out_csv)
    head = [str(c).strip() for c in data[0]]
    rows = [dict(zip(head, [str(c) for c in r] + [""] * (len(head) - len(r)))) for r in data[1:]]
    final = []
    for r in rows:
        ans, status = r["answer"], ("reused" if r["status"] == "reused"
                                    else ("auto" if r["status"] == "ok" else "PENDING REVIEW"))
        reviewer = ""
        if r["status"] != "ok":
            for it in reversed(queue_items):
                if it["question"] == r["question"]:
                    reviewer = it.get("reviewer") or ""
                    if it["status"] == "approved":
                        status = "approved"
                    elif it["status"] == "edited":
                        ans, status = it["final_answer"], "edited"
                    elif it["status"] == "rejected":
                        ans, status = "", "rejected"
                    break
        fws = r.get("frameworks") or ""
        if not fws:
            try:
                from . import frameworks as _fw
                fws = ",".join(_fw.tag(r["question"], ans))
            except Exception:
                fws = ""
        final.append([r["question"], ans, r["source"], status,
                      r.get("verification") or "",
                      r.get("provider_mode") or info["provider_mode"],
                      r.get("local_only") or info["local_only"], reviewer,
                      fws])
    _save_rows(final_csv, [["question", "answer", "source", "status",
                            "verification", "provider_mode", "local_only",
                            "reviewer", "frameworks"]] + final)
    return final
