# Privacy Notice (DRAFT)

> **Draft, not legal advice.** Counsel must review this and the bracketed facts must
> be true before it is published.

Last updated: [DATE]

## What we collect

| Data | Why | Where it lives |
|---|---|---|
| Workspace name, username, display name, role | Sign-in and audit | `EP_DATA/tenants/<workspace>/users.json` (password hashes only) |
| Session token | Keep you signed in | Cookie `ep_session`, HttpOnly; hashed at rest in `EP_DATA/sessions.json` |
| Policy documents and questionnaires you upload | Produce cited drafts | `EP_DATA/tenants/<workspace>/` |
| Draft and approved answers, review decisions | Exports and the review queue | Same workspace folder |
| Audit log (who approved or edited what) | Accountability | `EVIDENCE_HOME/<workspace>/audit.jsonl` |
| Access log (IP, path, status, user, duration) | Abuse prevention and debugging | `EP_DATA/access.log`, rotated at 10 MB |

We do not use analytics, advertising or third-party cookies. The console loads no
external scripts, fonts or images.

## What we do not collect

No passwords in plain text, no payment card data, no special-category data, no
protected health information. Upload only documents you are allowed to share.

## Who can see it

- People in your workspace, according to their role: viewers read, reviewers decide,
  admins manage the team.
- The operator of this deployment, who has filesystem access to the database. [Name
  the operator, and say whether support staff can read customer content.]
- Subprocessors, if any: see [SUBPROCESSORS.md](SUBPROCESSORS.md). Today the default
  deployment is a single host with no third-party processors; if you enable the hosted
  AI check, the policy sentence and the question are sent to that provider.

## AI check

It is off by default. With `EP_LLM_PROVIDER=off` no content leaves the machine. When a
hosted provider is configured, the service sends one question and one evidence
sentence per check; it never sends the whole document set. A failed check never passes
an answer.

## Retention

- Runs: kept until you delete the workspace, or `EP_RETENTION_DAYS` days if set.
- Backups: daily snapshots, `EP_BACKUP_KEEP` kept (default 7), in `EP_DATA/backups`.
- Access logs: rotated at 10 MB, one previous file kept.
- Deleted workspace: documents, runs, users, sessions and the review queue are removed
  immediately; backups age out on the schedule above.

## Your rights

[Contact email]. You can export the drafts you generated, delete the workspace, and ask
us for a copy of the audit log. [Add the jurisdiction-specific rights and the
complaint route.]

## Security

See [../SECURITY.md](../SECURITY.md). No system is perfectly secure; we describe what
is and is not in place rather than claiming otherwise.
