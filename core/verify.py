"""Optional AI check: does this evidence sentence really answer the question?

Providers are chosen with EP_LLM_PROVIDER (or inferred from EP_LLM_URL):

  off     no model call; answers are not AI-checked (default when no URL is set)
  mock    deterministic in-process stand-in, no network; tests and demos only
  local   OpenAI-compatible endpoint on this machine (loopback URL required)
  hosted  OpenAI-compatible endpoint reached over the network

EP_LLM_LOCAL_ONLY=1 refuses any non-loopback endpoint, so a run can be pinned to
this machine. The provider mode and the local-only flag are recorded in every
export (see export_fields()).

Every model-call failure is explicit: check() returns an outcome plus the HTTP
status and a reason (auth_failed, forbidden, endpoint_not_found, bad_request,
rate_limited, provider_error, http_error, timeout, connection, invalid_response,
blocked_nonlocal, local_requires_loopback, missing_url, invalid_mode). A failed
check never passes silently; the answer is clamped to human review and the run
response reports verification as "failed" with per-reason counters.
"""
import contextvars
import json, os, re, socket, sys, time, urllib.error, urllib.parse, urllib.request

PROMPT = ("You check security questionnaire answers.\n"
          "Question: {q}\nEvidence sentence: {e}\n"
          "Does the evidence sentence directly and fully answer the question, "
          "with no contradiction and no narrower scope? Reply with only YES or NO.")

MODES = ("off", "mock", "local", "hosted")
LOOPBACK = ("localhost", "127.0.0.1", "::1", "0:0:0:0:0:0:0:1")

# Per-run LLM config override (BYO), set via set_llm_override; never mutates os.environ.
_LLM_OVERRIDE = contextvars.ContextVar("llm_override", default=None)


def set_llm_override(cfg):
    return _LLM_OVERRIDE.set(cfg or None)


def reset_llm_override(token):
    _LLM_OVERRIDE.reset(token)


def _override():
    return _LLM_OVERRIDE.get() or {}
HTTP_REASONS = {400: "bad_request", 401: "auth_failed", 403: "forbidden",
                404: "endpoint_not_found", 405: "bad_request", 408: "timeout",
                429: "rate_limited"}
RETRY_STATUS = (429, 500, 502, 503, 504)
STOPWORDS = {"the", "and", "for", "you", "your", "are", "does", "did", "have",
             "has", "with", "all", "any", "use", "using", "from", "that", "this"}

STATS = {}
FAILS = {}


class VerifyUnavailable(Exception):
    """A model call that did not produce a usable YES/NO verdict."""

    def __init__(self, reason, status=0):
        super().__init__(reason)
        self.reason = reason
        self.status = int(status or 0)


def _bump(k):
    STATS[k] = STATS.get(k, 0) + 1


def _fail(reason):
    FAILS[reason] = FAILS.get(reason, 0) + 1


def reset_stats():
    STATS.clear()
    FAILS.clear()


def snapshot():
    return dict(STATS)


def _flag(name):
    return (os.environ.get(name) or "").strip().lower() in ("1", "true", "yes", "on")


def _int(name, default, lo=1):
    try:
        return max(lo, int(os.environ.get(name) or default))
    except (TypeError, ValueError):
        return default


def _is_loopback(host):
    return (host or "").lower() in LOOPBACK


def provider():
    """Describe the provider that would be used. Never raises; problems are data."""
    ov = _override()
    url = (ov.get("url") or os.environ.get("EP_LLM_URL") or "").strip()
    local_only = ov.get("local_only") if ov.get("local_only") is not None else _flag("EP_LLM_LOCAL_ONLY")
    local_only = bool(local_only)
    raw = (ov.get("provider") or os.environ.get("EP_LLM_PROVIDER") or "").strip().lower()
    host, scheme = "", ""
    if url:
        try:
            parts = urllib.parse.urlsplit(url)
            host, scheme = (parts.hostname or "").lower(), (parts.scheme or "").lower()
        except ValueError:
            host = ""
    error = ""
    if raw and raw not in MODES:
        error, mode = "invalid_mode", "off"
    elif raw:
        mode = raw
    else:
        mode = "hosted" if url else "off"
    if not error and mode in ("local", "hosted"):
        if not url:
            error = "missing_url"
        elif scheme not in ("http", "https") or not host:
            error = "invalid_url"
        elif mode == "local" and not _is_loopback(host):
            error = "local_requires_loopback"
        elif local_only and not _is_loopback(host):
            error = "blocked_nonlocal"
    return {"mode": mode, "requested": raw or mode, "effective": "off" if error else mode,
            "local_only": local_only, "host": host, "error": error,
            "model": (ov.get("model") or os.environ.get("EP_LLM_MODEL", ""))}


