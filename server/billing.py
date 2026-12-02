"""Plans, quotas and Stripe billing for one workspace.

The product is sold per workspace: a monthly question allowance, a seat count
and an agent-run allowance. Everything is enforced server-side (never in the
browser) and stored next to the workspace's other state, so a plan survives a
restart with the same disk.

Stripe is contacted over its REST API with the workspace's checkout session
created server-side; the browser only ever receives the redirect URL. Plan
changes arrive through the signed webhook, never from a client request.

Environment:
  EP_STRIPE_SECRET_KEY      Stripe secret key (never in the repo)
  EP_STRIPE_WEBHOOK_SECRET  signing secret of the /api/stripe/webhook endpoint
  EP_STRIPE_PRICE_TEAM      Stripe price id for the Team plan
  EP_STRIPE_PRICE_BUSINESS  Stripe price id for the Business plan
  EP_PUBLIC_URL             public origin used for Stripe's return URLs
  EP_TRIAL_DAYS             days a new workspace gets the free Trial (default 14)
  EP_STRIPE_API             override API base (tests only)
"""
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

TRIAL = "trial"
TEAM = "team"
BUSINESS = "business"
PLANS = (TRIAL, TEAM, BUSINESS)

LIMITS = {
    # plan: questions per calendar month, seats, agent runs per month
    TRIAL: {"questions": 25, "seats": 3, "agent_runs": 10},
    TEAM: {"questions": 500, "seats": 10, "agent_runs": 200},
    BUSINESS: {"questions": 5000, "seats": 50, "agent_runs": 2000},
}
PURCHASABLE = (TEAM, BUSINESS)

# A new workspace's free Trial runs for this many days unless the deployment
# overrides it with EP_TRIAL_DAYS.
TRIAL_DAYS_DEFAULT = 14

_LOCK = threading.RLock()


class QuotaExceeded(RuntimeError):
    """Request is valid but the workspace's plan does not cover it."""

    status = 402

    def __init__(self, message, plan=None, kind=None):
        RuntimeError.__init__(self, message)
        self.plan = plan
        self.kind = kind


def _defaults():
    return {"plan": TRIAL, "status": "active", "stripe_customer": None,
            "subscription": None, "current_period_end": None,
            "trial_ends_at": None, "usage": {}, "updated_at": None}


def trial_days():
    """Length of the free Trial in days; ``EP_TRIAL_DAYS`` overrides it."""
    raw = (os.environ.get("EP_TRIAL_DAYS") or "").strip()
    if not raw:
        return TRIAL_DAYS_DEFAULT
    try:
        return max(0, int(raw))
    except ValueError:
        return TRIAL_DAYS_DEFAULT


def month_key(when=None):
    return time.strftime("%Y-%m", time.gmtime(when))


def path(root, workspace):
    return os.path.join(root, "tenants", workspace, "billing.json")


