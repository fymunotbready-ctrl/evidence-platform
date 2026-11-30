"""Web console: one page, no build step, no external assets.

Everything is served from this process so the browser never talks to a third
party. The page only calls the same-origin API and renders server data with
textContent, never innerHTML, so an uploaded document cannot inject markup.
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
main { max-width:920px; margin:0 auto; padding:20px; display:grid; gap:18px; }
section { background:#fff; border:1px solid var(--line); border-radius:8px; padding:16px; }
h2 { font-size:14px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:0 0 12px; }
label { display:block; font-size:13px; color:var(--muted); margin-bottom:4px; }
input[type=text], input[type=password], input[type=file], textarea { width:100%; padding:8px; border:1px solid var(--line); border-radius:6px; font:inherit; background:#fff; }
textarea { min-height:64px; resize:vertical; }
button { font:inherit; padding:8px 14px; border-radius:6px; border:1px solid var(--brand); background:var(--brand); color:#fff; cursor:pointer; }
button.ghost { background:#fff; color:var(--brand); }
button.danger { background:#fff; color:var(--bad); border-color:var(--bad); }
button.small { padding:4px 10px; font-size:13px; }
button:disabled { opacity:.5; cursor:default; }
.row { display:flex; gap:10px; align-items:end; flex-wrap:wrap; }
.row > div { flex:1 1 240px; }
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
[hidden] { display:none !important; }
</style>
</head>
<body>
<header>
  <h1>Evidence Platform</h1>
  <span class="who" id="who">Not connected</span>
  <span style="flex:1"></span>
  <button class="ghost small" id="forget">Forget token</button>
</header>
<main>
  <div class="msg" id="msg"></div>

  <section>
    <h2>1. Connect your workspace</h2>
    <div class="row">
      <div>
        <label for="token">Workspace token</label>
        <input type="password" id="token" autocomplete="off" placeholder="ask your administrator">
      </div>
      <button id="connect">Connect</button>
    </div>
    <p class="hint">The token is kept in this browser only and sent as a bearer token to this server.</p>
  </section>

  <section id="pol-panel" hidden>
    <h2>2. Policy documents</h2>
    <ul class="plain" id="policies"></ul>
    <div class="row" style="margin-top:10px">
      <div><label for="pfiles">Add policy files (.md .txt .csv .docx .pdf)</label><input type="file" id="pfiles" multiple></div>
      <button id="pol-upload">Upload</button>
    </div>
    <p class="hint">Answers may only cite these documents. A question the documents do not answer stays unanswered.</p>
  </section>

  <section id="run-panel" hidden>
    <h2>3. Answer a questionnaire</h2>
    <div class="row">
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
    <div class="row" style="margin-bottom:12px">
      <div><label for="reviewer">Your name (recorded in the audit log)</label><input type="text" id="reviewer" maxlength="60" placeholder="Jane Reviewer"></div>
    </div>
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
  var token = "";
  try { token = localStorage.getItem("ep_token") || ""; } catch (e) { token = ""; }
  var currentRun = null;

  function el(id) { return document.getElementById(id); }
  function show(text, kind) {
    var m = el("msg");
    m.textContent = text;
    m.className = "msg show " + (kind || "");
  }
  function showErr(err) { show(err && err.message ? err.message : "Request failed", "bad"); }

  function api(path, opts) {
    opts = opts || {};
    var headers = {};
    if (token) { headers.Authorization = "Bearer " + token; }
    var key;
    for (key in (opts.headers || {})) { headers[key] = opts.headers[key]; }
    return fetch(path, { method: opts.method || "GET", headers: headers, body: opts.body })
      .then(function (r) {
        var ct = r.headers.get("content-type") || "";
        if (ct.indexOf("application/json") >= 0) {
          return r.json().then(function (body) {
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

  function workspaceName() { return el("who").getAttribute("data-name") || ""; }

  function setConnected(name) {
    el("who").textContent = name ? "Workspace: " + name : "Not connected";
    el("who").setAttribute("data-name", name || "");
    ["pol-panel", "run-panel", "runs-panel"].forEach(function (id) { el(id).hidden = !name; });
    if (!name) { el("review-panel").hidden = true; }
  }

  function load() {
    if (!token) { setConnected(""); return Promise.resolve(); }
    return api("/api/workspace").then(function (ws) {
      setConnected(ws.workspace);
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
      ws.runs.forEach(function (run) {
        tbody.appendChild(runRow(run));
      });
      var ai = ws.ai_check || {};
      if (ai.error) {
        show("AI check is misconfigured (" + ai.error + "). Answers will be held for human review.", "bad");
      }
    }).catch(function (err) {
      if (err.status === 401) { setConnected(""); show("That token was not accepted.", "bad"); }
      else { showErr(err); }
    });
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
    else { acts.appendChild(button("Finalize", "final", run.run_id)); }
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
    ans.textContent = (locked && it.final_answer) ? it.final_answer : (it.suggested_answer || "(no answer)");
    box.appendChild(ans);
    var meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = "Confidence " + it.confidence + " - sources: " +
                       ((it.sources && it.sources.length) ? it.sources.join(", ") : "none") +
                       " - status: " + it.status + (it.reviewer ? " by " + it.reviewer : "");
    box.appendChild(meta);
    if (locked) { return box; }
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
      el("review-panel").hidden = false;
      var title = "Run " + runId.slice(0, 8) + " - " + data.pending + " of " + data.items.length +
                  " flagged answer(s) still pending.";
      if (data.finalized) { title += " This run is finalized, so decisions are locked."; }
      el("review-title").textContent = title;
      el("finalize").hidden = !!data.finalized;
      var box = el("items");
      box.textContent = "";
      if (!data.items.length) {
        var p = document.createElement("p");
        p.className = "hint";
        p.textContent = "Nothing flagged for review. You can finalize this run.";
        box.appendChild(p);
      }
      data.items.forEach(function (it) { box.appendChild(itemNode(it, !!data.finalized)); });
      el("review-panel").scrollIntoView({ behavior: "smooth", block: "start" });
    }).catch(showErr);
  }

  function decide(itemId, decision, text) {
    var reviewer = (el("reviewer").value || "").trim();
    if (!reviewer) { return show("Enter your name before deciding; it is written to the audit log.", "warn"); }
    var body = { decision: decision, reviewer: reviewer };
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
      if (currentRun) { openRun(currentRun); }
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
    el("connect").addEventListener("click", function () {
      token = (el("token").value || "").trim();
      try { localStorage.setItem("ep_token", token); } catch (e) { /* private mode */ }
      load();
    });
    el("forget").addEventListener("click", function () {
      token = "";
      try { localStorage.removeItem("ep_token"); } catch (e) { /* ignore */ }
      location.reload();
    });
    el("pol-upload").addEventListener("click", uploadPolicies);
    el("run-start").addEventListener("click", startRun);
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
  if (token) { load(); } else { setConnected(""); }
}());
"""