def export_fields():
    """Provider identity written into every exported answers/final file."""
    info = provider()
    return {"provider_mode": info["requested"],
            "local_only": "yes" if info["local_only"] else "no"}


def _reason_for(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return HTTP_REASONS.get(exc.code, "provider_error" if exc.code >= 500 else "http_error")
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(exc, urllib.error.URLError):
        if isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout)):
            return "timeout"
        return "connection"
    if isinstance(exc, OSError):
        return "connection"
    if isinstance(exc, (ValueError, KeyError, IndexError, TypeError, AttributeError)):
        return "invalid_response"
    return "unexpected_error"


def _sleep(seconds):
    time.sleep(min(float(seconds), 30.0))


def _backoff(attempt, retry_after=None):
    if retry_after:
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            pass
    return float(min(30, 2 * (2 ** (attempt - 1))))


def _http_call(prompt, max_tokens=None):
    """Call the configured OpenAI-compatible endpoint. Raises VerifyUnavailable
    with a reason and HTTP status; retries only transient failures."""
    ov = _override()
    url = (ov.get("url") or os.environ["EP_LLM_URL"]).strip()
    timeout = _int("EP_LLM_TIMEOUT", 30)
    attempts = _int("EP_LLM_RETRIES", 3)
    model = ov.get("model") or os.environ.get("EP_LLM_MODEL", "")
    key = ov.get("key") or os.environ.get("EP_LLM_KEY", "")
    payload = {"model": model,
               "messages": [{"role": "user", "content": prompt}],
               "max_tokens": int(max_tokens or os.environ.get("EP_LLM_MAX_TOKENS", "400")),
               "temperature": 0}
    if os.environ.get("EP_LLM_REASONING"):
        payload["reasoning_effort"] = os.environ["EP_LLM_REASONING"]
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "evidence-platform/0.1",
               "Authorization": "Bearer " + key}
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            try:
                return json.loads(raw)["choices"][0]["message"].get("content") or ""
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise VerifyUnavailable("invalid_response", 200)
        except VerifyUnavailable:
            raise
        except urllib.error.HTTPError as e:
            reason = _reason_for(e)
            if e.code in RETRY_STATUS and attempt < attempts:
                _sleep(_backoff(attempt, e.headers.get("Retry-After") if e.headers else None))
                continue
            raise VerifyUnavailable(reason, e.code)
        except (TimeoutError, socket.timeout):
            if attempt < attempts:
                _sleep(_backoff(attempt))
                continue
            raise VerifyUnavailable("timeout", 0)
        except urllib.error.URLError as e:
            reason = _reason_for(e)
            if attempt < attempts:
                _sleep(_backoff(attempt))
                continue
            raise VerifyUnavailable(reason, 0)
    raise VerifyUnavailable("provider_error", 0)


def _mock_call(prompt):
    """Deterministic in-process stand-in. YES only when the evidence shares at
    least half of the question's content words. Never leaves this process."""
    m = re.search(r"Question: (.*?)\nEvidence sentence: (.*?)\n", prompt, re.S)
    if not m:
        return ""
    def words(text):
        return {w for w in re.findall(r"[a-z0-9']+", text.lower())
                if len(w) >= 3 and w not in STOPWORDS}
    q, e = words(m.group(1)), words(m.group(2))
    if not q:
        return "NO"
    return "YES" if len(q & e) / len(q) >= 0.5 else "NO"


def _mock_complete(prompt):
    """Deterministic stand-in for a drafting call, used only by mock mode."""
    m = re.search(r"Question:\s*(.*?)\nEvidence:\s*(.*?)(?:\n|$)", prompt, re.S)
    if not m:
        return ""
    def words(text):
        return {w for w in re.findall(r"[a-z0-9']+", text.lower())
                if len(w) >= 3 and w not in STOPWORDS}
    q, e = words(m.group(1)), words(m.group(2))
    if q and len(q & e) / len(q) >= 0.5:
        return m.group(2).strip()
    return ""


