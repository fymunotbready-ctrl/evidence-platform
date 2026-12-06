"""Web console: one page, no build step, no external assets.

Everything is served from this process so the browser never talks to a third
party. The page only calls the same-origin API and renders server data with
textContent, never innerHTML, so an uploaded document cannot inject markup.

Sign-in is a workspace, a username and a password. The session is an HttpOnly
cookie; the page never stores a token, and the reviewer name on a decision is
whatever identity the server resolved, not text typed into a box.
"""

import html
import os

from server import billing

CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")

LANDING = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exhibit - security questionnaires, answered with evidence</title>
<style>
:root{--ink:#0a0a0a;--muted:#6e6e73;--muted-2:#86868b;--line:#e5e5ea;--bg:#fff;--paper:#f5f5f7;--panel:#fff;--brand:#0a0a0a;--blue:#0066cc;--blue-2:#2997ff;--accent:#2997ff}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;font:16px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text","SF Pro Display","Helvetica Neue",Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg);-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;font-feature-settings:"kern" 1,"liga" 1}
a{color:inherit}
.site-header{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.86);backdrop-filter:saturate(180%) blur(20px);border-bottom:1px solid var(--line)}
.header-inner{max-width:1180px;margin:0 auto;padding:16px 24px;display:flex;align-items:center;gap:24px}
.brand{font-size:17px;font-weight:700;letter-spacing:-.03em;text-decoration:none;display:flex;gap:6px;align-items:baseline}
.brand span{font-weight:500;color:var(--muted)}
nav{margin-left:auto;display:flex;align-items:center;gap:26px;font-size:14px}
nav a{text-decoration:none;color:var(--muted)}
nav a:hover{color:var(--ink)}
.nav-cta{color:var(--ink)!important;font-weight:650}
main{max-width:1180px;margin:0 auto;padding:72px 24px 96px}
.hero{display:grid;grid-template-columns:1.1fr .9fr;gap:72px;align-items:center;min-height:560px}
.eyebrow{display:flex;align-items:center;gap:9px;font-size:13px;font-weight:600;letter-spacing:-.005em;color:var(--blue);margin:0 0 24px}
.dot{width:7px;height:7px;border-radius:50%;background:var(--blue);display:inline-block}
h1{font-size:clamp(52px,7vw,78px);line-height:.98;letter-spacing:-.055em;font-weight:600;margin:0 0 26px;max-width:760px}
h1 em{font-style:normal;color:var(--muted-2)}
.lede{font-size:19px;line-height:1.55;color:var(--muted);max-width:600px;margin:0 0 32px}
.cta{display:flex;align-items:center;gap:18px;flex-wrap:wrap;margin:0 0 22px}
.button{display:inline-flex;align-items:center;justify-content:center;height:52px;padding:0 24px;border-radius:10px;background:var(--ink);color:#fff;text-decoration:none;font-weight:650;font-size:15px;transition:background .2s}
.button:hover{background:#1d1d1f}
.note{font-size:13px;color:var(--muted)}
.small-note{font-size:13px;color:var(--muted);margin:0;max-width:540px}
.hero-panel{background:var(--ink);color:#fff;border-radius:18px;padding:22px;min-height:400px;display:flex;flex-direction:column;border:1px solid #1d1d1f}
.panel-top{display:flex;justify-content:space-between;align-items:center;font-size:12px;letter-spacing:.02em;color:#a1a1a6;padding-bottom:20px;border-bottom:1px solid rgba(255,255,255,.15)}
.status{background:var(--blue-2);color:#001b3d;padding:5px 9px;border-radius:99px;font-weight:700;font-size:11px}
.qa{margin-top:24px}
.question{font-size:13px;color:#a1a1a6;margin:0 0 10px}
.answer{font-size:19px;line-height:1.45;letter-spacing:-.02em;margin:0 0 20px}
.source-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.source-pill{font:12px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;background:rgba(255,255,255,.12);padding:5px 8px;border-radius:6px}
.confidence{font-size:12px;color:#a1a1a6}
.panel-actions{display:flex;gap:8px;margin-top:auto;padding-top:28px}
.panel-actions span{border:1px solid rgba(255,255,255,.22);border-radius:8px;padding:9px 14px;font-size:12px;color:#d2d2d7}
.panel-actions span:first-child{background:var(--blue-2);border-color:var(--blue-2);color:#001b3d;font-weight:700}
.strip{background:var(--paper);border-top:1px solid var(--line);border-bottom:1px solid var(--line);margin:90px -24px 0;padding:22px 24px;display:flex;justify-content:center}
.strip p{font-size:13px;color:var(--muted);margin:0;text-align:center;max-width:780px}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:0;margin-top:64px;border-top:1px solid var(--line)}
.step{padding:28px 28px 0 0;border-right:1px solid var(--line)}
.step:last-child{border-right:0;padding-right:0}
.step-num{font:12px/1 "SF Mono",ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--blue);margin-bottom:20px;display:block}
.step h2{font-size:18px;letter-spacing:-.02em;margin:0 0 8px}
.step p{color:var(--muted);font-size:14px;margin:0;max-width:290px}
.statement{margin-top:90px;padding:64px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line);text-align:center}
.statement p{margin:0 auto;max-width:820px;font-size:clamp(28px,4vw,44px);line-height:1.1;letter-spacing:-.04em}
.example{margin-top:72px;display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start}
.example-copy h2{font-size:32px;line-height:1.1;letter-spacing:-.04em;margin:0 0 14px}
.example-copy p{color:var(--muted);margin:0}
.example-card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:24px}
.example-card .q{font-size:15px;font-weight:650;margin:0 0 12px}
.example-card .a{border-left:2px solid var(--blue);padding:10px 0 10px 16px;margin:0 0 14px;font-size:15px}
.example-card .cite{font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted);margin:0}
.pricing{margin-top:90px;padding-top:64px;border-top:1px solid var(--line)}
.pricing-title{font-size:clamp(30px,4vw,44px);line-height:1.08;letter-spacing:-.045em;font-weight:600;margin:0 0 14px;max-width:780px}
.pricing-lede{color:var(--muted);font-size:17px;max-width:660px;margin:0}
.plans{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:36px;align-items:stretch}
.plan{background:#fff;border:1px solid var(--line);border-radius:14px;padding:26px;display:flex;flex-direction:column}
.plan.featured{border-color:var(--ink);box-shadow:0 1px 0 var(--ink)}
.plan-head h3{font-size:18px;letter-spacing:-.02em;margin:0 0 4px}
.plan-blurb{color:var(--muted);font-size:14px;margin:0;min-height:42px}
.plan-price{font-size:34px;line-height:1.1;letter-spacing:-.04em;font-weight:600;margin:20px 0 0}
.plan-price span{display:block;font-size:13px;font-weight:400;letter-spacing:0;color:var(--muted);margin-top:6px}
.plan-list{list-style:none;margin:20px 0 26px;padding:0;font-size:14px;color:var(--muted)}
.plan-list li{padding:8px 0;border-top:1px solid var(--line)}
.plan-button{margin-top:auto;height:46px;font-size:14px}
.pricing-note{color:var(--muted);font-size:13px;max-width:780px;margin:28px 0 0}
footer{max-width:1180px;margin:0 auto;padding:36px 24px 48px;color:var(--muted);font-size:13px;border-top:1px solid var(--line)}
@media(max-width:900px){.hero{grid-template-columns:1fr;gap:40px;min-height:0;padding-top:20px}.hero-panel{min-height:340px}.steps{grid-template-columns:1fr;border-top:0;margin-top:48px}.step{border-right:0;border-top:1px solid var(--line);padding:24px 0}.statement{margin-top:56px;padding:40px 0}.example{grid-template-columns:1fr;margin-top:48px}.plans{grid-template-columns:1fr}.plan-blurb{min-height:0}main{padding-top:48px}}
@media(max-width:680px){.header-inner{padding:14px 18px}nav{gap:14px;font-size:13px}nav a:first-child{display:none}.brand span{display:none}h1{font-size:clamp(44px,13vw,62px)}main{padding-left:18px;padding-right:18px}.strip{margin-left:-18px;margin-right:-18px;padding-left:18px;padding-right:18px}footer{padding-left:18px;padding-right:18px}}
</style>
</head>
<body>
<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="/">Evidence <span>Platform</span></a>
    <nav><a href="#how">How it works</a><a href="#pricing">Pricing</a>{{DEMO_NAV}}<a class="nav-cta" href="/app">Sign in</a></nav>
  </div>
</header>
<main>
  <section class="hero">
    <div class="hero-copy">
      <p class="eyebrow"><span class="dot"></span> Security questionnaires, answered with evidence</p>
      <h1>Answer security questionnaires. <em>Keep the receipts.</em></h1>
      <p class="lede">Every draft comes from your own policies, with the supporting sentence attached. Anything the evidence cannot support goes to a named human, not into a confident guess.</p>
      <div class="cta">
        <a class="button" href="/app">Start your free trial</a>
        {{DEMO_BUTTON}}
        <a class="button" href="/samples.zip" style="background:#fff;color:var(--ink);border:1px solid var(--line)">Download sample questionnaire + policies</a>
      </div>
      <p class="note">Free for {{TRIAL_DAYS}} days. No credit card. Plan limits are enforced on the server.</p>
      <p class="small-note">{{DEMO_NOTE}}</p>
    </div>
    <aside class="hero-panel" aria-label="Sample questionnaire answer">
      <div class="panel-top"><span>Sample questionnaire</span><span class="status">Needs review</span></div>
      <div class="qa">
        <p class="question">Do you encrypt customer data at rest?</p>
        <p class="answer">All customer data is encrypted at rest with AES-256 and in transit with TLS 1.2 or higher.</p>
        <div class="source-row"><span class="source-pill">security_policy.md</span><span class="confidence">0.91 confidence</span></div>
      </div>
      <div class="panel-actions"><span>Approve</span><span>Edit</span><span>Reject</span></div>
    </aside>
  </section>

  <section class="strip"><p>Built for the teams who answer the same 200 questions every quarter. No certification claims. No hidden auto-send.</p></section>

  <section class="steps" id="how">
    <div class="step"><span class="step-num">01</span><h2>Bring your policies</h2><p>Upload the documents you already have. Answers may only cite those documents.</p></div>
    <div class="step"><span class="step-num">02</span><h2>Answer the questionnaire</h2><p>Each question shows the draft, the source sentence and a confidence score.</p></div>
    <div class="step"><span class="step-num">03</span><h2>Approve the gaps</h2><p>Unsupported answers wait for a named reviewer. Export only after every decision is recorded.</p></div>
  </section>

  <section class="statement"><p>Nothing is exported until a human has decided every flagged answer.</p></section>

  <section class="example">
    <div class="example-copy">
      <h2>Citation first, confidence second.</h2>
      <p>Reviewers should not have to trust the model. They should be able to read the sentence that supports the draft, check it, and move on.</p>
    </div>
    <div class="example-card">
      <p class="q">Do you encrypt customer data at rest?</p>
      <p class="a">All customer data is encrypted at rest with AES-256 and in transit with TLS 1.2 or higher.</p>
      <p class="cite">source: security_policy.md#1 - confidence 0.91 - cited answer</p>
    </div>
  </section>

  <section class="pricing" id="pricing">
    <p class="eyebrow"><span class="dot"></span> Pricing</p>
    <h2 class="pricing-title">Start free. Upgrade when the questionnaires keep coming.</h2>
    <p class="pricing-lede">One workspace, one bill. Limits are enforced on the server for each workspace and reset on the first of every calendar month (UTC).</p>
    <div class="plans">
{{TRIAL_CARD}}
{{TEAM_CARD}}
{{BUSINESS_CARD}}
    </div>
    <p class="pricing-note">Paid plans are monthly Stripe subscriptions created server-side; card details never touch this app and the signed webhook, not the browser, changes the plan. Every flagged answer still needs a named human decision before export - no plan can auto-send.</p>
  </section>
</main>
<footer>Exhibit - answers cited from your policies, approved by a named human. Not a certification or an audit opinion. <a href="/privacy">Privacy</a> &middot; <a href="/terms">Terms</a> &middot; <a href="mailto:rickbusiness52@gmail.com">Contact</a>.</footer>
</body>
</html>
"""


def _escape(text):
    """Escape text for the one page that renders server-built HTML."""
    return html.escape(str(text), quote=True)


def _count(value):
    return "{:,}".format(int(value))


def _price_label(plan):
    """An operator's display price, because the amount lives in Stripe."""
    env = {"team": "EP_DISPLAY_PRICE_TEAM", "business": "EP_DISPLAY_PRICE_BUSINESS"}
    label = (os.environ.get(env[plan]) or "").strip()
    if label:
        return _escape(label), "per month, billed monthly through Stripe"
    return "Monthly", "the price is confirmed on Stripe's checkout page"


def _plan_card(plan, name, blurb, featured=False):
    limits = billing.limits(plan)
    if plan == billing.TRIAL:
        price = "$0"
        sub = "for %s days, no credit card" % _count(billing.trial_days())
    else:
        price, sub = _price_label(plan)
    rows = ["%s questions a month" % _count(limits["questions"]),
            "%s seats" % _count(limits["seats"]),
            "%s agent runs a month" % _count(limits["agent_runs"])]
    return ('<div class="plan%s"><div class="plan-head"><h3>%s</h3>'
            '<p class="plan-blurb">%s</p></div>'
            '<p class="plan-price">%s<span>%s</span></p>'
            '<ul class="plan-list">%s</ul>'
            '<a class="button plan-button" href="/app">Start your free trial</a></div>'
            % (" featured" if featured else "", _escape(name), _escape(blurb),
               price, sub, "".join("<li>%s</li>" % row for row in rows)))


def landing(demo=False):
    """The public front door: pricing and a self-serve trial in every deployment.

    Plan limits come from ``server.billing`` so this page cannot drift from
    what the server enforces; a paid price is an optional operator label
    because the real amount is the Stripe price.
    """
    demo_nav = '<a href="/demo">Live demo</a>' if demo else ""
    demo_button = ('<a class="button" href="/demo" style="background:#fff;'
                   'color:var(--ink);border:1px solid var(--line)">Try the live demo</a>'
                   if demo else "")
    demo_note = (
        "The demo runs the real pipeline on synthetic data and resets "
        "automatically. Do not upload customer documents." if demo else
        "Every draft cites the sentence behind it; anything the evidence "
        "cannot support waits for a named reviewer.")
    return (LANDING
            .replace("{{DEMO_NAV}}", demo_nav)
            .replace("{{DEMO_BUTTON}}", demo_button)
            .replace("{{DEMO_NOTE}}", demo_note)
            .replace("{{TRIAL_DAYS}}", _count(billing.trial_days()))
            .replace("{{TRIAL_CARD}}", _plan_card(
                billing.TRIAL, "Trial", "Try the real pipeline on your own policies before you pay."))
            .replace("{{TEAM_CARD}}", _plan_card(
                "team", "Team", "For a team answering a customer questionnaire every quarter.", featured=True))
            .replace("{{BUSINESS_CARD}}", _plan_card(
                "business", "Business", "For a security team answering questionnaires every week.")))


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exhibit</title>
<style>
:root{--ink:#0a0a0a;--muted:#6e6e73;--muted-2:#86868b;--line:#e5e5ea;--line-2:#d2d2d7;--brand:#0a0a0a;--blue:#0066cc;--blue-2:#2997ff;--accent:#2997ff;--ok:#0066cc;--warn:#8a5a00;--bad:#b3261e;--bg:#f5f5f7;--panel:#fff}
*{box-sizing:border-box}
html{scroll-padding-top:84px}
body{margin:0;font:14.5px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","SF Pro Display","Helvetica Neue",Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg);-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;font-feature-settings:"kern" 1,"liga" 1}
header.site-header{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.86);backdrop-filter:saturate(180%) blur(20px);border-bottom:1px solid var(--line)}
.header-inner{max-width:1240px;margin:0 auto;padding:15px 24px;display:flex;align-items:center;gap:16px}
.brand{font-size:17px;font-weight:700;letter-spacing:-.03em;text-decoration:none;display:flex;gap:6px;align-items:baseline;color:var(--ink)}
.brand span{font-weight:500;color:var(--muted)}
header .who{color:var(--muted);font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:42vw}
.spacer{flex:1}
.header-inner .ghost.small,.header-inner a.ghost{white-space:nowrap}
main{max-width:1240px;margin:0 auto;padding:28px 24px 72px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-flow:dense;gap:16px;align-items:start}
section{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:22px;min-width:0;scroll-margin-top:84px}
#msg,#demo-banner{grid-column:1/-1}
#login-panel{grid-column:1/-1;max-width:800px;width:100%}
#team-panel,#settings-panel,#run-tools-panel,#review-panel,#runs-panel,#policy-changes-panel,#preview-panel{grid-column:1/-1}
h2{font-size:11px;text-transform:uppercase;letter-spacing:.12em;color:var(--muted);margin:0 0 18px;font-weight:650}
h3{font-size:14px;letter-spacing:-.01em;margin:0 0 12px}
label{display:block;font-size:11.5px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);margin-bottom:6px}
input[type=text],input[type=password],input[type=number],input[type=file],textarea,select{width:100%;padding:10px 11px;border:1px solid var(--line);border-radius:9px;font:inherit;background:#fff;color:var(--ink);outline:none}
input:focus,textarea:focus,select:focus{border-color:var(--blue);box-shadow:0 0 0 3px rgba(0,102,204,.14)}
textarea{min-height:80px;resize:vertical}
button{font:inherit;font-size:13px;font-weight:650;padding:9px 14px;border-radius:9px;border:1px solid var(--ink);background:var(--ink);color:#fff;cursor:pointer;transition:background .15s,border-color .15s}
button:hover{background:#1d1d1f;border-color:#1d1d1f}
button.ghost{background:#fff;color:var(--ink);border-color:var(--line)}
button.ghost:hover{background:#f4f4ee;border-color:#cfd1c5}
button.danger{background:#fff;color:var(--bad);border-color:#e7c9c9}
button.danger:hover{background:#fff5f5;border-color:var(--bad)}
button.small{font-size:12px;padding:6px 10px}
button:disabled{opacity:.45;cursor:default}
.row{display:flex;gap:10px;align-items:end;flex-wrap:wrap}
.row>div{flex:1 1 190px}
ul.plain{list-style:none;margin:0;padding:0}
ul.plain li{padding:9px 0;border-bottom:1px solid var(--line);font-size:13.5px;color:#333834}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:9px 7px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:650;font-size:10.5px;text-transform:uppercase;letter-spacing:.09em}
.msg{padding:11px 13px;border-radius:9px;font-size:13px;display:none;border:1px solid transparent}
.msg.show{display:block}
.msg.ok{background:#eef5fd;color:var(--ok);border-color:#d2e5fb}
.msg.warn{background:#fbf5e6;color:var(--warn);border-color:#eee0bc}
.msg.bad{background:#fbeeee;color:var(--bad);border-color:#edd2d2}
.item{border:1px solid var(--line);border-radius:11px;padding:14px;margin-bottom:12px;background:#fcfcf9}
.item q{display:block;font-weight:650;margin-bottom:8px;font-size:14px}
.item .ans{background:#fff;border-left:2px solid var(--blue);padding:9px 12px;margin:8px 0;white-space:pre-wrap;font-size:13.5px}
.item blockquote.cite{border-left:2px solid var(--muted);margin:6px 0;padding:6px 10px;font-size:12.5px;color:var(--muted);background:#f7f7f7;white-space:pre-wrap}
.item blockquote.cite .cite-src{font-style:italic}
.meta{color:var(--muted);font-size:12px;line-height:1.45}
.buttons{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.badge{display:inline-block;padding:3px 8px;border-radius:99px;font-size:11px;font-weight:650;background:#eef0e8;color:var(--muted)}
.badge.bad{background:#fbeeee;color:var(--bad)}
.badge.ok{background:#eef5fd;color:var(--ok)}
.hint{color:var(--muted);font-size:12.5px;line-height:1.5;margin:8px 0 0}
.hint a{color:var(--blue)}
.preview-item{display:grid;grid-template-columns:1fr auto;gap:10px;align-items:start}
.preview-item textarea{min-height:56px}
.preview-item button{align-self:start;margin-top:2px}
.pw{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;background:#fbfbf8;border:1px dashed #cfd1c5;padding:3px 7px;border-radius:5px;font-size:12px}
.demo-banner{background:#f5f5f7;border:1px solid #d2d2d7;border-radius:11px;padding:12px 14px;font-size:13px;color:#1d1d1f}
.demo-banner a{color:var(--blue);font-weight:600}
hr{border:0;border-top:1px solid var(--line)}
[hidden]{display:none!important}
.console-intro{grid-column:1/-1;padding:16px 0 4px}
.console-intro .eyebrow{display:flex;align-items:center;gap:8px;font-size:11px;font-weight:700;color:var(--blue);margin:0 0 10px;text-transform:uppercase;letter-spacing:.12em}
.console-intro h1{font-size:clamp(30px,4vw,42px);line-height:1.03;letter-spacing:-.05em;margin:0 0 8px;font-weight:650}
.console-intro .hint{max-width:640px;font-size:13px;margin:0}
@media(max-width:900px){main{grid-template-columns:1fr;padding:20px 16px 56px}#team-panel,#settings-panel,#run-tools-panel,#review-panel,#runs-panel,#policy-changes-panel,#preview-panel{grid-column:auto}header .who{display:none}.header-inner{padding:14px 16px}}
@media(max-width:680px){.header-inner{gap:10px;padding:12px 14px}.brand{font-size:16px}.header-inner .ghost.small,.header-inner a.ghost{padding:6px 8px;font-size:11.5px}}
@media(max-width:680px){
  #runs-panel table thead,#team-panel table thead{display:none}
  #runs-panel table,#runs-panel tbody,#runs-panel tr,#runs-panel td,
  #team-panel table,#team-panel tbody,#team-panel tr,#team-panel td{display:block;width:100%}
  #runs-panel tr,#team-panel tr{padding:12px 0;border-bottom:1px solid var(--line)}
  #runs-panel td,#team-panel td{border:0;padding:2px 0;font-size:13px}
  #runs-panel td.buttons,#team-panel td.buttons{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
  #runs-panel td:first-child{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-weight:650}
  #runs-panel td:first-child::before{content:'Run ';color:var(--muted);font-weight:500}
  #runs-panel td[colspan]::before{content:none!important}
  #runs-panel td:nth-child(2)::before{content:'Questions: ';color:var(--muted)}
  #runs-panel td:nth-child(3)::before{content:'Flagged: ';color:var(--muted)}
  #runs-panel td:nth-child(4)::before{content:'AI check: ';color:var(--muted)}
  #team-panel td:nth-child(1)::before{content:'User: ';color:var(--muted)}
  #team-panel td:nth-child(2)::before{content:'Name: ';color:var(--muted)}
  #team-panel td:nth-child(3)::before{content:'Role: ';color:var(--muted)}
  #team-panel td:nth-child(4)::before{content:'Status: ';color:var(--muted)}
  #team-panel td:first-child{font-weight:650}
}
</style>
</head>
<body>
<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="/">Evidence <span>Platform</span></a>
    <span class="who" id="who">Signed out</span>
    <span class="spacer"></span>
    <a class="ghost small" href="/demo" style="text-decoration:none;border:1px solid var(--line);padding:6px 10px;border-radius:9px;color:var(--ink)">Live demo</a>
    <button class="ghost small" id="signout" hidden>Sign out</button>
  </div>
</header>
<main>
  <div class="demo-banner" id="demo-banner" hidden><strong>Demo workspace.</strong> Changes are temporary. <a href="/demo?reset=1">Reset the demo</a>.</div>
  <div class="msg" id="msg"></div>
  <div class="console-intro" id="workspace-head" hidden>
    <p class="eyebrow">Security questionnaires</p>
    <h1>Your workspace</h1>
    <p class="hint">Draft from your policies, review every gap, and export only after every decision is recorded.</p>
  </div>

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
    <div id="drive-box" hidden>
      <h3>Google Drive</h3>
      <p class="meta" id="drive-state">Google Drive is not connected.</p>
      <div class="buttons">
        <button id="drive-connect" type="button">Connect Google Drive</button>
        <button id="drive-disconnect" class="ghost small" type="button" hidden>Disconnect</button>
      </div>
      <div class="row" style="margin-top:10px">
        <div><label for="drive-folder">Folder id</label><input type="text" id="drive-folder" placeholder="paste a Drive folder id"></div>
        <button id="drive-browse" class="small ghost" type="button">Browse folder</button>
      </div>
      <ul class="plain" id="drive-files"></ul>
      <p class="meta" id="drive-picked">No file chosen.</p>
      <div class="buttons">
        <button id="drive-policy" class="small" type="button" disabled>Import policies</button>
        <button id="drive-questionnaire" class="small" type="button" disabled>Open questionnaire</button>
      </div>
      <p class="meta" id="drive-result"></p>
      <p class="hint">Only the files you import leave Drive. A questionnaire opens the same
        editable question list as an upload, and nothing is answered from it directly.</p>
    </div>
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
    <p class="hint">Only an answer a named reviewer approved can be published, only an admin can do it, and the console asks you to confirm before it goes public. Unpublish removes it again.</p>
  </section>

  <section id="value-panel" hidden>
    <h2>Value report</h2>
    <div id="value-kpis"></div>
    <p class="hint" id="value-note"></p>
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
      <div><label for="qfile">Questionnaire (.xlsx .xls .docx .csv .pdf)</label><input type="file" id="qfile" accept=".xlsx,.xls,.docx,.csv,.pdf"></div>
      <button id="run-start">Preview</button>
      <button id="run-agent" class="ghost">Preview for agent</button>
    </div>
    <p class="hint">The file is parsed first, so you can fix the question list before anything is answered. The agent pipeline is plan &rarr; retrieve &rarr; draft &rarr; critique &rarr; route, using the workspace LLM config when set.</p>
    <div id="last-run" class="buttons"></div>
  </section>

  <section id="preview-panel" hidden>
    <h2>Preview and correct questions</h2>
    <p class="meta" id="preview-title"></p>
    <div id="preview-items"></div>
    <div class="buttons">
      <button id="preview-add" class="ghost small">Add a question</button>
      <button id="preview-cancel" class="ghost">Cancel</button>
      <button id="preview-run">Answer these questions</button>
    </div>
    <p class="hint">Fix wording, remove rows the parser got wrong, or add a question the file missed. Nothing is answered until you continue.</p>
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
    <p class="meta" id="review-hint">Keyboard: a = approve, r = reject, e = focus edit (first pending item).</p>
    <div id="items"></div>
    <div class="buttons"><button id="bulk-approve">Bulk approve high-confidence</button><button id="finalize">Finalize and export</button></div>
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
  var pendingPreview = null;
  var currentReviewItems = [];

  function el(id) { return document.getElementById(id); }
  function canReview() { return me && (me.role === "reviewer" || me.role === "admin"); }
  function canAdmin() { return me && me.role === "admin"; }
  function isAdmin() { return me && me.role === "admin"; }

  function arrangeSections() {
    var main = document.querySelector("main");
    if (!main) { return; }
    // Work first, settings last: a signed-in visitor should land on the run
    // panel, not on password and billing forms.
    ["login-panel", "run-panel", "preview-panel", "runs-panel", "review-panel", "pol-panel",
     "policy-changes-panel", "sme-panel", "run-tools-panel", "trust-panel",
     "connectors-panel", "account-panel", "billing-panel", "team-panel",
     "settings-panel"].forEach(function (id) {
      var node = el(id);
      if (node && node.parentNode === main) { main.appendChild(node); }
    });
  }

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
    pendingPreview = null;
    el("who").textContent = "Signed out";
    el("signout").hidden = true;
    el("demo-banner").hidden = true;
    el("workspace-head").hidden = true;
    el("login-panel").hidden = false;
    el("pass").value = "";
    ["team-panel", "account-panel", "pol-panel", "run-panel", "preview-panel", "runs-panel",
     "review-panel", "settings-panel", "connectors-panel", "policy-changes-panel", "sme-panel",
     "trust-panel", "value-panel", "run-tools-panel", "billing-panel"].forEach(function (id) {
      el(id).hidden = true;
    });
  }

  function signedIn(user) {
    me = user;
    el("who").textContent = user.name + " (" + user.role + ") - workspace " + user.workspace;
    el("signout").hidden = false;
    el("demo-banner").hidden = !user.demo;
    el("workspace-head").hidden = false;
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
    el("value-panel").hidden = false;
    loadValue();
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
      loadValue();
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
    show("Reading " + f.name + "...", "");
    api("/api/previews", { method: "POST", body: fd }).then(function (res) {
      showPreview(res, agent);
      clearMsg();
    }).catch(showErr);
  }

  function showPreview(res, agent) {
    // A local upload and a Drive import open the same editable question list, so
    // a reviewer corrects questions before anything is answered.
    pendingPreview = { id: res.preview_id, agent: agent, name: res.filename };
    var title = res.filename + " - " + res.questions.length + " question(s) found in " +
                res.format + ". Check them before answering.";
    if (res.warnings && res.warnings.length) { title += " " + res.warnings.join(" "); }
    el("preview-title").textContent = title;
    var box = el("preview-items");
    box.textContent = "";
    res.questions.forEach(function (q) { box.appendChild(previewRow(q)); });
    el("preview-panel").hidden = false;
    el("preview-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function previewRow(q) {
    var row = document.createElement("div");
    row.className = "item preview-item";
    var ta = document.createElement("textarea");
    ta.value = q;
    ta.setAttribute("aria-label", "Question text");
    row.appendChild(ta);
    var remove = document.createElement("button");
    remove.type = "button";
    remove.className = "small danger";
    remove.textContent = "Remove";
    remove.onclick = function () { row.remove(); };
    row.appendChild(remove);
    return row;
  }

  function addPreviewQuestion() {
    var box = el("preview-items");
    box.appendChild(previewRow(""));
    var tas = box.querySelectorAll("textarea");
    if (tas.length) { tas[tas.length - 1].focus(); }
  }

  function cancelPreview() {
    var p = pendingPreview;
    pendingPreview = null;
    el("preview-panel").hidden = true;
    el("qfile").value = "";
    clearMsg();
    if (p) { api("/api/previews/" + p.id, { method: "DELETE" }).catch(function () {}); }
  }

  function answerPreview() {
    if (!pendingPreview) { return; }
    var qs = [];
    el("preview-items").querySelectorAll("textarea").forEach(function (ta) {
      var v = ta.value.replace(/\s+/g, " ").trim();
      if (v) { qs.push(v); }
    });
    if (!qs.length) { return show("Keep at least one question.", "warn"); }
    var endpoint = pendingPreview.agent ? "/api/agent/questionnaires" : "/api/questionnaires";
    show("Answering " + qs.length + " corrected question(s)...", "");
    api(endpoint, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preview_id: pendingPreview.id, questions: qs }) }).then(function (res) {
        pendingPreview = null;
        el("preview-panel").hidden = true;
        el("qfile").value = "";
        runResult(res);
        return load();
      }).catch(showErr);
  }

  function runResult(res) {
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
      var ext = (res.download || "").split(".").pop() || "xlsx";
      dl.onclick = function () { download(res.download, "answers-" + res.run_id.slice(0, 8) + "." + ext); };
      box.appendChild(dl);
      if (res.note) {
        var n = document.createElement("div");
        n.className = "note"; n.textContent = res.note;
        box.appendChild(n);
      }
      if (res.needs_review) {
        var rv = document.createElement("button");
        rv.textContent = "Review flagged answers";
        rv.className = "small";
        rv.onclick = function () { openRun(res.run_id); };
        box.appendChild(rv);
      }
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
                       " - status: " + it.status + (it.reviewer ? " by " + it.reviewer : "") +
                       (it.published ? " - on the public trust page" : "");
    box.appendChild(meta);
    if (it.cited_passage) {
      var cite = document.createElement("blockquote");
      cite.className = "cite";
      cite.textContent = it.cited_passage;
      if (it.cited_source) {
        var citeSrc = document.createElement("span");
        citeSrc.className = "cite-src";
        citeSrc.textContent = " — " + it.cited_source;
        cite.appendChild(citeSrc);
      }
      box.appendChild(cite);
    }
    if (it.agent) {
      var agentMeta = document.createElement("div");
      agentMeta.className = "meta";
      agentMeta.textContent = "Agent route: " + (it.automation || "review") +
                             " - " + (it.agent.reason || "no reason recorded");
      box.appendChild(agentMeta);
    }
    // Publishing is its own decision: it stays available after a run is
    // finalized (that is when a reviewer publishes), and it is admin-only.
    if (canAdmin()) {
      var pubActs = document.createElement("div");
      pubActs.className = "buttons";
      var pub = document.createElement("button");
      pub.className = "small ghost";
      pub.textContent = it.published ? "Unpublish from trust center" : "Publish to trust center";
      pub.onclick = function () { publishAnswer(it); };
      pubActs.appendChild(pub);
      box.appendChild(pubActs);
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
      var bulkBtn = el("bulk-approve");
      if (bulkBtn) { bulkBtn.hidden = !!data.finalized || !canReview(); }
      var box = el("items");
      box.textContent = "";
      if (!data.items.length) {
        var p = document.createElement("p");
        p.className = "hint";
        p.textContent = "Nothing flagged for review.";
        box.appendChild(p);
      }
      currentReviewItems = data.items || [];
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

  function publishAnswer(it) {
    var action = it.published ? "unpublish" : "publish";
    var ask = it.published
      ? "Remove this answer from the public trust center?"
      : "Publish this approved answer to the public trust center? Anyone with the trust link can read it.";
    if (!window.confirm(ask)) { return; }
    api("/api/trust/" + encodeURIComponent(me.workspace) + "/" + action, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ review_id: it.review_id, confirm: action })
    }).then(function () {
      show(action === "publish" ? "Published to the trust center." : "Removed from the trust center.", "ok");
      if (currentRun) { openRun(currentRun); }
      return loadTrust();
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

  var driveStatus = null;
  var driveFile = null;

  function loadDrive() {
    // Hidden while the OAuth app is not configured, like the other optional
    // integrations, so the console keeps working without Drive.
    var box = el("drive-box");
    if (!box) { return; }
    api("/api/connectors").then(function (d) {
      var c = (d.connectors || []).filter(function (x) { return x.id === "google_drive"; })[0];
      box.hidden = !(c && c.configured);
      if (box.hidden) { return null; }
      return refreshDrive();
    }).catch(function () { box.hidden = true; });
  }

  function refreshDrive() {
    return api("/api/connectors/google/status").then(function (s) {
      driveStatus = s;
      el("drive-state").textContent = s.connected
        ? "Connected as " + (s.account || "an account") + "."
        : "Not connected. Imports and exports stay in this workspace until you connect.";
      el("drive-connect").hidden = !!s.connected;
      el("drive-disconnect").hidden = !s.connected;
      el("drive-folder").disabled = !s.connected;
      el("drive-browse").disabled = !s.connected;
      if (!s.connected) { pickDriveFile(null); }
    }).catch(showErr);
  }

  function connectDrive() {
    if (!driveStatus || !driveStatus.auth_url) {
      return show("Google Drive is not configured yet.", "warn");
    }
    window.location.href = driveStatus.auth_url;
  }

  function driveReturn() {
    // The consent screen comes back here with ?code=, which is exchanged on the
    // server; the code is not kept in the address bar or in the page.
    var qs = new URLSearchParams(window.location.search);
    var code = (qs.get("code") || "").trim();
    var error = (qs.get("error") || "").trim();
    if (!code && !error) { return null; }
    try { history.replaceState({}, "", window.location.pathname); } catch (e) { /* ignore */ }
    if (error) { return show("Google Drive was not connected: " + error, "warn"); }
    if (!driveStatus) { return show("Google Drive is not configured here.", "warn"); }
    return api("/api/connectors/google/connect", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code, redirect: driveStatus.redirect }) })
      .then(function () { show("Google Drive connected.", "ok"); return refreshDrive(); })
      .catch(showErr);
  }

  function disconnectDrive() {
    api("/api/connectors/google", { method: "DELETE" }).then(function () {
      show("Google Drive disconnected.", "ok");
      el("drive-files").textContent = "";
      el("drive-folder").value = "";
      pickDriveFile(null);
      return refreshDrive();
    }).catch(showErr);
  }

  function browseDrive() {
    var folder = (el("drive-folder").value || "").trim();
    if (!folder) { return show("Paste a Google Drive folder id first.", "warn"); }
    show("Listing the Drive folder...", "");
    api("/api/connectors/google/files?folder_id=" + encodeURIComponent(folder)).then(function (d) {
      var ul = el("drive-files");
      ul.textContent = "";
      if (!(d.files || []).length) {
        var empty = document.createElement("li");
        empty.textContent = "No files in this folder.";
        ul.appendChild(empty);
        clearMsg();
        return;
      }
      d.files.forEach(function (f) {
        var li = document.createElement("li");
        var b = document.createElement("button");
        b.type = "button";
        b.className = "small ghost";
        b.textContent = f.name + "  (" + (f.mime || "file") + ")";
        b.onclick = function () { pickDriveFile(f); clearMsg(); };
        li.appendChild(b);
        ul.appendChild(li);
      });
      clearMsg();
    }).catch(showErr);
  }

  function pickDriveFile(f) {
    driveFile = f || null;
    el("drive-picked").textContent = driveFile
      ? "Chosen: " + driveFile.name
      : "No file chosen.";
    el("drive-policy").disabled = !driveFile;
    el("drive-questionnaire").disabled = !driveFile;
  }

  function importDrive(kind) {
    if (!driveFile) { return show("Choose a Drive file first.", "warn"); }
    show("Importing from Google Drive...", "");
    api("/api/connectors/import", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ connector: "google_drive",
                             params: { file_id: driveFile.id, kind: kind } }) })
      .then(function (res) {
        el("drive-result").textContent = "";
        if (kind === "policy") {
          var saved = (res.saved || []).join(", ") || "no files";
          el("drive-result").textContent = "Saved " + saved + ".";
          show("Saved " + saved + ".", "ok");
          return load();
        }
        showPreview(res, false);
        show("Check the questions before anything is answered.", "ok");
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

   function loadValue() {
     api("/api/value-report").then(function (d) {
       var ks = [["Runs", d.runs], ["Questions", d.questions], ["Auto-answered", d.auto_answered],
                 ["Reviewed", d.reviewed], ["Finalized runs", d.finalized_runs],
                 ["Est. hours saved", d.estimated_hours_saved]];
       el("value-kpis").innerHTML = ks.map(function (k) {
         return "<div style=\"display:inline-block;margin:8px 14px 8px 0;padding:10px 14px;border:1px solid var(--line);border-radius:6px;min-width:90px\"><span style=\"display:block;font-size:12px;color:#666\">" + k[0] + "</span><b style=\"font-size:20px\">" + k[1] + "</b></div>";
       }).join("");
       el("value-note").textContent = d.estimate_note;
     }).catch(function () {});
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
    el("preview-add").addEventListener("click", addPreviewQuestion);
    el("preview-cancel").addEventListener("click", cancelPreview);
    el("preview-run").addEventListener("click", answerPreview);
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
    if (el("drive-connect")) { el("drive-connect").addEventListener("click", connectDrive); }
    if (el("drive-disconnect")) { el("drive-disconnect").addEventListener("click", disconnectDrive); }
    if (el("drive-browse")) { el("drive-browse").addEventListener("click", browseDrive); }
    if (el("drive-policy")) {
      el("drive-policy").addEventListener("click", function () { importDrive("policy"); });
    }
    if (el("drive-questionnaire")) {
      el("drive-questionnaire").addEventListener("click", function () { importDrive("questionnaire"); });
    }
    el("sme-load").addEventListener("click", loadSme);
    el("sme-save").addEventListener("click", saveSme);
    el("snap-load").addEventListener("click", loadSnapshot);
    el("diff-run").addEventListener("click", runDiff);
    el("finalize").addEventListener("click", function () {
      if (currentRun) { finalizeRun(currentRun); }
    });
    el("bulk-approve").addEventListener("click", function () {
      if (!currentRun || !canReview()) { return; }
      api("/api/runs/" + currentRun + "/review/bulk-approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ min_confidence: 0.8 })
      }).then(function (res) {
        show("Bulk approved " + res.approved_count + " item(s)" +
             (res.skipped ? " (" + res.skipped + " below threshold skipped)." : "."), "ok");
        return load();
      }).catch(showErr);
    });
    document.addEventListener("keydown", function (ev) {
      if (!currentRun || currentFinalized || !canReview()) { return; }
      var tag = (ev.target && ev.target.tagName) ? ev.target.tagName.toLowerCase() : "";
      if (tag === "input" || tag === "textarea" || tag === "select") { return; }
      if (ev.metaKey || ev.ctrlKey || ev.altKey) { return; }
      var firstPending = null;
      for (var i = 0; i < currentReviewItems.length; i++) {
        if (currentReviewItems[i].status === "pending") { firstPending = currentReviewItems[i]; break; }
      }
      if (!firstPending) { return; }
      if (ev.key === "a") {
        ev.preventDefault();
        decide(firstPending.review_id, "approve", null);
      } else if (ev.key === "r") {
        ev.preventDefault();
        decide(firstPending.review_id, "reject", null);
      } else if (ev.key === "e") {
        ev.preventDefault();
        var ta = document.querySelector("#items textarea");
        if (ta) { ta.focus(); }
      }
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

  arrangeSections();
  wire();
  try { localStorage.removeItem("ep_token"); } catch (e) { /* ignore */ }
      api("/api/me").then(function (res) {
    if (!res.user) { signedOut(); return null; }
    signedIn(res.user);
    var params = new URLSearchParams(window.location.search || "");
    var runParam = params.get("run");
    return load().then(function () { return loadDrive(); }).then(driveReturn).then(function () {
      if (runParam) { try { openRun(runParam); } catch (e) {} }
    });
  }).catch(function () { signedOut(); });
}());
"""


_LEGAL_CSS = """<style>
:root{--ink:#0a0a0a;--muted:#6e6e73;--line:#e5e5ea;--bg:#fff;--paper:#f5f5f7;--blue:#0066cc}
*{box-sizing:border-box}
body{margin:0;font:16px/1.6 -apple-system,BlinkMacSystemFont,"SF Pro Text","SF Pro Display","Helvetica Neue",Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg);-webkit-font-smoothing:antialiased}
main{max-width:760px;margin:0 auto;padding:72px 24px 96px}
h1{font-size:clamp(34px,5vw,48px);line-height:1.05;letter-spacing:-.04em;margin:0 0 12px}
.sub{color:var(--muted);font-size:14px;margin:0 0 40px}
h2{font-size:18px;letter-spacing:-.02em;margin:40px 0 10px}
p,li{color:#1d1d1f}
ul{padding-left:20px}
a{color:var(--blue)}
footer{max-width:760px;margin:0 auto;padding:36px 24px 48px;color:var(--muted);font-size:13px;border-top:1px solid var(--line)}
@media(max-width:680px){main,footer{padding-left:18px;padding-right:18px}}
</style>"""


def _legal_page(title, body):
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s - Exhibit</title>\n%s\n</head><body>\n"
            "<main>\n<h1>%s</h1>\n<p class=\"sub\">Last updated: 6 December 2026. Contact: "
            "<a href=\"mailto:rickbusiness52@gmail.com\">rickbusiness52@gmail.com</a>.</p>\n%s\n"
            "</main>\n<footer>Exhibit - answers cited from your policies, approved by a named human. "
            "Not a certification or an audit opinion. <a href=\"/\">Home</a> &middot; "
            "<a href=\"/privacy\">Privacy</a> &middot; <a href=\"/terms\">Terms</a> &middot; "
            "<a href=\"mailto:rickbusiness52@gmail.com\">Contact</a>.</footer>\n"
            "</body></html>\n") % (title, _LEGAL_CSS, title, body)


def privacy():
    body = """
<p>Exhibit ("we", "us") helps teams answer security questionnaires from their own
policy documents, with every draft citing the source sentence. This policy
describes what we collect and how we handle it.</p>

<h2>What we collect</h2>
<ul>
  <li><strong>Account data:</strong> workspace name, username, display name, password
    hash, role, and multi-factor authentication secret if you enroll.</li>
  <li><strong>Content you upload:</strong> policy documents, questionnaires, and the
    answers, citations, and review decisions produced from them.</li>
  <li><strong>Usage and audit data:</strong> run history, review decisions, timestamps,
    IP address and user agent for sign-in and security events.</li>
  <li><strong>Billing data (if you ever enable paid plans):</strong> handled by Stripe;
    we store only the plan, status, and usage counters, never card details.</li>
  <li><strong>Optional connectors:</strong> if you connect Google Drive, we store the
    OAuth tokens needed to read the folders you choose and import only the files you
    select.</li>
</ul>

<h2>How we use it</h2>
<p>We use your data to provide, secure, and improve the service: parsing documents,
drafting and routing answers, recording review decisions, enforcing plan limits, and
producing exports. We do not sell your data. We do not use your documents to train
models for other customers.</p>

<h2>AI and third parties</h2>
<p>Drafting runs on the LLM provider configured for your workspace (a hosted provider,
a local endpoint you point us at, or our default). Documents and questions are sent
to that provider to generate drafts. If you connect Google Drive or Stripe, data flows
to those services under their own terms.</p>

<h2>Storage and security</h2>
<p>Data is stored on the server hosting your workspace, transmitted over HTTPS, and
accessed only by authenticated members of your workspace according to their role.
Passwords are stored as salted hashes. Sessions use HttpOnly cookies. We cannot
guarantee absolute security; please report vulnerabilities to the contact above.</p>

<h2>Retention and deletion</h2>
<p>You can delete your workspace and its data at any time from the console. Audit logs
may be retained for a reasonable period for security and compliance. Backups, where
configured, follow the same retention.</p>

<h2>Children</h2>
<p>Exhibit is a business tool and is not intended for children under 16. We do not
knowingly collect data from children.</p>

<h2>Changes</h2>
<p>We may update this policy and will change the "Last updated" date. Continued use
after a change means you accept the new policy.</p>

<h2>Contact</h2>
<p>Questions about privacy: <a href="mailto:rickbusiness52@gmail.com">rickbusiness52@gmail.com</a>.</p>
"""
    return _legal_page("Privacy policy", body)


def terms():
    body = """
<p>These terms govern your use of Exhibit. By creating a workspace or using the
service you agree to them. If you do not agree, do not use the service.</p>

<h2>The service</h2>
<p>Exhibit helps you draft answers to security questionnaires from your own policy
documents, with each draft citing the source sentence, and routes unsupported
answers to a named human reviewer before export. It is a drafting and review tool,
not a certification, audit opinion, or legal advice.</p>

<h2>Your account and data</h2>
<p>You are responsible for your workspace, its users, and the documents you upload.
You must have the right to upload and process those documents. You own your data;
we process it only to provide the service.</p>

<h2>Acceptable use</h2>
<ul>
  <li>Do not upload documents you do not have rights to.</li>
  <li>Do not attempt to bypass review, auto-send answers, or misrepresent drafts as
    certified or audited.</li>
  <li>Do not attempt to access other workspaces or probe the service for
    vulnerabilities beyond responsible disclosure.</li>
  <li>Do not use the service for unlawful purposes.</li>
</ul>

<h2>No certification claims</h2>
<p>Nothing exported from Exhibit is a certification, attestation, or audit opinion.
Final responsibility for every submitted answer rests with you and your named
reviewers. Plan limits and review gates are enforced on the server and cannot be
bypassed by a plan.</p>

<h2>Availability</h2>
<p>The service is provided "as is" and "as available". We may change, suspend, or
discontinue features. Free and trial tiers may be rate-limited or reset. We are
not liable for indirect, incidental, or consequential damages.</p>

<h2>Termination</h2>
<p>You may stop using the service at any time. We may suspend or terminate access for
violations of these terms or for security reasons. On termination your data may be
deleted according to our retention policy.</p>

<h2>Changes</h2>
<p>We may update these terms and will change the "Last updated" date. Continued use
after a change means you accept the new terms.</p>

<h2>Contact</h2>
<p>Questions about these terms: <a href="mailto:rickbusiness52@gmail.com">rickbusiness52@gmail.com</a>.</p>
"""
    return _legal_page("Terms of service", body)
