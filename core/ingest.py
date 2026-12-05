import csv
import os
import re
import shutil
import subprocess
import zipfile
import zlib
from html import unescape
from pathlib import Path

SENT = re.compile(r"(?<=[.!?])\s+")
SUPPORTED = (".txt", ".md", ".csv", ".docx", ".pdf")


def chunk_text(text, source, max_chars=500):
    chunks, section = [], ""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    for p in paras:
        if all(line.lstrip().startswith("#") for line in p.splitlines()):
            section = p.splitlines()[-1].lstrip("# ").strip()  # headings label the next chunks, not answers
            continue
        if len(p) <= max_chars:
            pieces = [p]
        else:
            pieces, cur = [], ""
            for s in SENT.split(p):
                if cur and len(cur) + len(s) + 1 > max_chars:
                    pieces.append(cur)
                    cur = s
                else:
                    cur = (cur + " " + s).strip()
            if cur:
                pieces.append(cur)
        for piece in pieces:
            chunks.append({"id": f"{source}#{len(chunks) + 1}", "source": source, "section": section, "text": piece})
    return chunks


MAX_UNZIPPED = 20 * 1024 * 1024  # a 20 MB upload must not expand without bound


def read_docx(path):
    try:
        with zipfile.ZipFile(path) as z:
            if z.getinfo("word/document.xml").file_size > MAX_UNZIPPED:
                raise ValueError("Document is too large once unpacked (max 20 MB)")
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        raise ValueError(f"{os.path.basename(str(path))} is not a valid .docx file")
    xml = re.sub(r"</w:p>", "\n\n", xml)
    xml = re.sub(r"<w:tab/>", " ", xml)
    return unescape(re.sub(r"<[^>]+>", "", xml))


def _pdf_unescape(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n in "nrtbf":
                out.append({"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}[n])
                i += 2
            elif n in "()\\":
                out.append(n)
                i += 2
            elif n.isdigit():
                m = re.match(r"[0-7]{1,3}", s[i + 1:])
                oct_ = m.group(0) if m else "0"
                out.append(chr(int(oct_, 8)))
                i += 1 + len(oct_)
            elif n == "\n":
                i += 2
            else:
                out.append(n)
                i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _pdf_text(raw):
    """Pull text runs out of one PDF content stream (no font maps)."""
    s = raw.decode("latin-1", "replace")
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "(":
            depth, j, buf = 1, i + 1, []
            while j < len(s):
                ch = s[j]
                if ch == "\\" and j + 1 < len(s):
                    buf.append(s[j:j + 2])
                    j += 2
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                buf.append(ch)
                j += 1
            out.append(_pdf_unescape("".join(buf)))
            i = j
            continue
        if s.startswith("<<", i):
            i += 2
            continue
        if c == "<":
            j = s.find(">", i)
            if j == -1:
                break
            hx = re.sub(r"\s+", "", s[i + 1:j])
            if hx and len(hx) % 2 == 0 and re.fullmatch(r"[0-9A-Fa-f]+", hx):
                out.append(bytes.fromhex(hx).decode("latin-1"))
            i = j + 1
            continue
        m = re.match(r"(?:Td|TD|T\*|ET)\b", s[i:])
        if m:
            out.append("\n")
            i += m.end()
            continue
        i += 1
    text = "".join(out)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _read_pdf_builtin(path):
    """Best-effort PDF text without poppler: plain and FlateDecode streams."""
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(b"%PDF"):
        raise RuntimeError(f"{os.path.basename(str(path))} is not a valid PDF file")
    pages = []
    for m in re.finditer(rb"stream\r?\n", data):
        start = m.end()
        end = data.find(b"endstream", start)
        if end == -1:
            continue
        chunk = data[start:end].rstrip(b"\r\n")
        header = data[max(0, m.start() - 400):m.start()]
        if b"FlateDecode" in header:
            try:
                chunk = zlib.decompress(chunk)
            except zlib.error:
                try:
                    chunk = zlib.decompressobj().decompress(chunk)
                except zlib.error:
                    continue
        text = _pdf_text(chunk)
        if text:
            pages.append(text)
    return "\n\n".join(pages)


def read_pdf(path):
    """PDF text via poppler, or a built-in extractor when poppler is absent."""
    exe = shutil.which("pdftotext")
    if exe:
        out = subprocess.run([exe, "-layout", str(path), "-"], capture_output=True, text=True, timeout=120)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.replace("\f", "\n\n")
    text = _read_pdf_builtin(path)
    readable = sum(1 for ch in text if ch.isprintable() or ch in "\n\t")
    if len(text.strip()) < 20 or readable < 0.8 * max(1, len(text)):
        raise RuntimeError(
            f"Could not extract text from {os.path.basename(str(path))}. "
            "Scanned or font-encoded PDFs need poppler/OCR; upload a text-based PDF or .docx")
    return text


def load_file(path):
    p = Path(path)
    suf = p.suffix.lower()
    # Optional at-rest decryption (no-op when unencrypted or no key/lib).
    try:
        from core import atrest as _atrest
        raw = p.read_bytes()
        dec = _atrest.decrypt(raw)
        encrypted = (dec is not raw) and _atrest.is_encrypted(raw)
    except Exception:
        raw = None
        dec = None
        encrypted = False
    if encrypted and suf in (".docx", ".pdf"):
        import tempfile, os as _os
        fd, tmp = tempfile.mkstemp(suffix=suf)
        try:
            with _os.fdopen(fd, "wb") as fh:
                fh.write(dec)
            p = Path(tmp)
            raw = None
        except Exception:
            pass
    if suf in (".txt", ".md"):
        if encrypted and dec is not None:
            text = dec.decode("utf-8", errors="replace")
        else:
            text = p.read_text(encoding="utf-8", errors="replace")
    elif suf == ".csv":
        if encrypted and dec is not None:
            import io
            text = "\n\n".join(" | ".join(r) for r in csv.reader(
                io.StringIO(dec.decode("utf-8", errors="replace"))) if any(c.strip() for c in r))
        else:
            with p.open(newline="", encoding="utf-8", errors="replace") as f:
                text = "\n\n".join(" | ".join(r) for r in csv.reader(f) if any(c.strip() for c in r))
    elif suf == ".docx":
        text = read_docx(p)
    elif suf == ".pdf":
        text = read_pdf(p)
    else:
        raise ValueError(f"Unsupported file type: {suf} (supported: .txt .md .csv .docx .pdf)")
    # cleanup temp
    try:
        if encrypted and suf in (".docx", ".pdf") and str(p).startswith(tempfile.gettempdir() if 'tempfile' in globals() else __import__('tempfile').gettempdir()):
            os.remove(p)
    except Exception:
        pass
    return chunk_text(text, os.path.basename(str(path)))


def load_dir(directory):
    chunks = []
    for p in sorted(Path(directory).iterdir()):
        if p.is_file() and p.suffix.lower() in SUPPORTED:
            chunks.extend(load_file(p))
    return chunks
