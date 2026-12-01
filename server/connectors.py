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
}


def list_connectors():
    return [{"id": k, **v} for k, v in REGISTRY.items()]


def _fetch(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def pull(connector_id, params):
    params = params or {}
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


def push(connector_id, params, answers):
    """Generic connectors do not push; return a summary."""
    if connector_id not in REGISTRY:
        raise ValueError(f"Unknown connector: {connector_id}")
    return {"pushed": len(answers), "connector": connector_id,
            "note": "generic: no remote push performed"}
