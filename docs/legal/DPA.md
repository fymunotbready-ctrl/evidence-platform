# Data Processing Agreement (DRAFT)

> **Draft, not legal advice.** A DPA is a contract; counsel must review it before use.
> This draft describes what the software actually does so the contract can match it.

## 1. Roles

You are the controller of the personal data in the documents you upload. We are the
processor. [If the deployment is self-hosted by you, we are not a processor at all and
this DPA is unnecessary.]

## 2. Subject matter and duration

Processing lasts while the workspace exists, plus the backup retention window
(`EP_BACKUP_KEEP`, default 7 daily snapshots).

## 3. Nature and purpose

Storing documents, retrieving evidence sentences, drafting answers, recording review
decisions, and producing exports. No other purpose.

## 4. Categories of data

Business contact names and roles of your users; whatever personal data appears in the
policy documents and questionnaires you choose to upload. You agree not to upload
special-category data.

## 5. Subprocessors

Listed in [SUBPROCESSORS.md](SUBPROCESSORS.md). We will give [30] days' notice before
adding one and you may object. If you enable the hosted AI check, the model provider
becomes a subprocessor for the sentence and question sent in each check.

## 6. Security measures

As implemented today, and described honestly in [../SECURITY.md](../SECURITY.md):

- scrypt password hashes; random session tokens stored as SHA-256 digests; HttpOnly,
  SameSite=Strict cookies; sessions expire after `EP_SESSION_TTL_HOURS` (default 12).
- Role checks on every write, server-side reviewer identity, tamper-evident audit log.
- Tenant isolation by directory; every data lookup is scoped to the session workspace.
- Whole-workspace deletion; daily snapshots; configurable retention.
- No secrets in logs; tokens never written to the access log.

## 7. Assistance

We will help you answer data-subject requests that concern data we hold, insofar as the
console's export and delete actions allow. [Response time.]

## 8. Breach notification

We notify you without undue delay, and no later than [72] hours, after confirming a
breach affecting your data, with what happened, what data, and what we are doing. See
the incident runbook in [../RUNBOOK.md](../RUNBOOK.md).

## 9. Audits

[On [30] days' notice, once a year, during business hours, under confidentiality.]
There has been no independent penetration test or certification as of [DATE]; do not
promise one in this agreement until it exists.

## 10. Return and deletion

Export your drafts at any time. Deleting the workspace removes its data immediately,
apart from backups inside the retention window.

## 11. International transfers

[Describe hosting region. The default deployment is a single host in the region you
choose; there is no multi-region replication.]
