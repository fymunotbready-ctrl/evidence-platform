import json
import os
import re
import socket
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server import drive

FOLDERS = {"folder-a": ["f1", "f2"], "empty": []}
FILES = {
    "f1": {"id": "f1", "name": "security.md", "mimeType": "text/markdown",
           "parents": ["folder-a"], "body": b"# Policy\nData is encrypted at rest.\n"},
    "f2": {"id": "f2", "name": "Acme questionnaire", "mimeType": "application/vnd.google-apps.spreadsheet",
           "parents": ["folder-a"], "body": b"Question\nDo you log access?\n"},
}
STORE = {}


def _reset():
    STORE.clear()
    STORE.update({"token": "test-token", "uploads": [], "requests": []})


class FakeDrive(BaseHTTPRequestHandler):
    """A tiny Drive v3 surface: list, metadata, media, export, multipart upload."""

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        if self.headers.get("Authorization") != "Bearer " + STORE["token"]:
            # A body that must never reach an error message.
            self._send(401, b'{"error":{"message":"Invalid Credentials for secret-body"}}')
            return False
        return True

    def _folder(self, q):
        m = re.search(r"'([^']*)' in parents", q or "")
        return m.group(1) if m else None

    def do_GET(self):
        if not self._auth():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        STORE["requests"].append(self.path)
        if u.path == "/drive/v3/files":
            folder = self._folder((q.get("q") or [""])[0])
            # Drive's orderBy=name; an empty or unknown folder lists nothing.
            ids = sorted(FOLDERS.get(folder, []), key=lambda i: FILES[i]["name"])
            nxt = None
            if q.get("pageSize", ["100"])[0] == "1" and len(ids) > 1:
                nxt = "p2"
                ids = ids[:1] if "pageToken" not in q else ids[1:]
            body = {"files": [{"id": i, "name": FILES[i]["name"],
                               "mimeType": FILES[i]["mimeType"],
                               "modifiedTime": "2026-11-30T10:00:00Z"} for i in ids]}
            if nxt and "pageToken" not in q:
                body["nextPageToken"] = nxt
            return self._send(200, json.dumps(body).encode())
        m = re.fullmatch(r"/drive/v3/files/([^/]+)/export", u.path)
        if m:
            if m.group(1) not in FILES:
                return self._send(404, b'{"error":{"message":"not found"}}')
            return self._send(200, b"Question\nDo you encrypt data at rest?\n", "text/plain")
        m = re.fullmatch(r"/drive/v3/files/([^/]+)", u.path)
        if m:
            f = FILES.get(m.group(1))
            if not f:
                return self._send(404, b'{"error":{"message":"not found"}}')
            if q.get("alt") == ["media"]:
                return self._send(200, f["body"], "application/octet-stream")
            return self._send(200, json.dumps({"id": f["id"], "name": f["name"],
                                               "mimeType": f["mimeType"]}).encode())
        return self._send(404, b'{"error":{"message":"no route"}}')

    def do_POST(self):
        if not self._auth():
            return
        u = urllib.parse.urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if u.path != "/upload/drive/v3/files":
            return self._send(404, b'{"error":{"message":"no route"}}')
        ctype = self.headers.get("Content-Type", "")
        boundary = ctype.split("boundary=", 1)[1] if "boundary=" in ctype else ""
        parts = body.split(("--" + boundary).encode())
        meta = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].strip())
        media = parts[2].split(b"\r\n\r\n", 1)[1]
        if media.endswith(b"\r\n"):
            media = media[:-2]
        STORE["uploads"].append({"meta": meta, "media": media})
        return self._send(200, json.dumps({"id": "up-" + str(len(STORE["uploads"])),
                                           "name": meta["name"]}).encode())


class DriveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_base = os.environ.get("EP_DRIVE_API_BASE")
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeDrive)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        if cls.old_base is None:
            os.environ.pop("EP_DRIVE_API_BASE", None)
        else:
            os.environ["EP_DRIVE_API_BASE"] = cls.old_base

    def setUp(self):
        _reset()
        os.environ["EP_DRIVE_API_BASE"] = self.base

    def test_lists_a_folder(self):
        out = drive.list_files("test-token", "folder-a")
        self.assertEqual([f["name"] for f in out["files"]], ["Acme questionnaire", "security.md"])
        self.assertEqual([f["mime"] for f in out["files"]][1], "text/markdown")
        self.assertEqual(out["files"][1]["modified"], "2026-11-30T10:00:00Z")
        self.assertIsNone(out["next_page_token"])
        self.assertEqual(drive.list_files("test-token", "empty")["files"], [])

    def test_pages_a_folder(self):
        first = drive.list_files("test-token", "folder-a", page_size=1)
        self.assertEqual(len(first["files"]), 1)
        self.assertEqual(first["next_page_token"], "p2")
        second = drive.list_files("test-token", "folder-a", page_size=1,
                                  page_token=first["next_page_token"])
        self.assertEqual(len(second["files"]), 1)
        self.assertIsNone(second["next_page_token"])

    def test_a_folder_is_required(self):
        with self.assertRaises(drive.DriveError):
            drive.list_files("test-token", "")

    def test_downloads_a_file(self):
        out = drive.download("test-token", "f1")
        self.assertEqual(out["name"], "security.md")
        self.assertEqual(out["mime"], "text/markdown")
        self.assertIn(b"encrypted at rest", out["data"])
        self.assertEqual(out["drive_id"], "f1")

    def test_exports_a_google_sheet(self):
        out = drive.download("test-token", "f2")
        self.assertEqual(out["name"], "Acme questionnaire.xlsx")
        self.assertEqual(out["mime"], drive.XLSX_MIME)
        self.assertIn(b"Do you encrypt data at rest?", out["data"])
        self.assertTrue(any("/export" in p for p in STORE["requests"]))

    def test_download_names_cannot_escape_a_directory(self):
        self.assertEqual(drive.safe_name("../../etc/passwd"), "passwd")
        self.assertEqual(drive.safe_name("..\\..\\secret.md"), "secret.md")
        self.assertEqual(drive.safe_name(".."), "drive-file")

    def test_uploads_a_multipart_file(self):
        out = drive.upload("test-token", "answers.xlsx", b"PK\x03\x04sheet", "folder-a")
        self.assertEqual(out["file_id"], "up-1")
        self.assertEqual(out["name"], "answers.xlsx")
        up = STORE["uploads"][0]
        self.assertEqual(up["meta"]["name"], "answers.xlsx")
        self.assertEqual(up["meta"]["mimeType"], drive.XLSX_MIME)
        self.assertEqual(up["meta"]["parents"], ["folder-a"])
        self.assertEqual(up["media"], b"PK\x03\x04sheet")

    def test_upload_without_a_folder_has_no_parents(self):
        drive.upload("test-token", "answers.xlsx", b"x")
        self.assertNotIn("parents", STORE["uploads"][0]["meta"])

    def test_a_revoked_token_asks_for_a_reconnect(self):
        with self.assertRaises(drive.DriveError) as e:
            drive.download("expired", "f1")
        self.assertIn("reconnect", str(e.exception))
        self.assertNotIn("secret-body", str(e.exception))

    def test_a_missing_file_is_a_clean_error(self):
        with self.assertRaises(drive.DriveError) as e:
            drive.download("test-token", "gone")
        self.assertIn("Not found", str(e.exception))

    def test_no_token_is_a_clean_error(self):
        with self.assertRaises(drive.DriveError) as e:
            drive.list_files("", "folder-a")
        self.assertIn("not connected", str(e.exception))

    def test_an_unreachable_server_is_a_clean_error(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        os.environ["EP_DRIVE_API_BASE"] = "http://127.0.0.1:%d" % port
        with self.assertRaises(drive.DriveError) as e:
            drive.download("test-token", "f1")
        self.assertIn("could not be reached", str(e.exception))


if __name__ == "__main__":
    unittest.main()
