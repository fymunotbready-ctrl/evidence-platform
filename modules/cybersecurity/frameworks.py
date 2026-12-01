"""Map a question/answer to compliance framework control IDs.

Used to tag exported answers so one answer set covers multiple frameworks.
"""
KEYWORDS = {
    "soc2": {
        "CC6.1": ["access", "mfa", "authentication", "role"],
        "CC6.6": ["encryption", "at rest", "in transit", "tls"],
        "CC7.2": ["monitoring", "logging", "audit"],
        "CC8.1": ["change", "deployment", "release"],
        "A1.2": ["backup", "retention", "availability"],
    },
    "iso27001": {
        "A.9.2.1": ["access", "registration", "mfa"],
        "A.10.1.1": ["encryption", "cryptographic"],
        "A.12.3.1": ["backup", "retention"],
        "A.12.4.1": ["logging", "monitoring", "audit"],
        "A.14.2.2": ["change", "secure development"],
    },
    "gdpr": {
        "Art.32": ["encryption", "security", "confidentiality", "integrity"],
        "Art.30": ["records", "processing", "documentation"],
        "Art.33": ["breach", "incident", "notification"],
    },
}


def tag(question, answer=""):
    text = (str(question) + " " + str(answer)).lower()
    out = []
    for fw, controls in KEYWORDS.items():
        for cid, kws in controls.items():
            if any(k in text for k in kws):
                out.append(f"{fw}:{cid}")
    return sorted(set(out))
