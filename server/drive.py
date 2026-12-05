"""Google Drive REST client for the M3 connector.

Standard library only, like the rest of the project. The base URL and timeout
come from the environment so the tests can point these functions at a local fake
Drive server and the suite stays offline:

    EP_DRIVE_API_BASE   default https://www.googleapis.com
    EP_DRIVE_TIMEOUT    request timeout in seconds, default 30

Access tokens are passed in by the caller (server/app.py) and are never logged or
stored here. Errors are raised as DriveError with a message that is safe to show a
reviewer: no response body, file name or token is ever put in it.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Google-native files cannot be downloaded, only exported; the reader in
# modules/cybersecurity/questionnaire.py handles .docx and .xlsx, so export to
# those instead of their Google formats.
EXPORT_MIME = {
    "application/vnd.google-apps.document": (DOCX_MIME, ".docx"),
    "application/vnd.google-apps.spreadsheet": (XLSX_MIME, ".xlsx"),
}


class DriveError(Exception):
    """A Google Drive request failed; str() is safe to show a reviewer."""


def api_base():
    return (os.environ.get("EP_DRIVE_API_BASE") or "https://www.googleapis.com").rstrip("/")


def safe_name(name):
    """A bare file name, so a Drive name cannot escape the policies directory."""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.lstrip(".").strip() or "drive-file"
    return base[:200]


def _timeout():
    try:
        return float(os.environ.get("EP_DRIVE_TIMEOUT", "30"))
    except ValueError:
        return 30.0


def _url(path, **qs):
    url = api_base() + path
    params = {k: v for k, v in qs.items() if v is not None}
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    return url


def _json(raw):
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise DriveError("Google Drive returned an unreadable response") from None
    if not isinstance(data, dict):
        raise DriveError("Google Drive returned an unreadable response")
    return data


def _request(url, token, data=None, headers=None, method=None):
    if not token:
        raise DriveError("Google Drive is not connected")
    hdrs = {"Authorization": "Bearer " + str(token)}
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise DriveError("Google Drive authorization expired; reconnect it") from None
        if e.code == 403:
            raise DriveError("Google Drive denied access to this file or folder") from None
        if e.code == 404:
            raise DriveError("Not found in Google Drive") from None
        if e.code >= 500:
            raise DriveError("Google Drive is unavailable right now") from None
        raise DriveError("Google Drive returned HTTP %d" % e.code) from None
    except (urllib.error.URLError, OSError):
        raise DriveError("Google Drive could not be reached") from None


def _parent_query(folder_id):
    # Drive's query syntax quotes the id; a quote or backslash in it is escaped.
    parent = str(folder_id).replace("\\", "\\\\").replace("'", "\\'")
    return "'%s' in parents and trashed = false" % parent


def list_files(token, folder_id=None, page_token=None, page_size=100):
    """Files directly inside a Drive folder.

    Returns {"files": [{id, name, mime, modified}], "next_page_token": str|None}
    so a caller can page a large folder.
    """
    if not folder_id:
        raise DriveError("Choose a folder in Google Drive first")
    try:
        size = max(1, min(1000, int(page_size)))
    except (TypeError, ValueError):
        size = 100
    raw = _request(_url("/drive/v3/files",
                        q=_parent_query(folder_id),
                        fields="nextPageToken,files(id,name,mimeType,modifiedTime)",
                        pageSize=str(size), orderBy="name", pageToken=page_token), token)
    data = _json(raw)
    files = []
    for f in data.get("files") or []:
        if not isinstance(f, dict) or not isinstance(f.get("id"), str) or not f["id"]:
            continue
        files.append({"id": f["id"], "name": str(f.get("name") or ""),
                      "mime": str(f.get("mimeType") or ""),
                      "modified": str(f.get("modifiedTime") or "")})
    nxt = data.get("nextPageToken")
    return {"files": files, "next_page_token": nxt if isinstance(nxt, str) and nxt else None}


def download(token, file_id):
    """One file's bytes: {"name", "mime", "data", "drive_id"}.

    Google Docs and Sheets are exported to .docx/.xlsx and the name gets the
    matching extension, so the import path sees a format it can read.
    """
    if not file_id:
        raise DriveError("Choose a file in Google Drive first")
    fid = urllib.parse.quote(str(file_id), safe="")
    meta = _json(_request(_url("/drive/v3/files/" + fid,
                               fields="id,name,mimeType"), token))
    name = safe_name(meta.get("name"))
    mime = str(meta.get("mimeType") or "")
    export = EXPORT_MIME.get(mime)
    if export:
        out_mime, ext = export
        raw = _request(_url("/drive/v3/files/" + fid + "/export", mimeType=out_mime), token)
        if not name.lower().endswith(ext):
            name += ext
        return {"name": name, "mime": out_mime, "data": raw, "drive_id": str(file_id)}
    raw = _request(_url("/drive/v3/files/" + fid, alt="media"), token)
    return {"name": name, "mime": mime, "data": raw, "drive_id": str(file_id)}


def upload(token, name, data, folder_id=None, mime=XLSX_MIME):
    """Create a new file in Drive; {"file_id", "name"}.

    A new file is always created (never overwritten), so an exported answer sheet
    sits next to the questionnaire the customer sent.
    """
    if not name:
        raise DriveError("The uploaded file needs a name")
    meta = {"name": safe_name(name), "mimeType": mime}
    if folder_id:
        meta["parents"] = [str(folder_id)]
    boundary = "epdrive" + uuid.uuid4().hex
    body = ("--%s\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" % boundary).encode()
    body += json.dumps(meta).encode() + b"\r\n"
    body += ("--%s\r\nContent-Type: %s\r\n\r\n" % (boundary, mime)).encode()
    body += data + ("\r\n--%s--\r\n" % boundary).encode()
    raw = _request(_url("/upload/drive/v3/files", uploadType="multipart",
                        fields="id,name"), token, data=body, method="POST",
                   headers={"Content-Type": "multipart/related; boundary=" + boundary})
    out = _json(raw)
    fid = out.get("id")
    if not isinstance(fid, str) or not fid:
        raise DriveError("Google Drive did not return the uploaded file")
    return {"file_id": fid, "name": str(out.get("name") or meta["name"])}
