# M3 — Google Drive connector

Plan for the next milestone: pull policy documents and questionnaires from Google
Drive, and push the exported answer workbook back. Written 2026-12-03, before any
code, so it can be started file by file.

## Goal

A reviewer in a workspace clicks **Connect Google Drive**, picks a folder or a file,
and gets the same experience they already have for local uploads:

- policy documents saved into `tenants/<t>/policies/`, exactly like
  `POST /api/policies`;
- questionnaires opened in the existing preview/correction step, so a human fixes the
  question list before any answer is drafted;
- the finalized `.xlsx` written back to Drive as a new file next to the source.

Human approval stays in front of every export. Nothing is sent back to Drive
automatically.

## What already exists

- `server/connectors.py` — a small registry with `generic_csv_url` and
  `generic_json_url`. Each entry has an id, name, description, `required` and
  `optional` params. `pull()` returns `[{"question": ...}]`; `push()` is a no-op
  summary for the generic connectors.
- `GET /api/connectors` — lists the registry to the console.
- `POST /api/connectors/import` — `{connector, params}` → `{questions, count}`
  (reviewer role).
- `POST /api/connectors/push` — `{connector, params, answers}` (reviewer role).
- `POST /api/previews` / `POST /api/questionnaires` — the M2 preview/correction
  flow; `_preview_create()` writes the upload to
  `tenants/<t>/previews/<id>/input<ext>` and parses it with `read_questions()`.
- `_policy_files()`, `_upload_policies()` — policy storage and the supported
  extensions list `SUPPORTED`.
- `tenant_dir(t, ...)` for per-workspace paths, `_need("reviewer")` for roles,
  `_audit(user, action, detail)` for the audit log.

The generic connectors only return question text. Google Drive needs real files, so
it should reuse the preview flow rather than the text-only pull path.

## Design

### Connector id

Register one entry in `server/connectors.py`:

```
"google_drive": {
    "name": "Google Drive",
    "description": "Pull policies or a questionnaire from a Drive file or folder.",
    "required": ["file_id"],            # or folder_id for a folder import
    "optional": ["folder_id", "kind"],  # kind: "policy" | "questionnaire"
}
```

`pull("google_drive", params)` returns file descriptors, not bare questions:

```
[{"name": "security.md", "mime": "text/markdown", "data": b"...", "drive_id": "..."}]
```

Keep `generic_csv_url` / `generic_json_url` unchanged; they take the text path and
keep working.

### Auth and tokens

- `GET /api/connectors/google/status` → `{"connected": bool, "account": "a***@b.com",
  "scopes": [...], "connected_at": ts}`. Never returns a token.
- `POST /api/connectors/google/connect` — `{code, redirect}`; server-side code
  exchange, then stores the refresh token.
- `DELETE /api/connectors/google` — revoke locally (call Drive revoke, ignore
  failures) and delete the stored token.
- Storage: `tenants/<t>/connectors/google.json`, mode `0600`, like
  `sessions.json`/`users.json`. Values are never logged and never echoed in an API
  response or an audit detail.
- Access tokens last about an hour, so `google_oauth.access_token()` refreshes
  with the stored refresh token when the stored one is within a minute of expiry
  (or already past it) and saves the new pair. A refused refresh is a 400
  "authorization expired; reconnect it", so the reviewer re-runs the connect
  step instead of seeing a silent failure.
- `GET /api/connectors` marks `google_drive` as `configured: false` while
  `EP_GOOGLE_CLIENT_ID`/`EP_GOOGLE_CLIENT_SECRET` are absent, so the console can
  hide the panel.
- Scope: `drive.file` only (files the app created or the user picked). Do not ask for
  full `drive.readonly`.
- Admin or reviewer role required on every Drive route; every connect, import and
  push writes an audit entry with the file id, never file contents.

### Drive client

New module `server/drive.py`, standard library only, matching the rest of the
project (no new dependency). Done in step 2:

- `list_files(token, folder_id, page_token=None, page_size=100)` →
  `{"files": [{id, name, mime, modified}], "next_page_token": str|None}`.
