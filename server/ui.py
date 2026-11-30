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
  <div class="msg" id="msg"></div>

  <section id="login-panel">
    <h2>Sign in</h2>
    <form id="login-form" autocomplete="on">
      <div class="row">
        <div><label for="ws">Workspace</label><input type="text" id="ws" autocomplete="organization"></div>
        <div><label for="user">Username</label><input type="text" id="user" autocomplete="username"></div>
        <div><label for="pass">Password</label><input type="password" id="pass" autocomplete="current-password"></div>
        <button id="login" type="submit">Sign in</button>
      </div>
    </form>
    <p class="hint">Accounts are created by your workspace admin. Every answer you approve is
      recorded against your account, not against a typed name.</p>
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
    </div>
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
    el("login-panel").hidden = false;
    el("pass").value = "";
    ["team-panel", "account-panel", "pol-panel", "run-panel", "runs-panel", "review-panel"].forEach(function (id) {
      el(id).hidden = true;
    });
  }

  function signedIn(user) {
    me = user;
    el("who").textContent = user.name + " (" + user.role + ") - workspace " + user.workspace;
    el("signout").hidden = false;
    el("login-panel").hidden = true;
    el("account-panel").hidden = false;
    el("account-who").textContent = user.name + " (" + user.username + ", " + user.role +
                                    ") in workspace " + user.workspace + ".";
    el("pw-user").value = user.username;
    el("team-panel").hidden = !isAdmin();
    el("pol-panel").hidden = false;
    el("run-panel").hidden = !canReview();
    el("runs-panel").hidden = false;
    el("pol-upload-row").hidden = !canReview();
    el("run-start-row").hidden = !canReview();
    el("pass").value = "";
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
      if (isAdmin()) { loadTeam(); }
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
                 password: el("pass").value || "" };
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

  function startRun() {
    var f = el("qfile").files[0];
    if (!f) { return show("Choose a questionnaire file first.", "warn"); }
    var fd = new FormData();
    fd.append("file", f, f.name);
    show("Answering " + f.name + "...", "");
    api("/api/questionnaires", { method: "POST", body: fd }).then(function (res) {
      var v = res.verify || {};
      var line = res.questions + " questions: " + res.answered + " answered with a citation, " +
                 res.needs_review + " need human review.";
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

  function wire() {
    el("login-form").addEventListener("submit", function (ev) { ev.preventDefault(); login(); });
    el("pw-form").addEventListener("submit", function (ev) { ev.preventDefault(); changePassword(); });
    el("audit-dl").addEventListener("click", downloadAudit);
    el("signout").addEventListener("click", logout);
    el("pol-upload").addEventListener("click", uploadPolicies);
    el("run-start").addEventListener("click", startRun);
    el("nadd").addEventListener("click", addUser);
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