def load(root, workspace):
    state = _defaults()
    try:
        with open(path(root, workspace)) as f:
            stored = json.load(f)
    except (OSError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        for key in state:
            if key in stored:
                state[key] = stored[key]
    if state["plan"] not in LIMITS:
        state["plan"] = TRIAL
    state["usage"] = state["usage"] if isinstance(state["usage"], dict) else {}
    if state["plan"] == TRIAL and state["trial_ends_at"] is None and stored:
        # Trial records written before expiry existed derive an end date from
        # when they were last touched, so they cannot stay free forever.
        touched = state.get("updated_at")
        if touched:
            state["trial_ends_at"] = int(touched) + trial_days() * 86400
    return state


def ensure(root, workspace):
    """Create the trial record for a brand-new workspace."""
    if not os.path.exists(path(root, workspace)):
        state = _defaults()
        now = int(time.time())
        state["updated_at"] = now
        state["trial_ends_at"] = now + trial_days() * 86400
        _write(root, workspace, state)
    return load(root, workspace)


def _write(root, workspace, state):
    """Atomic replace so a crash cannot leave a half-written plan file."""
    target = path(root, workspace)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)
    try:
        fd = os.open(os.path.dirname(target), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def limits(plan):
    """Plan allowances, overridable per deployment through the environment."""
    base = dict(LIMITS.get(plan, LIMITS[TRIAL]))
    prefix = "EP_LIMIT_%s_" % plan.upper()
    for key in ("questions", "seats", "agent_runs"):
        raw = os.environ.get(prefix + key.upper())
        if raw:
            try:
                base[key] = max(0, int(raw))
            except ValueError:
                pass
    return base


def usage(root, workspace, when=None):
    state = load(root, workspace)
    used = state["usage"].get(month_key(when)) or {}
    return {"questions": int(used.get("questions") or 0),
            "agent_runs": int(used.get("agent_runs") or 0)}


def active_plan(root, workspace):
    """A canceled or past-due subscription falls back to trial limits."""
    state = load(root, workspace)
    if state.get("status") in ("canceled", "incomplete_expired", "unpaid"):
        return TRIAL
    return state["plan"] if state["plan"] in LIMITS else TRIAL


def trial_end(root, workspace):
    """Unix time the free Trial ends, or None when no end date is recorded."""
    value = load(root, workspace).get("trial_ends_at")
    return int(value) if value is not None else None


def trial_expired(root, workspace, now=None):
    """True once a Trial workspace's free period has run out.

    Only the Trial is time-limited: a paid plan keeps its full allowance no
    matter what the stored trial end date says.
    """
    if active_plan(root, workspace) != TRIAL:
        return False
    end = trial_end(root, workspace)
    if end is None:
        return False
    when = time.time() if now is None else now
    return when >= end


def allowance(root, workspace, now=None):
    """The plan's allowances, zeroed once the Trial has expired."""
    plan = active_plan(root, workspace)
    if trial_expired(root, workspace, now=now):
        return {key: 0 for key in limits(plan)}
    return limits(plan)


def check(root, workspace, kind, amount=1, now=None):
    """Raise QuotaExceeded when this request would cross the plan's allowance."""
    if kind not in ("questions", "agent_runs"):
        raise ValueError("unknown usage kind: %s" % kind)
    if trial_expired(root, workspace, now=now):
        end = trial_end(root, workspace)
        raise QuotaExceeded(
            "Your free trial ended on %s. Upgrade in Billing to keep using this workspace."
            % time.strftime("%Y-%m-%d", time.gmtime(end)), plan=TRIAL, kind=kind)
    plan = active_plan(root, workspace)
    limits_ = limits(plan)
    used = usage(root, workspace)
    amount = max(0, int(amount))
    if used[kind] + amount > limits_[kind]:
        what = "questions" if kind == "questions" else "agent runs"
        raise QuotaExceeded(
            "Your %s plan covers %d %s this month and you have used %d. "
            "Upgrade in Billing to continue." % (plan.title(), limits_[kind], what, used[kind]),
            plan=plan, kind=kind)
    return True


def record(root, workspace, kind, amount=1):
    if kind not in ("questions", "agent_runs"):
        raise ValueError("unknown usage kind: %s" % kind)
    with _LOCK:
        state = load(root, workspace)
        month = month_key()
        bucket = state["usage"].setdefault(month, {})
        bucket[kind] = int(bucket.get(kind) or 0) + max(0, int(amount))
        # Keep only the current and previous month; usage history is not needed.
        keep = {month, month_key(time.time() - 32 * 86400)}
        state["usage"] = {k: v for k, v in state["usage"].items() if k in keep}
        _write(root, workspace, state)


def set_plan(root, workspace, plan, customer=None, subscription=None,
             status="active", period_end=None):
    if plan not in LIMITS:
        raise ValueError("unknown plan: %s" % plan)
    with _LOCK:
        state = load(root, workspace)
        state["plan"] = plan
        state["status"] = status
        if customer is not None:
            state["stripe_customer"] = customer
        if subscription is not None:
            state["subscription"] = subscription
        if period_end is not None:
            state["current_period_end"] = period_end
        state["updated_at"] = int(time.time())
        _write(root, workspace, state)
    return load(root, workspace)


def summary(root, workspace, seats_used=None):
    state = load(root, workspace)
    plan = active_plan(root, workspace)
    expired = trial_expired(root, workspace)
    limits_ = allowance(root, workspace)
    used = usage(root, workspace)
    return {
        "plan": plan,
        "billed_plan": state["plan"],
        "status": state["status"],
        "trial_ends_at": state["trial_ends_at"],
        "trial_expired": expired,
        "locked": expired,
        "limits": limits_,
        "usage": {"questions": used["questions"], "agent_runs": used["agent_runs"],
                  "seats": seats_used if seats_used is not None else 0},
        "remaining": {"questions": max(0, limits_["questions"] - used["questions"]),
                      "agent_runs": max(0, limits_["agent_runs"] - used["agent_runs"]),
                      "seats": (max(0, limits_["seats"] - seats_used)
                                if seats_used is not None else limits_["seats"])},
        "month": month_key(),
        "current_period_end": state["current_period_end"],
        "purchasable": list(PURCHASABLE),
        "checkout_available": checkout_available(),
        "portal_available": bool(state["stripe_customer"]),
    }


# --- Stripe ---------------------------------------------------------------

def _api_base():
    return os.environ.get("EP_STRIPE_API", "https://api.stripe.com").rstrip("/")


def _secret():
    return os.environ.get("EP_STRIPE_SECRET_KEY") or ""


def price_id(plan):
    env = {"team": "EP_STRIPE_PRICE_TEAM", "business": "EP_STRIPE_PRICE_BUSINESS"}
    if plan not in env:
        raise ValueError("plan is not purchasable: %s" % plan)
    value = os.environ.get(env[plan])
    if not value:
        raise RuntimeError("Billing is not configured for this plan yet")
    return value


def checkout_available():
    return bool(_secret() and os.environ.get("EP_STRIPE_PRICE_TEAM"))


def _post(path_, params, http_post=None):
    """POST form-encoded to Stripe. ``http_post`` is injectable for tests."""
    if http_post is None:
        def http_post(url, data, headers):
            req = urllib.request.Request(url, data=data.encode(), headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
    body = urllib.parse.urlencode(params)
    headers = {"Authorization": "Bearer " + _secret(),
               "Content-Type": "application/x-www-form-urlencoded",
               "Stripe-Version": "2024-06-20"}
    status, raw = http_post(_api_base() + path_, body, headers)
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except ValueError:
        data = {"error": {"message": "unreadable response from billing provider"}}
    if status >= 400:
        message = ((data.get("error") or {}).get("message")
                   or "billing provider returned HTTP %s" % status)
        raise RuntimeError(message)
    return data


def create_checkout(root, workspace, plan, success_url, cancel_url, http_post=None):
    """Create a subscription Checkout Session and return its hosted URL."""
    if plan not in PURCHASABLE:
        raise ValueError("choose the team or business plan")
    if not _secret():
        raise RuntimeError("Billing is not configured yet")
    state = load(root, workspace)
    if (state.get("subscription") and state.get("status") in
            ("active", "trialing", "past_due") and state.get("stripe_customer")):
        raise RuntimeError(
            "This workspace already has a subscription; use the billing portal "
            "to change or cancel it")
    params = {
        "mode": "subscription",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": workspace,
        "line_items[0][price]": price_id(plan),
        "line_items[0][quantity]": "1",
        "metadata[workspace]": workspace,
        "metadata[plan]": plan,
        "subscription_data[metadata][workspace]": workspace,
        "subscription_data[metadata][plan]": plan,
        "allow_promotion_codes": "true",
    }
    # Subscription mode always creates a customer, and Stripe rejects
    # ``customer_creation`` outside payment mode.
    if state.get("stripe_customer"):
        params["customer"] = state["stripe_customer"]
    data = _post("/v1/checkout/sessions", params, http_post=http_post)
    if not data.get("url"):
        raise RuntimeError("billing provider did not return a checkout URL")
    return data["url"]


def create_portal(root, workspace, return_url, http_post=None):
    if not _secret():
        raise RuntimeError("Billing is not configured yet")
    state = load(root, workspace)
    if not state.get("stripe_customer"):
        raise RuntimeError("No billing account yet; start a subscription first")
    data = _post("/v1/billing_portal/sessions",
                 {"customer": state["stripe_customer"], "return_url": return_url},
                 http_post=http_post)
    if not data.get("url"):
        raise RuntimeError("billing provider did not return a portal URL")
    return data["url"]


def verify_webhook(payload, signature_header, secret, tolerance=300, now=None):
    """Verify Stripe's ``t=...,v1=...`` HMAC-SHA256 signature."""
    if not secret or not signature_header:
        return False
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    stamp, signatures = None, []
    for part in signature_header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            stamp = value
        elif key == "v1":
            signatures.append(value)
    if not stamp or not signatures:
        return False
    try:
        stamp_int = int(stamp)
    except ValueError:
        return False
    if abs((time.time() if now is None else now) - stamp_int) > tolerance:
        return False
    expected = hmac.new(secret.encode("utf-8"), b"%d." % stamp_int + payload,
                        hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in signatures)


def _period_end(subscription):
    """``current_period_end``, from the subscription or its first item.

    Stripe's newer API versions moved the field onto subscription items; read
    both so an event from either version stores the real period end.
    """
    value = subscription.get("current_period_end")
    if value is None:
        items = ((subscription.get("items") or {}).get("data") or [])
        for item in items:
            if isinstance(item, dict) and item.get("current_period_end") is not None:
                value = item["current_period_end"]
                break
    return value


def interpret_event(event):
    """Map a Stripe event to a billing change. Returns None if not actionable."""
    if not isinstance(event, dict):
        return None
    kind = event.get("type") or ""
    obj = ((event.get("data") or {}).get("object") or {})
    meta = obj.get("metadata") or {}
    if kind == "checkout.session.completed":
        workspace = obj.get("client_reference_id") or meta.get("workspace")
        if not workspace:
            return None
        # The session's ``expires_at`` is when the checkout URL stops working,
        # not when the subscription period ends; only subscription events carry
        # ``current_period_end``, so leave the stored value untouched here.
        return {"workspace": workspace, "plan": meta.get("plan") or TEAM,
                "status": "active", "customer": obj.get("customer"),
                "subscription": obj.get("subscription")}
    if kind in ("customer.subscription.updated", "customer.subscription.created"):
        workspace = meta.get("workspace")
        if not workspace:
            return None
        status = obj.get("status") or "active"
        plan = meta.get("plan") or TRIAL
        if status in ("canceled", "unpaid", "incomplete_expired"):
            plan = TRIAL
        return {"workspace": workspace, "plan": plan, "status": status,
                "customer": obj.get("customer"), "subscription": obj.get("id"),
                "period_end": _period_end(obj)}
    if kind == "customer.subscription.deleted":
        workspace = meta.get("workspace")
        if not workspace:
            return None
        return {"workspace": workspace, "plan": TRIAL, "status": "canceled",
                "customer": obj.get("customer"), "subscription": obj.get("id"),
                "period_end": _period_end(obj)}
    return None


def apply_event(root, event):
    change = interpret_event(event)
    if not change:
        return None
    workspace = change["workspace"]
    state = set_plan(root, workspace, change["plan"],
                     customer=change.get("customer"),
                     subscription=change.get("subscription"),
                     status=change.get("status") or "active",
                     period_end=change.get("period_end"))
    return {"workspace": workspace, "plan": state["plan"], "status": state["status"]}
