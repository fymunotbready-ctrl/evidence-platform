"""Generic connectors for pulling questionnaires from any HTTP/CSV/JSON source.

Portal-specific connectors (Vanta, Drata, Secureframe, OneTrust, ServiceNow) are
not implemented; customers can point the generic connectors at a portal's export
URL, or implement a portal-specific module following the same pull/push shape.
"""
import csv
import io
import json
import urllib.request


REGISTRY = {
    "generic_csv_url": {
        "name": "Generic CSV over HTTP",
        "description": "Fetch a CSV (question column) from any URL.",
        "required": ["url"],
        "optional": ["headers"],
    },
    "generic_json_url": {
        "name": "Generic JSON over HTTP",
        "description": "Fetch a JSON array of {question} objects from any URL.",
        "required": ["url"],
        "optional": ["headers", "question_field"],
    },
    "google_drive": {
        "name": "Google Drive",
        "description": "Pull policies or a questionnaire from a Drive file or folder.",
        "required": ["file_id"],            # or folder_id for a folder import
        "optional": ["folder_id", "kind"],  # kind: "policy" | "questionnaire"
    },
}


def list_connectors():
    """The registry plus whether each connector can be used right now.

    google_drive needs the OAuth app's client id and secret; without them it is
    listed as not configured and its routes answer 501.
    """
    from server import google_oauth
    out = []
    for k, v in REGISTRY.items():
        configured = google_oauth.configured() if k == "google_drive" else True
        out.append({"id": k, **v, "configured": configured})
    return out


def _fetch(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def pull(connector_id, params, token=None):
    """Questions for the generic connectors; Drive returns file descriptors.

    ``token`` is a Drive access token that server/app.py reads from the stored
    connection, never a value a client sends in the request body.
    """
    params = params or {}
    if connector_id == "google_drive":
        return _pull_drive(params, token)
    if connector_id == "generic_csv_url":
        raw = _fetch(params["url"], params.get("headers"))
        text = raw.decode("utf-8", "replace")
        reader = csv.reader(io.StringIO(text))
        rows = list(reader)
        if not rows:
            return []
        header = [h.strip().lower() for h in rows[0]]
        qi = next((i for i, h in enumerate(header) if "question" in h), 0)
        out = []
        for r in rows[1:]:
            if not r or len(r) <= qi:
                continue
            q = r[qi].strip()
            if q:
                out.append({"question": q})
        return out
    if connector_id == "generic_json_url":
        raw = _fetch(params["url"], params.get("headers"))
        data = json.loads(raw)
        field = params.get("question_field", "question")
        if isinstance(data, dict):
            for v in data.values():
                if isinstance(v, list):
                    data = v
                    break
        out = []
        for item in (data if isinstance(data, list) else []):
            if isinstance(item, str):
                out.append({"question": item})
            elif isinstance(item, dict) and field in item:
                out.append({"question": str(item[field])})
        return out
    raise ValueError(f"Unknown connector: {connector_id}")


def _pull_drive(params, token):
    """Drive files as {name, mime, data, drive_id}: real bytes, not questions.

    A folder import takes every file in it and skips one that cannot be
    downloaded (e.g. a Google-native file Drive refuses to export), so a single
    odd file does not lose the rest.
    """
    from server import drive
    if not token:
        raise drive.DriveError("Google Drive is not connected")
    file_id = str(params.get("file_id") or "").strip()
    folder_id = str(params.get("folder_id") or "").strip()
    if not file_id and not folder_id:
        raise drive.DriveError("Choose a file or folder in Google Drive first")
    if file_id:
        return [drive.download(token, file_id)]
    out = []
    for f in drive.list_files(token, folder_id)["files"]:
        try:
            out.append(drive.download(token, f["id"]))
        except drive.DriveError:
            continue
    return out


def push(connector_id, params, answers):
    """Generic connectors do not push; return a summary.

    google_drive needs a finalized run and the stored token, so the API route
    handles it (server/app.py); this text path stays a no-op for the generic
    connectors.
    """
    if connector_id == "google_drive":
        raise ValueError("Google Drive export needs a finalized run; use the console")
    if connector_id not in REGISTRY:
        raise ValueError(f"Unknown connector: {connector_id}")
    return {"pushed": len(answers), "connector": connector_id,
            "note": "generic: no remote push performed"}