- `download(token, file_id)` → `{"name", "mime", "data", "drive_id"}`; Google
  Docs/Sheets are exported to `.docx`/`.xlsx` via the Drive `export` endpoint and
  the name gets the matching extension, so they land in the formats the readers
  already handle.
- `upload(token, name, data, folder_id=None, mime=XLSX_MIME)` → `{"file_id",
  "name"}`: multipart upload, always a new file, MIME
  `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`.
- `DriveError`: messages are safe to show ("authorization
  expired; reconnect it", "Not found in Google Drive", "could not be reached") and
  never carry a response body, file name or token.
- Every Drive name goes through `safe_name()`, so `../../etc/passwd` becomes
  `passwd` and cannot escape the policies directory.
- Base URL and timeout come from env so tests can point at a local fake:
  `EP_DRIVE_API_BASE` (default `https://www.googleapis.com`), `EP_DRIVE_TIMEOUT`
  (default 30s). `EP_DRIVE_TOKEN_URL` belongs to the connect flow in step 3.

### Import flow

1. `POST /api/connectors/import` with `{connector: "google_drive", params}`.
2. `kind: "policy"` → check the extension against `SUPPORTED`, write into
   `tenants/<t>/policies/`, return `{"saved": [...]}` like `_upload_policies`.
3. `kind: "questionnaire"` (or a questionnaire extension) → **do not answer
   directly**. Extract the preview creation in `_preview_create()` into a helper
   `_preview_from_bytes(t, name, data)` and call it, so the Drive file gets the
   same editable preview, warnings and 400 handling as an upload. The response is
   the existing `{preview_id, filename, format, questions, warnings}`.
4. Prune to three previews with the existing `_previews_prune()`.

That refactor is the first code change and keeps one code path for local and Drive
uploads.

### Export flow

1. `POST /api/connectors/push` with `{connector: "google_drive", params:
   {folder_id, run_id}}` once the run is finalized (reuse the finalize/export
   logic; a non-finalized run is a 409 with the same "not finalized" wording).
2. Download or regenerate the export `.xlsx`, then `drive.upload()` it as
   `<original name> — answers.xlsx`. The name keeps the source name as it was
   written (spaces and the em dash included); only path-like parts are stripped,
   so a questionnaire called `q — 2026` exports as `q — 2026 — answers.xlsx`.
3. Response: `{"uploaded": true, "file_id": ..., "name": ...}`. Never claim a push
   when the upload failed; return a clear 502-style error instead.

### Console

One panel under settings, after the work panels: **Connect Google Drive** button,
connected account, folder/file browser, "Import policies" and "Open questionnaire",
a disconnect button. Hidden when Drive is not configured, like the other optional
integrations. No new top-level page.

### Tests

Use a local fake Drive like the existing `Reject` stub in `tests/test_product.py`:

- `tests/test_drive.py` — `list_files`, `download`, `upload` against the fake
  (`EP_DRIVE_API_BASE` set per test, restored afterwards).
- `tests/test_product.py` — end-to-end: connect → import policy → import a
  questionnaire file into a preview → correct the questions → run → finalize →
  push → the fake records one upload of an `.xlsx`.
- Isolation: a Drive connection in workspace A is a 404/401 from workspace B.
- Failure: a revoked token is a 401 with a "reconnect" message and no partial data
  on disk, following the "failed run leaves no partial data" rule.

No test may call the real Google API; the suite must pass offline.

## Order of work

1. ~~Extract `_preview_from_bytes()` and keep the M2 tests green.~~ Done:
   `Handler._preview_from_bytes(t, name, data)` returns the preview payload and
   `_preview_create()` only parses the upload and sends it. Start at step 2.
2. ~~Add `server/drive.py` plus its fake-server tests.~~ Done: `tests/test_drive.py`
   covers listing (and paging), download, Drive-sheet export, multipart upload,
   name escaping, a revoked token, a missing file, no token and an unreachable
   server against a local `ThreadingHTTPServer`. Start at step 3.
3. ~~Add token storage and the connect/status/disconnect routes.~~ Done:
   `server/google_oauth.py` exchanges the code at `EP_DRIVE_TOKEN_URL`, stores the
   record in `tenants/<t>/connectors/google.json` (mode 0600), revokes on
   disconnect (best effort) and masks the account as `a***@b.com`.
   `GET /api/connectors/google/status`, `POST /api/connectors/google/connect`
   and `DELETE /api/connectors/google` answer 501 while the client id/secret are
   absent. `tests/test_google_connector.py` covers exchange failures, masking,
   isolation, revoke and the routes against a local fake OAuth server. Start at
   step 4.
4. ~~Wire `google_drive` into `pull()` for policies and questionnaires.~~ Done:
   `server/connectors.py` registers `google_drive`; `pull(id, params, token)`
   returns `{name, mime, data, drive_id}` descriptors for one file or a folder,
   reading the token from the stored connection rather than the request body.
   `_google_drive_import()` validates and saves policies like an upload or opens
   the questionnaire preview, and audits the Drive file ids only. Tests:
   `tests/test_google_connector.py` against the local fake. Start at step 5.
5. ~~Wire `push()` to Drive.~~ Done: `POST /api/connectors/push` with
   `{connector: "google_drive", params: {run_id, folder_id?}}` uploads the
   finalized `final.xlsx` as `<source name> — answers.xlsx` via `drive.upload()`,
   always a new file, and audits only the run id, file id and Drive name. A run
   still waiting on review is a 409 (nothing is uploaded), an unconnected Drive a
   400, and a failed upload is an error, never `uploaded: true`. The source name
   comes from the run's `meta.json`, written when the run is created. Tests:
   upload recorded with the `.xlsx` MIME and folder, 409 when not finalized, 400
   when not connected, and a failed upload that claims nothing. Start at step 6.
6. ~~Add the console panel.~~ Done: `#drive-box` under `#connectors-panel` in
   `server/ui.py`: **Connect Google Drive** (opens the consent URL), the masked
   connected account, a folder id field with **Browse folder**, **Import
   policies**, **Open questionnaire** (same editable preview as an upload) and
   **Disconnect**. Hidden while the OAuth app is not configured (the
   `/api/connectors` `configured` flag) and only shown to reviewers. `GET
   /api/connectors/google/status` now also returns `auth_url` and `redirect`
   (public client id only) and `GET /api/connectors/google/files?folder_id=...`
   lists a folder through `drive.list_files`. The consent screen returns
   `?code=`, which the console exchanges on the server. Tests in
   `tests/test_google_connector.py`: the panel markup and endpoints are served,
   the folder browser and its "not connected" 400, the consent URL without the
   client secret, and the export name keeps an em dash. Start at step 7.
7. ~~End-to-end API test and `STATUS.md` update.~~ Done: `tests/test_google_connector.py`
   `GoogleRoutesTests.test_end_to_end_drive_flow` runs connect → import policy →
   import a questionnaire into the editable preview → correct → run → finalize →
   push, and asserts the fake Drive records exactly one `.xlsx` upload
   (`q — answers.xlsx`). `STATUS.md` M3 updated.

## Env vars

- `EP_GOOGLE_CLIENT_ID`, `EP_GOOGLE_CLIENT_SECRET` — OAuth app (human-only until
  created).
- `EP_GOOGLE_REDIRECT_URI` — must match the consent screen entry.
- `EP_DRIVE_API_BASE`, `EP_DRIVE_TOKEN_URL` — override for tests only.

When the client id/secret are absent the connector is listed as not configured and
the routes answer 501, so the app keeps working without Drive.

## Blocked / human-only

- Google Cloud OAuth app, consent screen and redirect URI approval. Without these
  the connector cannot be exercised against real Drive.
- A Google account holding the permissioned policies and questionnaires to test
  with. Use synthetic files until then.

## Out of scope

- Vanta/Drata/Secureframe/OneTrust/ServiceNow connectors (still reachable through
  the generic connectors).
- Background folder watching or automatic sync; every import is explicit.
- Automatic export without human approval.
