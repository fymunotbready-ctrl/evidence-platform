# FINAL REPORT

## What works

- Web application runs from `python3 -m server.app` or Docker Compose with a
  persistent data volume.
- Config validation fails fast on missing required environment variables.
- Secure session cookies follow `EP_BASE_URL` (https) or `X-Forwarded-Proto`.
- Security questionnaire pipeline: upload policy docs, upload/preview/correct
  questionnaires, answer with cited source sentences, review queue, finalize,
  export.
- Supported questionnaire formats: CSV, XLSX, BIFF XLS, DOCX, text-based PDF.
- Scanned PDFs are rejected with a clear error (no OCR).
- Export formats: XLSX (including SpreadsheetML for .xls questionnaires), CSV;
  DOCX questionnaires export back to DOCX preserving original layout (answers
  appended after each question); PDF questionnaires export as XLSX with a note
  that in-place form filling is not supported.
- Google Drive connector (requires a configured OAuth app).
- Approved-answer memory with policy-hash staleness.
- TOTP MFA with recovery codes, SCIM, SSO config, audit log export.
- SMTP email notifications (disabled when unset).
- Trust center public page from approved answers.
- Benchmark: 168 questions (118 dev, 50 held-out) across 12 policy docs.

## What was tested

- `python3 -m unittest discover -s tests`: 323 tests, all passing.
- Held-out benchmark: 50 cases, 16 auto-correct, 22 good drafts, 0 misses,
  0 unsafe; usable-draft rate 76%; 12 correctly routed to review;
  auto-coverage 32%; false-answer rate 0.0%.
- Dev benchmark: 118 cases, auto 79, draft 23, miss 2, unsafe 0; useful 86%.
- Container smoke script syntax checked (`bash -n`); Docker execution blocked
  because Docker is unavailable in this environment.
- Local `/api/health` returns ok.

## What was NOT tested

- Docker container health check inside a real container (blocked: no Docker).
- Live Google OAuth end-to-end (requires a Google Cloud OAuth app).
- Live Stripe billing end-to-end (requires live keys).
- Live LLM provider quality (only a stub server was exercised).
- Real customer questionnaires and human answer keys (synthetic benchmark only).
- At-rest encryption, off-host backups, independent penetration test.
- Multi-user concurrency and load.
- DOCX write-back preserving original layout (implemented: appends answer paragraphs
  to a copy of the original .docx; complex nested layouts not filled in place).
- PDF fillable-field write-back (not implemented; exports a clean XLSX with a UI note).
- Meta controls (categories, assignment, due dates, published flags) are API-only;
  no UI controls are wired yet.
- At-rest encryption is optional and requires the `cryptography` package +
  `EP_AT_REST_KEY`; otherwise plaintext on disk.

## Notes

- Benchmark numbers are on synthetic data and are reported as "on our
  benchmark", not as proof of real-world accuracy.
- No claim of certification, compliance, or 100% accuracy is made.