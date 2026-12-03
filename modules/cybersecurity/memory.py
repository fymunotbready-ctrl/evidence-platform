"""Approved-answer memory: only human-verified answers are learned."""
import hashlib
import json
import os
import re

from core.answer import NOT_FOUND

TENANT_RE = re.compile(r"^[a-z0-9-]{1,40}$")
STOP = set("a an the do does you your is are of to for and or in on with we our how what".split())
ROOT = os.environ.get("EP_MEMORY_DIR", "data/memory")


def _path(tenant):
    if not TENANT_RE.match(tenant or ""):
        raise ValueError("Invalid tenant id (use a-z, 0-9, hyphen; max 40 chars)")
    return os.path.join(ROOT, tenant + ".json")


def _tokens(q):
    return {w for w in re.findall(r"[a-z0-9]+", (q or "").lower()) if w not in STOP}


def _policy_root(tenant, policy_root=None):
    if policy_root:
        return policy_root
    data_root = os.environ.get("EP_DATA", "data/server")
    return os.path.join(data_root, "tenants", tenant, "policies")


def _source_file(source):
    """The policy file a memory entry was learned from, or None."""
    s = str(source or "").strip()
    if not s:
        return None
    low = s.lower()
    if low.startswith("memory:") or low.startswith("federated"):
        return None
    s = s.split("#", 1)[0].strip()
    if not s:
        return None
    return os.path.basename(s)


def _sha256_file(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except (OSError, IOError):
        return None


def policy_hash(tenant, source, policy_root=None):
    """Current hash of the policy file behind ``source`` (or None)."""
    fname = _source_file(source)
    if not fname:
        return None
    return _sha256_file(os.path.join(_policy_root(tenant, policy_root), fname))


# Backwards-friendly aliases.
source_hash = policy_hash
hash_for_source = policy_hash


def _save(tenant, entries):
    os.makedirs(ROOT, exist_ok=True)
    tmp = _path(tenant) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(list(entries), f, indent=1)
    os.replace(tmp, _path(tenant))


def load(tenant):
    p = _path(tenant)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    # Normalise older entries so callers can rely on the new fields.
    out = []
    for m in data or []:
        m = dict(m)
        m.setdefault("stale", False)
        m.setdefault("policy_hash", None)
        out.append(m)
    return out


def learn(tenant, final_rows, policy_root=None):
    """final_rows: [question, answer, source, status, ...] rows from finalize()
    (extra export metadata columns are ignored)."""
    mem = {m["question"]: m for m in load(tenant)}
    added = 0
    for row in final_rows:
        q, ans, src, status = (list(row) + ["", "", "", ""])[:4]
        # Approving "not found" records a decision, not an answer; learning it
        # would auto-answer the same question with "not found" next time.
        if status in ("approved", "edited") and str(ans).strip() and str(ans).strip() != NOT_FOUND:
            mem[q] = {"question": q, "answer": ans, "source": src, "status": status,
                      "policy_hash": policy_hash(tenant, src, policy_root),
                      "stale": False}
            added += 1
    os.makedirs(ROOT, exist_ok=True)
    _save(tenant, list(mem.values()))
    return added


def mark_stale(tenant, changed=None, policy_root=None):
    """Mark memory entries stale.

    ``changed`` may be a list of policy file names that were replaced; entries
    sourced from any of them are marked stale. When ``changed`` is None every
    entry is checked against the current policy file hashes.
    """
    try:
        entries = load(tenant)
    except Exception:
        return 0
    changed_set = set(changed) if changed is not None else None
    newly = 0
    for m in entries:
        stale = bool(m.get("stale"))
        src_file = _source_file(m.get("source"))
        if changed_set is not None:
            if src_file is not None and src_file in changed_set:
                stale = True
        else:
            ph = m.get("policy_hash")
            cur = policy_hash(tenant, m.get("source"), policy_root)
            if ph is not None and cur is not None and ph != cur:
                stale = True
        if stale and not m.get("stale"):
            newly += 1
        m["stale"] = stale
    if newly:
        _save(tenant, entries)
    return newly


def lookup(tenant, question, threshold=0.6, policy_root=None, include_stale=False):
    t = _tokens(question)
    if not t:
        return None
    entries = load(tenant)
    # Detect entries whose source policy changed and mark them stale.
    changed = False
    for m in entries:
        if m.get("stale"):
            continue
        ph = m.get("policy_hash")
        cur = policy_hash(tenant, m.get("source"), policy_root)
        if ph is not None and cur is not None and ph != cur:
            m["stale"] = True
            changed = True
    if changed:
        _save(tenant, entries)
    best, score = None, 0.0
    for m in entries:
        if m.get("stale") and not include_stale:
            continue
        u = _tokens(m["question"])
        s = len(t & u) / len(t | u) if u else 0.0
        if s > score:
            best, score = m, s
    if best and score >= threshold:
        return dict(best, match=round(score, 2))
    return None