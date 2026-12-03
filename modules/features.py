"""Feature flags for modules outside the focused security-questionnaire product.

Module B (cybersecurity) is always on. Modules A, C and D remain available for
their own tests and for operators who explicitly opt in, but they are never shown
in the web console and their CLI entry points are disabled by default.
"""

import os

_FLAG = "EP_ENABLE_NON_SECURITY_MODULES"


def non_security_enabled():
    return os.environ.get(_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def require_non_security():
    """Return an exit code when a non-security CLI is disabled, else None."""
    if non_security_enabled():
        return None
    print("Disabled by default. Set %s=1 to run this CLI." % _FLAG)
    return 2
