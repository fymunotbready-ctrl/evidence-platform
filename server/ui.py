"""Web console: one page, no build step, no external assets.

Everything is served from this process so the browser never talks to a third
party. The page only calls the same-origin API and renders server data with
textContent, never innerHTML, so an uploaded document cannot inject markup.

Sign-in is a workspace, a username and a password. The session is an HttpOnly
cookie; the page never stores a token, and the reviewer name on a decision is
whatever identity the server resolved, not text typed into a box.
"""

CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")

LANDING = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Evidence Platform - cited security questionnaire answers</title>
<style>
:root { --ink:#14171a; --muted:#5b6670; --line:#dfe4e8; --brand:#1f5f8b; --bg:#f7f9fa; --soft:#eef4f8; }
* { box-sizing:border-box; }
body { margin:0; font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }
a { color:var(--brand); }
header { max-width:1060px; margin:0 auto; padding:22px 22px 0; display:flex; align-items:center; gap:14px; }
header strong { font-size:17px; letter-spacing:-.01em; }
header nav { margin-left:auto; display:flex; gap:18px; font-size:14px; }
main { max-width:1060px; margin:0 auto; padding:54px 22px 70px; }
.hero { max-width:760px; }
.kicker { color:var(--brand); font-size:13px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; margin:0 0 12px; }
h1 { font-size:clamp(38px,6vw,60px); line-height:1.04; letter-spacing:-.035em; margin:0 0 20px; }
.lede { font-size:19px; color:var(--muted); max-width:660px; margin:0 0 28px; }
.cta { display:flex; align-items:center; gap:18px; flex-wrap:wrap; margin:30px 0 14px; }
.button { display:inline-block; background:var(--brand); color:#fff; text-decoration:none; padding:13px 22px; border-radius:8px; font-weight:650; }
.button:hover { background:#174b70; }
.note { color:var(--muted); font-size:13px; margin:0; }
.grid { display:grid; grid-template-columns:repeat(3,1fr); gap:16px; margin:54px 0 0; }
.card { background:#fff; border:1px solid var(--line); border-radius:10px; padding:20px; }
.card h2 { font-size:15px; margin:0 0 8px; }
.card p { color:var(--muted); font-size:14px; margin:0; }
.example { margin-top:34px; background:#fff; border:1px solid var(--line); border-radius:10px; padding:22px; }
.example .q { font-weight:650; margin:0 0 10px; }
.example .a { border-left:3px solid var(--brand); padding:8px 14px; margin:0 0 10px; }
.example .cite { color:var(--muted); font-size:13px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }
footer { max-width:1060px; margin:0 auto; padding:0 22px 34px; color:var(--muted); font-size:13px; }
@media (max-width:760px) { .grid { grid-template-columns:1fr; } main { padding-top:36px; } header nav { display:none; } }
</style>
</head>
<body>
<header>
  <strong>Evidence Platform</strong>
  <nav><a href="/demo">Live demo</a><a href="/app">Sign in</a></nav>
</header>
<main>
  <section class="hero">
    <p class="kicker">Vertical AI workflow automation</p>
    <h1>Run security questionnaires on an evidence-backed agent.</h1>
    <p class="lede">The agent plans each question, retrieves the policy passage, drafts a cited answer, checks it, and routes unsupported gaps to a human. Configure an LLM for grounded drafting; without one it falls back to extractive evidence.</p>
    <div class="cta">
      <a class="button" href="/demo">Try the live demo</a>
      <span class="note">No signup. Seeded with sample policies and a questionnaire.</span>
    </div>
    <p class="note">The demo workspace is temporary and resets automatically. Do not upload real customer data.</p>
  </section>

  <section class="grid">
    <div class="card"><h2>Cited, not guessed</h2><p>Each answer points back to the policy sentence that supports it, so a reviewer can check the source instead of trusting a model.</p></div>
    <div class="card"><h2>Humans decide the gaps</h2><p>Low-confidence answers and questions with no evidence go to a review queue. The signed-in reviewer is recorded in the audit log.</p></div>
    <div class="card"><h2>Export only after review</h2><p>Finalizing locks the run. The export cannot drift from the decisions that produced it.</p></div>
  </section>

  <section class="example">
    <p class="q">Do you encrypt customer data at rest?</p>
    <p class="a">All customer data is encrypted at rest with AES-256 and in transit with TLS 1.2 or higher.</p>
    <p class="cite">source: security_policy.md#1 - confidence 0.91 - cited answer</p>
  </section>
</main>
<footer>Evidence Platform - a working demo, not a certification or an audit opinion.</footer>
</body>
</html>
"""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Evidence Platform</title>
<style>
:root { --ink:#14171a; --muted:#5b6670; --line:#dfe4e8; --brand:#1f5f8b; --ok:#1d6b3f; --warn:#8a5a00; --bad:#a11d1d; --bg:#f7f9fa; }
* { box-sizing:border-box; }
body { margin:0; font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }
header { background:#fff; border-bottom:1px solid var(--line); padding:14px 20px; display:flex; gap:12px; align-items:baseline; flex-wrap:wrap; }
header h1 { font-size:18px; margin:0; }
header .who { color:var(--muted); font-size:13px; }
main { max-width:960px; margin:0 auto; padding:20px; display:grid; gap:18px; }
section { background:#fff; border:1px solid var(--line); border-radius:8px; padding:16px; }
h2 { font-size:14px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:0 0 12px; }
label { display:block; font-size:13px; color:var(--muted); margin-bottom:4px; }
input[type=text], input[type=password], input[type=file], textarea, select { width:100%; padding:8px; border:1px solid var(--line); border-radius:6px; font:inherit; background:#fff; }
textarea { min-height:64px; resize:vertical; }
button { font:inherit; padding:8px 14px; border-radius:6px; border:1px solid var(--brand); background:var(--brand); color:#fff; cursor:pointer; }
button.ghost { background:#fff; color:var(--brand); }
button.danger { background:#fff; color:var(--bad); border-color:var(--bad); }
button.small { padding:4px 10px; font-size:13px; }
button:disabled { opacity:.5; cursor:default; }
.row { display:flex; gap:10px; align-items:end; flex-wrap:wrap; }
.row > div { flex:1 1 220px; }
ul.plain { list-style:none; margin:0; padding:0; }
ul.plain li { padding:6px 0; border-bottom:1px solid var(--line); font-size:14px; }
table { width:100%; border-collapse:collapse; font-size:14px; }
th, td { text-align:left; padding:8px 6px; border-bottom:1px solid var(--line); vertical-align:top; }
th { color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:.03em; }
.msg { padding:10px 12px; border-radius:6px; font-size:14px; display:none; }
.msg.show { display:block; }
.msg.ok { background:#e8f4ec; color:var(--ok); }
.msg.warn { background:#fdf3e0; color:var(--warn); }
.msg.bad { background:#fbeaea; color:var(--bad); }
.item { border:1px solid var(--line); border-radius:8px; padding:12px; margin-bottom:12px; background:#fcfdfd; }
.item q { display:block; font-weight:600; margin-bottom:6px; }
.item .ans { background:#fff; border-left:3px solid var(--line); padding:8px 10px; margin:8px 0; white-space:pre-wrap; }
.meta { color:var(--muted); font-size:12px; }
.buttons { display:flex; gap:8px; flex-wrap:wrap; margin-top:8px; }
.badge { display:inline-block; padding:1px 7px; border-radius:99px; font-size:12px; background:#eef2f5; color:var(--muted); }
.badge.bad { background:#fbeaea; color:var(--bad); }
.badge.ok { background:#e8f4ec; color:var(--ok); }
.hint { color:var(--muted); font-size:13px; margin:6px 0 0; }
.pw { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; background:#fff; border:1px dashed var(--line); padding:2px 6px; border-radius:4px; }
.demo-banner { background:#eef4f8; border:1px solid #cfe0ec; border-radius:8px; padding:10px 12px; font-size:14px; color:#174b70; }
.demo-banner a { color:var(--brand); }
[hidden] { display:none !important; }
</style>
</head>
<body>
<header>
  <h1>Evidence Platform</h1>
  <span class="who" id="who">Signed out</span>
  <span style="flex:1"></span>
  <button class="ghost small" id="signout" hidden>Sign out</button>
</header>
<main>
  <div class="demo-banner" id="demo-banner" hidden><strong>Demo workspace.</strong> Changes are temporary. <a href="/demo?reset=1">Reset the demo</a>.</div>
  <div class="msg" id="msg"></div>

  <section id="login-panel">
    <h2>Sign in</h2>
    <form id="login-form" autocomplete="on">
      <div class="row">
        <div><label for="ws">Workspace</label><input type="text" id="ws" autocomplete="organization"></div>
        <div><label for="user">Username</label><input type="text" id="user" autocomplete="username"></div>
        <div><label for="pass">Password</label><input type="password" id="pass" autocomplete="current-password"></div>
        <div><label for="mfa">MFA code (if enrolled)</label><input type="text" id="mfa" autocomplete="one-time-code" placeholder="123456"></div>
        <button id="login" type="submit">Sign in</button>
      </div>
    </form>
    <p class="hint">Accounts are created by your workspace admin. Every answer you approve is
      recorded against your account, not against a typed name.</p>
    <hr style="border:none;border-top:1px solid var(--line);margin:14px 0">
    <h2 style="margin-top:0">Reset password (email)</h2>
    <div class="row">
      <div><label for="pr-ws">Workspace</label><input type="text" id="pr-ws"></div>
      <div><label for="pr-user">Username</label><input type="text" id="pr-user"></div>
      <button id="pr-request" type="button">Request reset</button>
    </div>
    <div class="row" style="margin-top:8px">
      <div><label for="pr-token">Reset token</label><input type="text" id="pr-token"></div>
      <div><label for="pr-new">New password</label><input type="password" id="pr-new" autocomplete="new-password"></div>
      <button id="pr-confirm" type="button">Confirm reset</button>
    </div>
    <hr style="border:none;border-top:1px solid var(--line);margin:14px 0">
    <h2 style="margin-top:0">Create a workspace</h2>
    <form id="signup-form" autocomplete="on">
      <div class="row">
        <div><label for="su-ws">Workspace</label><input type="text" id="su-ws" autocomplete="organization" placeholder="acme"></div>
        <div><label for="su-user">Username</label><input type="text" id="su-user" autocomplete="username" placeholder="owner"></div>
        <div><label for="su-name">Display name</label><input type="text" id="su-name" autocomplete="name" placeholder="Workspace owner"></div>
        <div><label for="su-pass">Password (10+ chars)</label><input type="password" id="su-pass" autocomplete="new-password"></div>
        <button id="signup" type="submit">Create workspace</button>
      </div>
    </form>
  </section>

  <section id="team-panel" hidden>
    <h2>Team</h2>
    <div class="buttons" style="margin-bottom:10px">
      <button class="ghost small" id="audit-dl">Download audit log</button>
    </div>
    <table>
      <thead><tr><th>User</th><th>Name</th><th>Role</th><th>Status</th><th></th></tr></thead>
      <tbody id="users"></tbody>
    </table>
    <div class="row" style="margin-top:12px">
      <div><label for="nu">Username</label><input type="text" id="nu" autocomplete="off" placeholder="ada"></div>
      <div><label for="nn">Display name</label><input type="text" id="nn" autocomplete="off" placeholder="Ada Lovelace"></div>
      <div><label for="nr">Role</label><select id="nr"><option value="reviewer">reviewer</option><option value="viewer">viewer</option><option value="admin">admin</option></select></div>
      <button id="nadd">Add user</button>
    </div>
    <p class="hint">Viewers can read runs and exports. Reviewers can upload, run, approve and
      finalize. Admins can also manage the team and delete the workspace.</p>
    <div id="newpw"></div>
  </section>

  <section id="account-panel" hidden>
    <h2>Your account</h2>
    <p class="meta" id="account-who"></p>
    <form id="pw-form">
      <input type="text" id="pw-user" autocomplete="username" hidden>
      <div class="row">
        <div><label for="curpass">Current password</label><input type="password" id="curpass" autocomplete="current-password"></div>
        <div><label for="newpass">New password (10+ characters)</label><input type="password" id="newpass" autocomplete="new-password"></div>
        <button id="pw-change" type="submit">Change password</button>
      </div>
    </form>
    <p class="hint">Changing your password signs out your other sessions and keeps this one open.</p>
    <hr style="border:none;border-top:1px solid var(--line);margin:14px 0">
    <h3 style="margin-top:0">Multi-factor authentication</h3>
    <p class="meta" id="mfa-status">MFA: unknown</p>
    <div id="mfa-setup-box" hidden>
      <p class="meta" id="mfa-secret"></p>
      <div class="row">
        <div><label for="mfa-code">Verification code</label><input type="text" id="mfa-code" placeholder="123456"></div>
        <button id="mfa-verify" type="button">Enable MFA</button>
      </div>
    </div>
    <div class="buttons">
      <button id="mfa-start" type="button">Set up MFA</button>
      <button id="mfa-disable" type="button" class="ghost small">Disable MFA</button>
    </div>
    <div class="row" style="margin-top:8px" id="mfa-disable-box" hidden>
      <div><label for="mfa-disable-pass">Current password</label><input type="password" id="mfa-disable-pass"></div>
      <div><label for="mfa-disable-code">Code</label><input type="text" id="mfa-disable-code"></div>
    </div>
  </section>

  <section id="billing-panel" hidden>
    <h2>Plan and usage <span class="badge" id="bill-plan"></span></h2>
    <p class="meta" id="bill-line"></p>
    <table>
      <thead><tr><th>This month</th><th>Used</th><th>Included</th></tr></thead>
      <tbody id="bill-usage"></tbody>
    </table>
    <div class="buttons" style="margin-top:12px">
      <button class="ghost small" id="bill-team" hidden>Upgrade to Team</button>
      <button class="ghost small" id="bill-business" hidden>Upgrade to Business</button>
      <button class="small" id="bill-portal" hidden>Manage subscription</button>
    </div>
    <p class="hint" id="bill-hint">Questions and agent runs reset monthly (UTC). Payment is
      handled by Stripe; this app never stores card details.</p>
  </section>

  <section id="settings-panel" hidden>
    <h2>Workspace settings (admin)</h2>
    <div class="row">
      <div><label for="llm-provider">LLM provider</label><select id="llm-provider"><option value="">(default)</option><option value="off">off</option><option value="mock">mock</option><option value="local">local</option><option value="hosted">hosted</option></select></div>
      <div><label for="llm-url">URL</label><input type="text" id="llm-url" placeholder="http://localhost:11434"></div>
      <div><label for="llm-model">Model</label><input type="text" id="llm-model"></div>
      <div><label for="llm-key">API key</label><input type="password" id="llm-key"></div>
      <div><label for="llm-local">Local only</label><select id="llm-local"><option value="">(unset)</option><option value="true">true</option><option value="false">false</option></select></div>
    </div>
    <div class="buttons"><button id="llm-save">Save LLM config</button><button class="ghost small" id="llm-load">Reload</button></div>
    <div class="row" style="margin-top:12px">
      <div><label for="apr">Required approvals per answer</label><input type="number" id="apr" min="1" max="10" value="1"></div>
      <button id="apr-save">Save approvals</button>
    </div>
    <div class="row" style="margin-top:12px">
      <div><label for="sso-mode">SSO mode</label><select id="sso-mode"><option value="">(none)</option><option value="header">trusted-header</option><option value="oidc">oidc (config only)</option></select></div>
      <div><label for="sso-issuer">Issuer</label><input type="text" id="sso-issuer"></div>
      <div><label for="sso-client">Client ID</label><input type="text" id="sso-client"></div>
      <div><label for="sso-redirect">Redirect URI</label><input type="text" id="sso-redirect"></div>
      <div><label for="sso-enabled">Enabled</label><select id="sso-enabled"><option value="">(unset)</option><option value="true">true</option><option value="false">false</option></select></div>
    </div>
    <div class="buttons"><button id="sso-save">Save SSO config</button></div>
    <div class="row" style="margin-top:12px">
      <div><label>Federation (shared answer memory)</label><select id="fed-enabled"><option value="false">disabled</option><option value="true">enabled</option></select></div>
      <button id="fed-save">Save federation</button>
    </div>
    <div class="row" style="margin-top:12px">
      <div><label>SCIM token</label><span class="pw" id="scim-tok">(not configured)</span></div>
      <button id="scim-rotate">Rotate SCIM token</button>
    </div>
    <div class="row" style="margin-top:12px">
      <div><label for="ak-name">API key name</label><input type="text" id="ak-name" placeholder="ci-bot"></div>
      <div><label for="ak-role">Role</label><select id="ak-role"><option value="reviewer">reviewer</option><option value="viewer">viewer</option><option value="admin">admin</option></select></div>
      <div><label for="ak-user">Username (optional)</label><input type="text" id="ak-user"></div>
      <button id="ak-create">Create API key</button>
    </div>
    <ul class="plain" id="ak-list"></ul>
    <div class="row" style="margin-top:12px">
      <div><label for="wh-url">Webhook URL</label><input type="text" id="wh-url" placeholder="https://example.com/hook"></div>
      <div><label for="wh-events">Events (comma)</label><input type="text" id="wh-events" value="finalize"></div>
      <button id="wh-create">Add webhook</button>
    </div>
    <ul class="plain" id="wh-list"></ul>
  </section>

  <section id="connectors-panel" hidden>
    <h2>Connectors (import questions / push answers)</h2>
    <div class="row">
      <div><label for="conn-name">Connector</label><select id="conn-name"><option value="generic_csv_url">generic_csv_url</option><option value="generic_json_url">generic_json_url</option></select></div>
      <div><label for="conn-params">Params (JSON)</label><input type="text" id="conn-params" placeholder='{"url":"..."}'></div>
    </div>
    <div class="buttons"><button id="conn-import">Import questions</button></div>
    <p class="meta" id="conn-result"></p>
  </section>

  <section id="policy-changes-panel" hidden>
    <h2>Policy changes since last acceptance</h2>
    <div class="buttons"><button class="ghost small" id="pc-refresh">Refresh</button><button id="pc-accept">Accept current policies</button></div>
    <p class="meta" id="pc-new"></p>
    <p class="meta" id="pc-changed"></p>
    <p class="meta" id="pc-deleted"></p>
    <p class="meta" id="pc-unchanged"></p>
  </section>

  <section id="sme-panel" hidden>
    <h2>SME questions for selected run</h2>
    <div class="row">
      <div><label for="sme-run">Run id</label><input type="text" id="sme-run"></div>
      <button id="sme-load">Load</button>
    </div>
    <div id="sme-items"></div>
    <div class="buttons"><button id="sme-save">Save answers</button></div>
  </section>

  <section id="trust-panel" hidden>
    <h2>Trust center</h2>
    <p class="hint">Public answers for your workspace: <a id="trust-link" target="_blank" rel="noopener">/trust/&lt;workspace&gt;</a></p>
  </section>

  <section id="pol-panel" hidden>
    <h2>Policy documents</h2>
    <ul class="plain" id="policies"></ul>
    <div class="row" id="pol-upload-row" style="margin-top:10px">
      <div><label for="pfiles">Add policy files (.md .txt .csv .docx .pdf)</label><input type="file" id="pfiles" multiple></div>
      <button id="pol-upload">Upload</button>
    </div>
    <p class="hint">Answers may only cite these documents. A question the documents do not answer stays unanswered.</p>
  </section>

  <section id="run-panel" hidden>
    <h2>Answer a questionnaire</h2>
    <div class="row" id="run-start-row">
      <div><label for="qfile">Questionnaire (.xlsx .docx .csv)</label><input type="file" id="qfile"></div>
      <button id="run-start">Run</button>
      <button id="run-agent" class="ghost">Run agent</button>
    </div>
    <p class="hint">The agent pipeline is plan &rarr; retrieve &rarr; draft &rarr; critique &rarr; route. It uses the workspace LLM config when set and otherwise falls back to cited extractive answers.</p>
    <div id="last-run" class="buttons"></div>
  </section>

  <section id="runs-panel" hidden>
    <h2>Runs</h2>
    <table>
      <thead><tr><th>Run</th><th>Questions</th><th>Flagged</th><th>AI check</th><th></th></tr></thead>
      <tbody id="runs"></tbody>
    </table>
    <p class="hint">Nothing is exportable until every flagged answer has a human decision.</p>
  </section>

  <section id="run-tools-panel" hidden>
    <h2>Run snapshot &amp; diff</h2>
    <div class="row">
      <div><label for="snap-run">Snapshot run id</label><input type="text" id="snap-run"></div>
      <button id="snap-load">Load snapshot</button>
    </div>
    <p class="meta" id="snap-info"></p>
    <div id="snap-items"></div>
    <hr style="border:none;border-top:1px solid var(--line);margin:14px 0">
    <div class="row">
      <div><label for="diff-a">From run id</label><input type="text" id="diff-a"></div>
      <div><label for="diff-b">To run id</label><input type="text" id="diff-b"></div>
      <button id="diff-run">Compare runs</button>
    </div>
    <p class="meta" id="diff-summary"></p>
    <div id="diff-items"></div>
  </section>

  <section id="review-panel" hidden>
    <h2>Review</h2>
    <p class="meta" id="review-title"></p>
    <p class="meta" id="review-who"></p>
    <div id="items"></div>
    <div class="buttons"><button id="finalize">Finalize and export</button></div>
  </section>
</main>
<script src="/ui.js"></script>
</body>
</html>
"""

JS = r"""(function () {
  "use strict";
  var me = null;
  var currentRun = null;
  var currentFinalized = false;

  function el(id) { return document.getElementById(id); }
  function canReview() { return me && (me.role === "reviewer" || me.role === "admin"); }
  function isAdmin() { return me && me.role === "admin"; }

  function show(text, kind) {
    var m = el("msg");
    m.textContent = text;
    m.className = "msg show " + (kind || "");
  }
  function clearMsg() { el("msg").className = "msg"; }
  function showErr(err) { show(err && err.message ? err.message : "Request failed", "bad"); }

  function api(path, opts) {
    opts = opts || {};
    var headers = { "X-EP-Client": "console" };
    var key;
    for (key in (opts.headers || {})) { headers[key] = opts.headers[key]; }
    return fetch(path, { method: opts.method || "GET", headers: headers, body: opts.body })
      .then(function (r) {
        var ct = r.headers.get("content-type") || "";
        if (ct.indexOf("application/json") >= 0) {
          return r.json().then(function (body) {
            if (r.status === 401) { signedOut(); }
            if (!r.ok) {
              var e = new Error(body && body.error ? body.error : "HTTP " + r.status);
              e.status = r.status;
              e.payload = body || {};
              throw e;
            }
            return body;
          });
        }
        if (!r.ok) { throw new Error("HTTP " + r.status); }
        return r.blob();
      });
  }

  function download(path, filename) {
    api(path).then(function (blob) {
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    }).catch(showErr);
  }

  function signedOut() {
    me = null;
    currentRun = null;
    el("who").textContent = "Signed out";
    el("signout").hidden = true;
    el("demo-banner").hidden = true;
    el("login-panel").hidden = false;
    el("pass").value = "";
    ["team-panel", "account-panel", "pol-panel", "run-panel", "runs-panel", "review-panel",
     "settings-panel", "connectors-panel", "policy-changes-panel", "sme-panel", "trust-panel",
     "run-tools-panel", "billing-panel"].forEach(function (id) {
      el(id).hidden = true;
    });
  }

  function signedIn(user) {
    me = user;
    el("who").textContent = user.name + " (" + user.role + ") - workspace " + user.workspace;
    el("signout").hidden = false;
    el("demo-banner").hidden = !user.demo;
    el("login-panel").hidden = true;
    el("account-panel").hidden = false;
    el("account-who").textContent = user.name + " (" + user.username + ", " + user.role +
                                    ") in workspace " + user.workspace + ".";
    el("pw-user").value = user.username;
    el("team-panel").hidden = !isAdmin();
    el("settings-panel").hidden = !isAdmin();
    el("connectors-panel").hidden = !canReview();
    el("policy-changes-panel").hidden = false;
    el("run-tools-panel").hidden = false;
    el("pc-accept").hidden = !canReview();
    el("sme-panel").hidden = !canReview();
    el("trust-panel").hidden = false;
    el("pol-panel").hidden = false;
    el("run-panel").hidden = !canReview();
    el("runs-panel").hidden = false;
    el("pol-upload-row").hidden = !canReview();
    el("run-start-row").hidden = !canReview();
    el("pass").value = "";
    mfaStatus();
    loadBilling();
  }

  function loadBilling() {
    api("/api/billing").then(function (b) {
      el("billing-panel").hidden = false;
      el("bill-plan").textContent = b.plan + (b.status && b.status !== "active" ? " - " + b.status : "");
      el("bill-line").textContent = "Usage for " + b.month + ". Your plan is enforced per workspace.";
      if (b.trial_expired) {
        el("bill-plan").textContent = b.plan + " - trial ended";
        el("bill-line").textContent = "Your free trial ended " +
          (b.trial_ends_at ? new Date(b.trial_ends_at * 1000).toISOString().slice(0, 10) : "") +
          ". New questions and users are blocked until you upgrade; your data stays available.";
      } else if (b.plan === "trial" && b.trial_ends_at && !b.demo) {
        el("bill-line").textContent = "Usage for " + b.month + ". Your trial ends " +
          new Date(b.trial_ends_at * 1000).toISOString().slice(0, 10) + ".";
      }
      var rows = [["Questions", b.usage.questions, b.limits.questions],
                  ["Agent runs", b.usage.agent_runs, b.limits.agent_runs],
                  ["Seats", b.usage.seats, b.limits.seats]];
      var body = "";
      rows.forEach(function (r) {
        var over = r[1] >= r[2];
        body += "<tr><td>" + r[0] + "</td><td" + (over ? ' class="bad"' : "") + ">" +
                r[1] + "</td><td>" + r[2] + "</td></tr>";
      });
      el("bill-usage").innerHTML = body;
      el("bill-team").hidden = !isAdmin() || !b.checkout_available;
      el("bill-business").hidden = !isAdmin() || !b.checkout_available;
      el("bill-portal").hidden = !isAdmin() || !b.portal_available;
      if (b.demo) {
        el("bill-hint").textContent = "This is the public demo workspace; plan limits do not apply.";
      }
    }).catch(function () { /* billing panel stays hidden */ });
  }

  function startCheckout(plan) {
    api("/api/billing/checkout", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ plan: plan }) })
      .then(function (r) { if (r.url) { window.location.href = r.url; } })
      .catch(showErr);
  }

  function openPortal() {
    api("/api/billing/portal", { method: "POST" })
      .then(function (r) { if (r.url) { window.location.href = r.url; } })
      .catch(showErr);
  }

  function load() {
    return api("/api/workspace").then(function (ws) {
      signedIn(ws.user);
      var list = el("policies");
      list.textContent = "";
      if (!ws.policies.length) {
        var empty = document.createElement("li");
        empty.textContent = "No policy documents yet.";
        list.appendChild(empty);
      }
      ws.policies.forEach(function (name) {
        var li = document.createElement("li");
        li.textContent = name;
        list.appendChild(li);
      });
      var tbody = el("runs");
      tbody.textContent = "";
      if (!ws.runs.length) {
        var tr = document.createElement("tr");
        var td = document.createElement("td");
        td.colSpan = 5;
        td.textContent = "No runs yet.";
        tr.appendChild(td);
        tbody.appendChild(tr);
      }
      ws.runs.forEach(function (run) { tbody.appendChild(runRow(run)); });
      var ai = ws.ai_check || {};
      if (ai.error) {
        show("AI check is misconfigured (" + ai.error + "). Answers will be held for human review.", "bad");
      }
      if (isAdmin()) { loadTeam(); loadSettings(); }
      loadPolicyChanges();
      loadTrust();
      if (currentRun) { openRun(currentRun); }
    }).catch(function (err) {
      if (err.status === 401) { signedOut(); }
      else { showErr(err); }
    });
  }

  function loadTeam() {
    return api("/api/users").then(function (data) {
      var tbody = el("users");
      tbody.textContent = "";
      data.users.forEach(function (u) {
        var tr = document.createElement("tr");
        [u.username, u.name].forEach(function (v) {
          var td = document.createElement("td");
          td.textContent = v;
          tr.appendChild(td);
        });
        var roleTd = document.createElement("td");
        var roleSel = document.createElement("select");
        roleSel.setAttribute("aria-label", "Role for " + u.username);
        ["admin", "reviewer", "viewer"].forEach(function (r) {
          var opt = document.createElement("option");
          opt.value = r; opt.textContent = r;
          if (r === u.role) { opt.selected = true; }
          roleSel.appendChild(opt);
        });
        roleSel.onchange = function () { userAction(u.username, "role", null, roleSel.value); };
        roleTd.appendChild(roleSel);
        tr.appendChild(roleTd);
        var statusTd = document.createElement("td");
        statusTd.textContent = u.disabled ? "disabled" : "active";
        tr.appendChild(statusTd);
        var acts = document.createElement("td");
        acts.className = "buttons";
        var reset = document.createElement("button");
        reset.textContent = "Reset password";
        reset.className = "small ghost";
        reset.onclick = function () { userAction(u.username, "password", null); };
        var toggle = document.createElement("button");
        toggle.textContent = u.disabled ? "Enable" : "Disable";
        toggle.className = "small " + (u.disabled ? "ghost" : "danger");
        toggle.onclick = function () { userAction(u.username, "disable", !u.disabled); };
        acts.appendChild(reset);
        acts.appendChild(toggle);
        tr.appendChild(acts);
        tbody.appendChild(tr);
      });
      return data;
    }).catch(showErr);
  }

  function showPassword(who, password, extra) {
    var box = el("newpw");
    box.textContent = "";
    var p = document.createElement("p");
    p.className = "meta";
    p.style.marginTop = "10px";
    p.textContent = (extra || "New password for ") + who + ": ";
    var code = document.createElement("span");
    code.className = "pw";
    code.textContent = password;
    p.appendChild(code);
    p.appendChild(document.createTextNode(" - shown once, send it over a channel you trust."));
    box.appendChild(p);
  }

  function userAction(username, action, disabled, role) {
    var body = {};
    if (action === "disable") { body = { disabled: disabled }; }
    if (action === "role") { body = { role: role }; }
    api("/api/users/" + encodeURIComponent(username) + "/" + action, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (res) {
      if (res.password) { showPassword(username, res.password, "New password for "); }
      show("Updated " + username + ".", "ok");
      return loadTeam();
    }).catch(function (err) {
      showErr(err);
      if (isAdmin()) { loadTeam(); }  // put a rejected role change back
    });
  }

  function addUser() {
    var username = (el("nu").value || "").trim();
    if (!username) { return show("Enter a username.", "warn"); }
    api("/api/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: username, name: (el("nn").value || "").trim(), role: el("nr").value })
    }).then(function (res) {
      showPassword(res.user.username, res.password, "Password for ");
      el("nu").value = ""; el("nn").value = "";
      return loadTeam();
    }).catch(showErr);
  }

  function login() {
    var body = { workspace: (el("ws").value || "").trim(), username: (el("user").value || "").trim(),
                 password: el("pass").value || "", mfa_code: (el("mfa") ? el("mfa").value : "") || "" };
    if (!body.workspace || !body.username || !body.password) {
      return show("Workspace, username and password are required.", "warn");
    }
    api("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (res) {
      clearMsg();
      try { localStorage.removeItem("ep_token"); } catch (e) { /* ignore */ }
      signedIn(res.user);
      return load();
    }).catch(function (err) {
      show(err.message || "Sign-in failed", "bad");
    });
  }

  function logout() {
    api("/api/logout", { method: "POST" }).then(function () { signedOut(); })
      .catch(function () { signedOut(); });
  }

  function changePassword() {
    var current = el("curpass").value || "";
    var next = el("newpass").value || "";
    if (!current || !next) { return show("Enter your current and new password.", "warn"); }
    if (next.length < 10) { return show("The new password must be at least 10 characters.", "warn"); }
    api("/api/me/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password: current, new_password: next })
    }).then(function () {
      el("curpass").value = ""; el("newpass").value = "";
      show("Password changed. Other sessions for this account were signed out.", "ok");
    }).catch(function (err) {
      if (err.status === 403) { return show("That current password is not right.", "bad"); }
      showErr(err);
    });
  }

  function mfaStatus() {
    api("/api/mfa/status").then(function (d) {
      el("mfa-status").textContent = "MFA: " + (d.enabled ? "enabled" : "not enabled");
      el("mfa-setup-box").hidden = true;
    }).catch(function () { el("mfa-status").textContent = "MFA: unknown"; });
  }
  function mfaStart() {
    api("/api/mfa/setup", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function (d) {
        el("mfa-secret").textContent = "Secret: " + d.secret + " (add to your authenticator)";
        el("mfa-setup-box").hidden = false;
      }).catch(showErr);
  }
  function mfaVerify() {
    var code = el("mfa-code").value || "";
    api("/api/mfa/verify", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code }) }).then(function () {
      el("mfa-code").value = "";
      show("MFA enabled.", "ok");
      mfaStatus();
    }).catch(showErr);
  }
  function mfaDisable() {
    var pass = el("mfa-disable-pass").value || "";
    var code = el("mfa-disable-code").value || "";
    el("mfa-disable-box").hidden = false;
    if (!pass || !code) { return show("Enter password and code to disable MFA.", "warn"); }
    api("/api/mfa/disable", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: pass, code: code }) }).then(function () {
      el("mfa-disable-pass").value = ""; el("mfa-disable-code").value = "";
      show("MFA disabled.", "ok");
      mfaStatus();
    }).catch(showErr);
  }
  function requestPasswordReset() {
    var body = { workspace: (el("pr-ws").value || "").trim(), username: (el("pr-user").value || "").trim() };
    api("/api/password-reset/request", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) }).then(function (d) {
      if (d.token) { el("pr-token").value = d.token; }
      show("Reset requested. Check email or use the token shown.", "ok");
    }).catch(showErr);
  }
  function confirmPasswordReset() {
    var body = { token: (el("pr-token").value || "").trim(), new_password: el("pr-new").value || "" };
    api("/api/password-reset/confirm", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) }).then(function () {
      el("pr-token").value = ""; el("pr-new").value = "";
      show("Password reset. You can sign in now.", "ok");
    }).catch(showErr);
  }

  function downloadAudit() {
    api("/api/audit").then(function (data) {
      var blob = new Blob([JSON.stringify(data, null, 1)], { type: "application/json" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = "audit-" + (me ? me.workspace : "workspace") + ".json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
      show("Audit log: " + data.total + " entries, chain " +
           (data.integrity ? "intact." : "BROKEN at entry " + data.first_bad_entry + "."),
           data.integrity ? "ok" : "bad");
    }).catch(showErr);
  }

  function button(label, act, runId, cls) {
    var b = document.createElement("button");
    b.textContent = label;
    b.className = "small " + (cls || "ghost");
    b.setAttribute("data-act", act);
    b.setAttribute("data-run", runId);
    return b;
  }

  function runRow(run) {
    var tr = document.createElement("tr");
    var id = document.createElement("td");
    id.textContent = run.run_id.slice(0, 8);
    var q = document.createElement("td");
    q.textContent = String(run.questions);
    var flagged = document.createElement("td");
    flagged.textContent = String(run.needs_review);
    var check = document.createElement("td");
    var badge = document.createElement("span");
    var checked = (run.verify_passed || 0) > 0;
    badge.className = "badge" + (run.verify_failed ? " bad" : (checked ? " ok" : ""));
    badge.textContent = run.verify_failed ? run.verify_failed + " failed" : (checked ? "ok" : "off");
    check.appendChild(badge);
    if (run.agent) {
      var agentBadge = document.createElement("span");
      agentBadge.className = "badge";
      agentBadge.textContent = "agent";
      agentBadge.style.marginLeft = "6px";
      check.appendChild(agentBadge);
    }
    var acts = document.createElement("td");
    acts.className = "buttons";
    if (run.needs_review) { acts.appendChild(button("Review", "review", run.run_id)); }
    acts.appendChild(button("Answers", "answers", run.run_id));
    if (run.finalized) { acts.appendChild(button("Final export", "final-dl", run.run_id)); }
    else if (canReview()) { acts.appendChild(button("Finalize", "final", run.run_id)); }
    [id, q, flagged, check, acts].forEach(function (c) { tr.appendChild(c); });
    return tr;
  }

  function uploadPolicies() {
    var input = el("pfiles");
    if (!input.files.length) { return show("Choose at least one policy file.", "warn"); }
    var fd = new FormData();
    var i;
    for (i = 0; i < input.files.length; i++) { fd.append("file", input.files[i], input.files[i].name); }
    show("Uploading policy documents...", "");
    api("/api/policies", { method: "POST", body: fd }).then(function (res) {
      show("Saved " + res.saved.length + " policy file(s).", "ok");
      input.value = "";
      return load();
    }).catch(showErr);
  }

  function startRun(agent) {
    var f = el("qfile").files[0];
    if (!f) { return show("Choose a questionnaire file first.", "warn"); }
    var fd = new FormData();
    fd.append("file", f, f.name);
    var endpoint = agent ? "/api/agent/questionnaires" : "/api/questionnaires";
    show(agent ? "Agent is planning and drafting " + f.name + "..." : "Answering " + f.name + "...", "");
    api(endpoint, { method: "POST", body: fd }).then(function (res) {
      var v = res.verify || {};
      var line = res.questions + " questions: " + res.answered + " answered with a citation, " +
                 res.needs_review + " need human review.";
      if (res.agent) {
        line = "Agent: " + res.agent.auto + " auto-answered, " + res.agent.review +
               " routed to review. " + line;
      }
      if (v.status === "failed") {
        var reasons = Object.keys(v.failures || {}).join(", ") || v.error || "unknown";
        show(line + " AI check FAILED (" + reasons + "). No answer was passed by a failed check.", "bad");
      } else if (v.status === "off") {
        show(line + " AI check is off, so answers were not model-verified.", "warn");
      } else {
        show(line + " AI check: " + v.provider + (v.local_only ? " (local only)" : "") +
             ", " + v.checked + " answer(s) checked.", "ok");
      }
      var box = el("last-run");
      box.textContent = "";
      var dl = document.createElement("button");
      dl.textContent = "Download answers";
      dl.className = "small ghost";
      dl.onclick = function () { download(res.download, "answers-" + res.run_id.slice(0, 8) + ".xlsx"); };
      box.appendChild(dl);
      if (res.needs_review) {
        var rv = document.createElement("button");
        rv.textContent = "Review flagged answers";
        rv.className = "small";
        rv.onclick = function () { openRun(res.run_id); };
        box.appendChild(rv);
      }
      el("qfile").value = "";
      return load();
    }).catch(showErr);
  }

  function itemNode(it, locked) {
    var box = document.createElement("div");
    box.className = "item";
    var q = document.createElement("q");
    q.textContent = it.question;
    box.appendChild(q);
    var ans = document.createElement("div");
    ans.className = "ans";
    // final_answer is set on every decision, so an edited item shows the edit,
    // not the original suggestion, both before and after finalize.
    ans.textContent = it.final_answer ? it.final_answer : (it.suggested_answer || "(no answer)");
    box.appendChild(ans);
    var meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = "Confidence " + it.confidence + " - sources: " +
                       ((it.sources && it.sources.length) ? it.sources.join(", ") : "none") +
                       " - status: " + it.status + (it.reviewer ? " by " + it.reviewer : "");
    box.appendChild(meta);
    if (it.agent) {
      var agentMeta = document.createElement("div");
      agentMeta.className = "meta";
      agentMeta.textContent = "Agent route: " + (it.automation || "review") +
                             " - " + (it.agent.reason || "no reason recorded");
      box.appendChild(agentMeta);
    }
    if (locked || !canReview()) { return box; }
    var ta = document.createElement("textarea");
    ta.value = it.status === "edited" && it.final_answer ? it.final_answer : (it.suggested_answer || "");
    ta.setAttribute("aria-label", "Answer text for review");
    box.appendChild(ta);
    var acts = document.createElement("div");
    acts.className = "buttons";
    var approve = document.createElement("button");
    approve.textContent = "Approve";
    approve.className = "small";
    approve.onclick = function () { decide(it.review_id, "approve", null); };
    var reject = document.createElement("button");
    reject.textContent = "Reject";
    reject.className = "small danger";
    reject.onclick = function () { decide(it.review_id, "reject", null); };
    var edit = document.createElement("button");
    edit.textContent = "Save edit";
    edit.className = "small ghost";
    edit.onclick = function () { decide(it.review_id, "edit", ta.value); };
    [approve, reject, edit].forEach(function (b) { acts.appendChild(b); });
    box.appendChild(acts);
    return box;
  }

  function openRun(runId) {
    currentRun = runId;
    el("sme-run").value = runId;
    api("/api/runs/" + runId + "/review").then(function (data) {
      currentFinalized = !!data.finalized;
      el("review-panel").hidden = false;
      var title = "Run " + runId.slice(0, 8) + " - " + data.pending + " of " + data.items.length +
                  " flagged answer(s) still pending.";
      if (data.finalized) { title += " This run is finalized, so decisions are locked."; }
      el("review-title").textContent = title;
      el("review-who").textContent = canReview()
        ? "Decisions are recorded as " + me.name + " (" + me.role + ")."
        : "Your role (" + (me ? me.role : "none") + ") can read this run but not decide.";
      el("finalize").hidden = !!data.finalized || !canReview();
      var box = el("items");
      box.textContent = "";
      if (!data.items.length) {
        var p = document.createElement("p");
        p.className = "hint";
        p.textContent = "Nothing flagged for review.";
        box.appendChild(p);
      }
      data.items.forEach(function (it) { box.appendChild(itemNode(it, !!data.finalized)); });
      el("review-panel").scrollIntoView({ behavior: "smooth", block: "start" });
    }).catch(showErr);
  }

  function decide(itemId, decision, text) {
    var body = { decision: decision };
    if (decision === "edit") {
      if (!text || !text.trim()) { return show("An edit needs text.", "warn"); }
      body.text = text.trim();
    }
    api("/api/review/" + itemId, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function () {
      show("Recorded: " + decision + " for " + itemId + ".", "ok");
      return load();
    }).catch(showErr);
  }

  function finalizeRun(runId) {
    api("/api/runs/" + runId + "/finalize", { method: "POST" }).then(function (res) {
      show("Final export ready: " + res.questions + " questions, " + res.learned +
           " approved answer(s) learned.", "ok");
      download("/api/files/" + runId + "/final.xlsx", "final-" + runId.slice(0, 8) + ".xlsx");
      return load();
    }).catch(function (err) {
      var pending = err.payload && err.payload.pending;
      if (err.status === 409) {
        show(err.message + (typeof pending === "number" ? " (" + pending + " pending)." : "."), "warn");
      } else { showErr(err); }
    });
  }

  function signup() {
    var body = { workspace: (el("su-ws").value || "").trim().toLowerCase(),
                 username: (el("su-user").value || "").trim().toLowerCase() || "owner",
                 name_display: (el("su-name").value || "").trim(),
                 password: el("su-pass").value || "" };
    if (!body.workspace) { return show("Enter a workspace name.", "warn"); }
    if (!body.password || body.password.length < 10) { return show("Password must be at least 10 characters.", "warn"); }
    api("/api/signup", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) }).then(function (res) {
      clearMsg();
      el("ws").value = res.workspace;
      el("user").value = res.username;
      show("Workspace created. Signing you in...", "ok");
      signedIn(res.user);
      return load();
    }).catch(showErr);
  }

  function loadSettings() {
    if (!isAdmin()) { return; }
    api("/api/llm/config").then(function (d) {
      var c = d.config || {};
      el("llm-provider").value = c.provider || "";
      el("llm-url").value = c.url || "";
      el("llm-model").value = c.model || "";
      el("llm-key").value = "";
      el("llm-local").value = (c.local_only === true) ? "true" : (c.local_only === false ? "false" : "");
    }).catch(function () {});
    api("/api/approvals").then(function (d) { el("apr").value = d.required || 1; }).catch(function () {});
    api("/api/federation").then(function (d) { el("fed-enabled").value = d.enabled ? "true" : "false"; }).catch(function () {});
    api("/api/sso/config").then(function (d) {
      var c = d.config || {};
      el("sso-mode").value = c.mode || "";
      el("sso-issuer").value = c.issuer || "";
      el("sso-client").value = c.client_id || "";
      el("sso-redirect").value = c.redirect_uri || "";
      el("sso-enabled").value = (c.enabled === true) ? "true" : (c.enabled === false ? "false" : "");
    }).catch(function () {});
    api("/api/scim/token").then(function (d) { el("scim-tok").textContent = d.token || "(not configured)"; }).catch(function () {});
    loadApiKeys(); loadWebhooks();
  }

  function saveLlm() {
    var body = {};
    var p = el("llm-provider").value; if (p) body.provider = p;
    var u = el("llm-url").value.trim(); if (u) body.url = u;
    var m = el("llm-model").value.trim(); if (m) body.model = m;
    var k = el("llm-key").value; if (k) body.key = k;
    var l = el("llm-local").value; if (l) body.local_only = (l === "true");
    api("/api/llm/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function () { show("LLM config saved.", "ok"); el("llm-key").value = ""; })
      .catch(showErr);
  }

  function saveApprovals() {
    var n = parseInt(el("apr").value, 10) || 1;
    api("/api/approvals", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ required: n }) })
      .then(function (d) { show("Required approvals set to " + d.required + ".", "ok"); })
      .catch(showErr);
  }

  function saveSso() {
    var body = {};
    var m = el("sso-mode").value; if (m) body.mode = m;
    var i = el("sso-issuer").value.trim(); if (i) body.issuer = i;
    var c = el("sso-client").value.trim(); if (c) body.client_id = c;
    var r = el("sso-redirect").value.trim(); if (r) body.redirect_uri = r;
    var e = el("sso-enabled").value; if (e) body.enabled = (e === "true");
    api("/api/sso/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function () { show("SSO config saved.", "ok"); })
      .catch(showErr);
  }

  function saveFederation() {
    var enabled = el("fed-enabled").value === "true";
    api("/api/federation", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: enabled }) })
      .then(function (d) { show("Federation " + (d.enabled ? "enabled" : "disabled") + ".", "ok"); })
      .catch(showErr);
  }

  function rotateScim() {
    api("/api/scim/token", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function (d) { el("scim-tok").textContent = d.token; show("SCIM token rotated.", "ok"); })
      .catch(showErr);
  }

  function loadApiKeys() {
    api("/api/api-keys").then(function (d) {
      var ul = el("ak-list"); ul.textContent = "";
      (d.keys || []).forEach(function (k) {
        var li = document.createElement("li");
        li.textContent = k.name + " (" + k.role + ", " + k.username + ")";
        var b = document.createElement("button"); b.textContent = "Revoke"; b.className = "small danger";
        b.onclick = function () { api("/api/api-keys/" + encodeURIComponent(k.id), { method: "DELETE" })
          .then(function () { show("Revoked " + k.name, "ok"); loadApiKeys(); }).catch(showErr); };
        li.appendChild(b);
        ul.appendChild(li);
      });
    }).catch(function () {});
  }

  function createApiKey() {
    var body = { name: (el("ak-name").value || "").trim() || "api-key",
                 role: el("ak-role").value,
                 username: (el("ak-user").value || "").trim() };
    api("/api/api-keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (d) {
        show("API key created: " + d.key + " (shown once)", "ok");
        el("ak-name").value = ""; el("ak-user").value = "";
        loadApiKeys();
      }).catch(showErr);
  }

  function loadWebhooks() {
    api("/api/webhooks").then(function (d) {
      var ul = el("wh-list"); ul.textContent = "";
      (d.webhooks || []).forEach(function (w) {
        var li = document.createElement("li");
        li.textContent = w.url + " [" + (w.events || []).join(",") + "]";
        var b = document.createElement("button"); b.textContent = "Delete"; b.className = "small danger";
        b.onclick = function () { api("/api/webhooks/" + encodeURIComponent(w.id), { method: "DELETE" })
          .then(function () { show("Deleted webhook", "ok"); loadWebhooks(); }).catch(showErr); };
        li.appendChild(b);
        ul.appendChild(li);
      });
    }).catch(function () {});
  }

  function createWebhook() {
    var url = (el("wh-url").value || "").trim();
    if (!url) { return show("Enter a webhook URL.", "warn"); }
    var events = (el("wh-events").value || "finalize").split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    api("/api/webhooks", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: url, events: events }) })
      .then(function (d) { show("Webhook added" + (d.secret ? ": secret " + d.secret + " (shown once)" : "") + ".", "ok");
        el("wh-url").value = ""; loadWebhooks(); })
      .catch(showErr);
  }

  function loadPolicyChanges() {
    api("/api/policies/changes").then(function (d) {
      el("pc-new").textContent = "New: " + (d.new || []).join(", ");
      el("pc-changed").textContent = "Changed: " + (d.changed || []).join(", ");
      el("pc-deleted").textContent = "Deleted: " + (d.deleted || []).join(", ");
      el("pc-unchanged").textContent = "Unchanged: " + (d.unchanged || []).join(", ");
    }).catch(function () {});
  }

  function acceptPolicies() {
    api("/api/policies/accept", { method: "POST" }).then(function (d) {
      show("Accepted " + d.accepted + " policy file(s).", "ok"); loadPolicyChanges();
    }).catch(showErr);
  }

  function importConnector() {
    var name = el("conn-name").value;
    var params = {};
    try { params = JSON.parse(el("conn-params").value || "{}"); }
    catch (e) { return show("Params must be valid JSON.", "warn"); }
    show("Importing...", "");
    api("/api/connectors/import", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ connector: name, params: params }) }).then(function (d) {
      el("conn-result").textContent = "Imported " + d.count + " question(s).";
      show("Imported " + d.count + " question(s).", "ok");
    }).catch(showErr);
  }

  function loadSnapshot() {
    var rid = (el("snap-run").value || "").trim();
    if (!rid) { return show("Enter a run id.", "warn"); }
    api("/api/runs/" + rid + "/snapshot").then(function (d) {
      el("snap-info").textContent = "Run " + rid.slice(0, 8) + " - as of " + new Date(d.as_of * 1000).toLocaleString() +
        " - " + (d.results || []).length + " question(s)" + (d.finalized ? " - finalized" : "");
      var box = el("snap-items"); box.textContent = "";
      (d.results || []).forEach(function (r) {
        var div = document.createElement("div");
        div.className = "item";
        var q = document.createElement("q"); q.textContent = r.question || "(no question)";
        div.appendChild(q);
        var ans = document.createElement("div"); ans.className = "ans";
        ans.textContent = r.final_answer ? r.final_answer : (r.suggested_answer || r.answer || "(no answer)");
        div.appendChild(ans);
        var meta = document.createElement("div"); meta.className = "meta";
        meta.textContent = "status: " + (r.verification || r.status || "-") +
          (r.needs_review ? " - needs review" : "");
        div.appendChild(meta);
        box.appendChild(div);
      });
    }).catch(showErr);
  }

  function runDiff() {
    var a = (el("diff-a").value || "").trim();
    var b = (el("diff-b").value || "").trim();
    if (!a || !b) { return show("Enter both run ids.", "warn"); }
    api("/api/runs/" + a + "/diff/" + b).then(function (d) {
      el("diff-summary").textContent = (d.total || 0) + " change(s) from " + a.slice(0, 8) + " to " + b.slice(0, 8) + ".";
      var box = el("diff-items"); box.textContent = "";
      (d.changes || []).forEach(function (c) {
        var div = document.createElement("div");
        div.className = "item";
        var q = document.createElement("q"); q.textContent = (c.question || "(no question)") + " - " + (c.change || "");
        div.appendChild(q);
        if (c.before !== null && c.before !== undefined) {
          var before = document.createElement("div"); before.className = "ans";
          before.textContent = "Before: " + (c.before_status ? ("[" + c.before_status + "] ") : "") + c.before;
          div.appendChild(before);
        }
        if (c.after !== null && c.after !== undefined) {
          var after = document.createElement("div"); after.className = "ans";
          after.textContent = "After: " + (c.after_status ? ("[" + c.after_status + "] ") : "") + c.after;
          div.appendChild(after);
        }
        box.appendChild(div);
      });
      if (!(d.changes || []).length) {
        var p = document.createElement("p"); p.className = "hint"; p.textContent = "No changes between these runs.";
        box.appendChild(p);
      }
    }).catch(showErr);
  }

  function loadTrust() {
    if (!me) { return; }
    var link = el("trust-link");
    link.href = "/trust/" + encodeURIComponent(me.workspace);
    link.textContent = "/trust/" + me.workspace;
  }

  function loadSme() {
    var rid = (el("sme-run").value || "").trim();
    if (!rid) { return; }
    api("/api/runs/" + rid + "/sme-questions").then(function (d) {
      var box = el("sme-items"); box.textContent = "";
      (d.questions || []).forEach(function (q) {
        var div = document.createElement("div");
        var p = document.createElement("p"); p.textContent = q.question; p.style.fontWeight = "600";
        div.appendChild(p);
        var ta = document.createElement("textarea");
        ta.value = q.answer || "";
        ta.setAttribute("data-q", q.question);
        div.appendChild(ta);
        var meta = document.createElement("p"); meta.className = "meta"; meta.textContent = "status: " + (q.status || "open");
        div.appendChild(meta);
        box.appendChild(div);
      });
    }).catch(showErr);
  }

  function saveSme() {
    var rid = (el("sme-run").value || "").trim();
    if (!rid) { return show("Enter a run id.", "warn"); }
    var answers = {};
    el("sme-items").querySelectorAll("textarea").forEach(function (ta) {
      var v = ta.value.trim();
      if (v) { answers[ta.getAttribute("data-q")] = v; }
    });
    api("/api/runs/" + rid + "/sme-questions", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: answers }) }).then(function (d) {
      show("Saved " + d.saved + " SME answer(s).", "ok");
    }).catch(showErr);
  }

  function wire() {
    el("login-form").addEventListener("submit", function (ev) { ev.preventDefault(); login(); });
    el("pw-form").addEventListener("submit", function (ev) { ev.preventDefault(); changePassword(); });
    if (el("mfa-start")) { el("mfa-start").addEventListener("click", mfaStart); }
    if (el("mfa-verify")) { el("mfa-verify").addEventListener("click", mfaVerify); }
    if (el("mfa-disable")) { el("mfa-disable").addEventListener("click", mfaDisable); }
    if (el("pr-request")) { el("pr-request").addEventListener("click", requestPasswordReset); }
    if (el("pr-confirm")) { el("pr-confirm").addEventListener("click", confirmPasswordReset); }
    el("audit-dl").addEventListener("click", downloadAudit);
    el("signout").addEventListener("click", logout);
    if (el("bill-team")) { el("bill-team").addEventListener("click", function () { startCheckout("team"); }); }
    if (el("bill-business")) { el("bill-business").addEventListener("click", function () { startCheckout("business"); }); }
    if (el("bill-portal")) { el("bill-portal").addEventListener("click", openPortal); }
    el("pol-upload").addEventListener("click", uploadPolicies);
    el("run-start").addEventListener("click", function () { startRun(false); });
    if (el("run-agent")) { el("run-agent").addEventListener("click", function () { startRun(true); }); }
    el("nadd").addEventListener("click", addUser);
    el("signup-form").addEventListener("submit", function (ev) { ev.preventDefault(); signup(); });
    el("llm-save").addEventListener("click", saveLlm);
    el("llm-load").addEventListener("click", loadSettings);
    el("apr-save").addEventListener("click", saveApprovals);
    el("sso-save").addEventListener("click", saveSso);
    el("fed-save").addEventListener("click", saveFederation);
    el("scim-rotate").addEventListener("click", rotateScim);
    el("ak-create").addEventListener("click", createApiKey);
    el("wh-create").addEventListener("click", createWebhook);
    el("pc-refresh").addEventListener("click", loadPolicyChanges);
    el("pc-accept").addEventListener("click", acceptPolicies);
    el("conn-import").addEventListener("click", importConnector);
    el("sme-load").addEventListener("click", loadSme);
    el("sme-save").addEventListener("click", saveSme);
    el("snap-load").addEventListener("click", loadSnapshot);
    el("diff-run").addEventListener("click", runDiff);
    el("finalize").addEventListener("click", function () {
      if (currentRun) { finalizeRun(currentRun); }
    });
    el("runs").addEventListener("click", function (ev) {
      var b = ev.target.closest("button");
      if (!b) { return; }
      var runId = b.getAttribute("data-run");
      var act = b.getAttribute("data-act");
      if (act === "review") { openRun(runId); }
      if (act === "final") { finalizeRun(runId); }
      if (act === "answers") { download("/api/files/" + runId + "/answers.xlsx", "answers-" + runId.slice(0, 8) + ".xlsx"); }
      if (act === "final-dl") { download("/api/files/" + runId + "/final.xlsx", "final-" + runId.slice(0, 8) + ".xlsx"); }
    });
  }

  wire();
  try { localStorage.removeItem("ep_token"); } catch (e) { /* ignore */ }
  api("/api/me").then(function (res) {
    if (!res.user) { signedOut(); return null; }
    signedIn(res.user);
    return load();
  }).catch(function () { signedOut(); });
}());
"""