def complete(prompt, max_tokens=None):
    """Generic OpenAI-compatible completion for the questionnaire agent.

    Verification uses its own YES/NO prompt and parse path; this is only for
    drafting. It obeys the same provider, local-only and URL checks.
    """
    info = provider()
    if info["error"]:
        raise VerifyUnavailable(info["error"], 0)
    if info["effective"] == "off":
        return ""
    if info["effective"] == "mock":
        return _mock_complete(prompt)
    return _http_call(prompt, max_tokens=max_tokens)


def parse(out):
    """True only if the model's final word is YES."""
    _THINK = "th" + "ink"  # split so the tag literal never appears in source
    text = re.sub(r"<" + _THINK + r">.*?</" + _THINK + r">", "", str(out), flags=re.S | re.I).upper()
    found = re.findall(r"\b(YES|NO)\b", text)
    return bool(found) and found[-1] == "YES"


def check(question, evidence, call=None):
    """Return {"ok", "outcome", "reason", "status"} for one evidence sentence.

    outcome: pass | fail | error | off. Errors never count as a pass; the reason
    and HTTP status are always set. An injected call bypasses provider gating
    (tests only).
    """
    if call is None:
        info = provider()
        if info["error"]:
            _bump("error:" + info["error"])
            _fail(info["error"])
            return {"ok": False, "outcome": "error", "reason": info["error"], "status": 0}
        if info["effective"] == "off":
            return {"ok": True, "outcome": "off", "reason": "", "status": 0}
        call = _mock_call if info["effective"] == "mock" else _http_call
    try:
        out = call(PROMPT.format(q=question, e=evidence))
    except VerifyUnavailable as e:
        _bump("error:" + e.reason)
        _fail(e.reason)
        print("verify unavailable:", e.reason, "status", e.status, file=sys.stderr, flush=True)
        return {"ok": False, "outcome": "error", "reason": e.reason, "status": e.status}
    except Exception as e:
        reason = _reason_for(e)
        _bump(type(e).__name__ + ":" + str(getattr(e, "code", "")))
        _fail(reason)
        print("verify failed:", type(e).__name__, getattr(e, "code", ""), file=sys.stderr, flush=True)
        return {"ok": False, "outcome": "error", "reason": reason,
                "status": int(getattr(e, "code", 0) or 0)}
    text = "" if out is None else str(out)
    if parse(text):
        _bump("yes")
        return {"ok": True, "outcome": "pass", "reason": "", "status": 200}
    if not text.strip():
        _bump("empty_reply")
        return {"ok": False, "outcome": "fail", "reason": "empty_reply", "status": 200}
    if not re.findall(r"\b(YES|NO)\b", text.upper()):
        _bump("no_verdict")
        return {"ok": False, "outcome": "fail", "reason": "no_verdict", "status": 200}
    _bump("model_said_no")
    return {"ok": False, "outcome": "fail", "reason": "model_said_no", "status": 200}


def verify(question, evidence, call=None):
    """True only on a clear YES (or when checking is off). Errors never pass."""
    return check(question, evidence, call=call)["ok"]


def summarize(results):
    """Per-run verification summary computed from the answers themselves.

    The answer list is the source of truth, so two runs can never report each
    other's failures (unlike the process-wide counters in state()).
    """
    info = provider()
    failures = {}
    checked = 0
    for r in results:
        kind, _, reason = str(r.get("verification") or "skipped").partition(":")
        if kind in ("fail", "error"):
            checked += 1
            key = reason or kind
            failures[key] = failures.get(key, 0) + 1
        elif kind == "pass":
            checked += 1
    if info["error"] or failures:
        status = "failed"
    elif info["effective"] == "off":
        status = "off"
    else:
        status = "ok"
    return {"mode": info["mode"], "provider": info["effective"],
            "local_only": info["local_only"], "model": info["model"],
            "status": status, "error": info["error"], "failures": failures,
            "checked": checked, "answers": len(results)}


def state():
    """Process-level diagnostics (live_stats.py, tests). API responses use
    summarize() so concurrent runs cannot mix their results."""
    info = provider()
    fails = dict(FAILS)
    if info["error"]:
        status = "failed"
    elif info["effective"] == "off":
        status = "off"
    elif fails:
        status = "failed"
    else:
        status = "ok"
    return {"mode": info["mode"], "requested": info["requested"],
            "provider": info["effective"],
            "local_only": info["local_only"], "host": info["host"],
            "model": info["model"], "status": status, "error": info["error"],
            "stats": snapshot(), "failures": fails}
