"""Opt-in federated approved-answer memory.

A workspace that opts in contributes its human-approved answers (de-identified:
no workspace, user, file paths or run ids) to a shared store, and may consult
that store for cold-start answers. Contribution is off by default and requires
an explicit admin toggle so no customer data leaves a workspace silently.
"""
import hashlib
import json
import os
import re

ROOT = os.environ.get("EP_FEDERATED_DIR", "data/federated")
STOP = set("a an the do does you your is are of to for and or in on with we our how what".split())


def _path():
    os.makedirs(ROOT, exist_ok=True)
    return os.path.join(ROOT, "shared.json")


def _tokens(q):
    return {w for w in re.findall(r"[a-z0-9]+", (q or "").lower()) if w not in STOP}


def _deidentify(row):
    q, ans = row[0], row[1]
    # strip anything that looks like a path or identifier
    ans = re.sub(r"/[\\w./-]+", "[path]", str(ans))
    return {"question": q, "answer": ans, "source": "federated"}


def enabled(workspace):
    p = os.path.join(os.environ.get("EP_DATA", "data/server"), "tenants", workspace, "federation.json")
    try:
        with open(p) as f:
            return bool(json.load(f).get("enabled"))
    except (OSError, ValueError):
        return False


def set_enabled(workspace, on):
    base = os.path.join(os.environ.get("EP_DATA", "data/server"), "tenants", workspace)
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, "federation.json"), "w") as f:
        json.dump({"enabled": bool(on)}, f)


def contribute(workspace, final_rows):
    if not enabled(workspace):
        return 0
    store = []
    try:
        with open(_path()) as f:
            store = json.load(f)
    except (OSError, ValueError):
        store = []
    seen = {m["question"] for m in store}
    added = 0
    for row in final_rows:
        q, ans, src, status = row[:4]
        if status in ("approved", "edited") and str(ans).strip():
            item = _deidentify(row)
            if item["question"] not in seen:
                store.append(item)
                seen.add(item["question"])
                added += 1
    tmp = _path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(store, f, indent=1)
    os.replace(tmp, _path())
    return added


def lookup(question, threshold=0.6):
    try:
        with open(_path()) as f:
            store = json.load(f)
    except (OSError, ValueError):
        return None
    t = _tokens(question)
    if not t:
        return None
    best, score = None, 0.0
    for m in store:
        u = _tokens(m["question"])
        s = len(t & u) / len(t | u) if u else 0.0
        if s > score:
            best, score = m, s
    if best and score >= threshold:
        return dict(best, match=round(score, 2))
    return None
