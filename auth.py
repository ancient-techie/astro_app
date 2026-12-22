"""Sign-in by emailed code - no passwords, no Google.

Someone types their email, the site emails a 6-digit code, they type it back,
and they are signed in for 30 days. The account is created on the first
sign-in. Codes are sent from a Gmail account through its SMTP server with an
app password (GMAIL_ADDRESS, GMAIL_APP_PASSWORD): no domain of our own is
needed, and a free Gmail account sends about 500 a day.

Limits, all counted in the database so they hold across Vercel instances:
a code lives 10 minutes and allows 5 wrong guesses; one email may ask for a
new code once a minute and 3 times in 15 minutes; and the whole site sends at
most 60 codes an hour, which keeps a flood of requests from using up the
Gmail account's daily allowance.

ADMIN_EMAIL (or, if it is unset, GMAIL_ADDRESS) signs in as the admin too, so
the admin panel needs no password of its own.
"""
import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr
from functools import wraps

from flask import Blueprint, current_app, redirect, render_template_string, request, session, url_for

import db as storage

bp = Blueprint("auth", __name__)
log = logging.getLogger(__name__)

CODE_MINUTES = 10
MAX_GUESSES = 5
RESEND_SECONDS = 30
PER_EMAIL_15MIN = 3
SITE_PER_HOUR = 60
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
SITE_NAME = "Vedic Birth Chart"


def _mail_from():
    return os.environ.get("GMAIL_ADDRESS", "").strip()


def _admin_email():
    return (os.environ.get("ADMIN_EMAIL") or _mail_from()).strip().lower()


def mail_ready():
    return bool(_mail_from() and os.environ.get("GMAIL_APP_PASSWORD", "").strip())


def _hash(email, code):
    key = current_app.secret_key.encode()
    return hmac.new(key, f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _send(email, code):
    """Email the code, in English and Tamil. Raises if Gmail refuses."""
    msg = EmailMessage()
    msg["Subject"] = f"{code} is your sign-in code / உங்கள் உள்நுழைவுக் குறியீடு"
    msg["From"] = formataddr((SITE_NAME, _mail_from()))
    msg["To"] = email
    msg.set_content(
        f"Your sign-in code for {SITE_NAME} is {code}\n"
        f"It works for {CODE_MINUTES} minutes. If you did not ask for it, ignore this email.\n\n"
        f"{SITE_NAME} உள்நுழைவுக் குறியீடு: {code}\n"
        f"இது {CODE_MINUTES} நிமிடங்கள் செல்லும். நீங்கள் கேட்கவில்லை என்றால் இந்த மின்னஞ்சலைப் புறக்கணிக்கவும்.\n"
    )
    password = "".join(os.environ["GMAIL_APP_PASSWORD"].split())   # any space, also a pasted no-break one
    sender = _mail_from()
    # Shape only, never the values: enough to tell a mistyped setting apart.
    shape = (f"sender @{sender.rpartition('@')[2] or '?'}, password {len(password)} chars, "
             f"letters only: {password.isascii() and password.isalpha()}")
    # Port 465 (TLS from the start) first, then 587 (STARTTLS): some hosts'
    # networks drop one of the two. A refused login is final - the other port
    # would refuse it too.
    last = None
    for port in (465, 587):
        stage, replies = "connect", []
        try:
            if port == 465:
                smtp = smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=15)
            else:
                smtp = smtplib.SMTP("smtp.gmail.com", 587, timeout=15)
            # What Gmail said, for the log (it never echoes the password).
            _get = smtp.getreply
            def _recording(_get=_get, replies=replies):
                code, text = _get()
                replies.append(f"{code} {text[:120].decode('ascii', 'replace')}")
                return code, text
            smtp.getreply = _recording
            with smtp:
                if port == 587:
                    stage = "starttls"
                    smtp.ehlo()
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                stage = "login"
                smtp.login(sender, password)
                stage = "send"
                smtp.send_message(msg)
            return
        except smtplib.SMTPAuthenticationError as exc:
            log.warning("gmail port %s: login refused (%s) | %s", port, exc.smtp_code, shape)
            raise
        except Exception as exc:   # noqa: BLE001 - try the other port
            log.warning("gmail port %s failed at %s: %s %s | gmail said: %s | %s", port, stage,
                        type(exc).__name__, str(exc)[:200], " / ".join(replies[-3:]) or "nothing", shape)
            last = exc
    raise last


def current_user_email():
    return session.get("user_email")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def _safe_next(value):
    value = value or ""
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/account"
    return value


def _page(step, error=None, **kw):
    return render_template_string(LOGIN_TEMPLATE, step=step, error=error, email=kw.get("email", ""),
                                  next=kw.get("next", "/account"), dev=kw.get("dev", False))


@bp.route("/login", methods=["GET", "POST"])
def login():
    nxt = _safe_next(request.values.get("next"))
    if request.method == "GET":
        if session.get("user_id"):
            return redirect(nxt)
        return _page("email", next=nxt)

    email = request.form.get("email", "").strip().lower()
    if not EMAIL_RE.match(email):
        return _page("email", "au.err_email", email=email, next=nxt), 400
    in_production = bool(os.environ.get("VERCEL"))
    if in_production and not mail_ready():
        return _page("email", "au.err_mail", email=email, next=nxt), 503

    now = datetime.utcnow()
    with storage.SessionLocal() as s:
        recent = s.query(storage.LoginCode).filter(storage.LoginCode.email == email,
                                                   storage.LoginCode.created_at > now - timedelta(minutes=15))
        if recent.filter(storage.LoginCode.created_at > now - timedelta(seconds=RESEND_SECONDS)).count():
            return _page("code", "au.err_wait", email=email, next=nxt), 429
        if recent.count() >= PER_EMAIL_15MIN:
            return _page("email", "au.err_many", email=email, next=nxt), 429
        if s.query(storage.LoginCode).filter(storage.LoginCode.created_at > now - timedelta(hours=1)).count() >= SITE_PER_HOUR:
            return _page("email", "au.err_busy", email=email, next=nxt), 429

        code = f"{secrets.randbelow(1_000_000):06d}"
        if mail_ready():
            try:
                _send(email, code)
            except Exception as exc:   # noqa: BLE001 - Gmail refused or timed out
                log.warning("sign-in email to a user failed: %s", type(exc).__name__)
                return _page("email", "au.err_send", email=email, next=nxt), 502
            dev = False
        else:   # a local run with no Gmail set: the code goes to the console
            print(f"[dev] sign-in code for {email}: {code}")
            dev = True
        # Older codes for this email stop working once a new one is sent.
        s.query(storage.LoginCode).filter(storage.LoginCode.email == email, storage.LoginCode.used.is_(False)) \
            .update({"used": True})
        s.add(storage.LoginCode(email=email, code_hash=_hash(email, code), created_at=now,
                                expires_at=now + timedelta(minutes=CODE_MINUTES)))
        # Codes older than a day are of no use to anyone.
        s.query(storage.LoginCode).filter(storage.LoginCode.created_at < now - timedelta(days=1)).delete()
        s.commit()
    session["login_email"] = email
    return _page("code", email=email, next=nxt, dev=dev)


@bp.route("/login/code", methods=["POST"])
def verify():
    nxt = _safe_next(request.form.get("next"))
    email = session.get("login_email", "")
    code = re.sub(r"\D", "", request.form.get("code", ""))
    if not email:
        return redirect(url_for("auth.login", next=nxt))
    now = datetime.utcnow()
    with storage.SessionLocal() as s:
        row = (s.query(storage.LoginCode)
               .filter(storage.LoginCode.email == email, storage.LoginCode.used.is_(False))
               .order_by(storage.LoginCode.created_at.desc()).first())
        if not row or row.expires_at < now or row.attempts >= MAX_GUESSES:
            return _page("code", "au.err_expired", email=email, next=nxt), 400
        if len(code) != 6 or not hmac.compare_digest(row.code_hash, _hash(email, code)):
            row.attempts += 1
            s.commit()
            return _page("code", "au.err_code", email=email, next=nxt), 400
        row.used = True
        user = s.query(storage.User).filter(storage.User.email == email).first()
        if not user:
            user = storage.User(email=email)
            s.add(user)
        user.last_login_at = now
        s.commit()
        uid = user.id
    session.clear()   # a fresh session on sign-in, so nothing from before carries over
    session.permanent = True
    session["user_id"], session["user_email"] = uid, email
    if _admin_email() and email == _admin_email():
        session["is_admin"] = True
    return redirect(nxt)


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect("/")


@bp.route("/account")
@login_required
def account():
    return render_template_string(ACCOUNT_TEMPLATE, email=session.get("user_email", ""),
                                  is_admin=bool(session.get("is_admin")))


_HEAD = """<!DOCTYPE html>
<html lang="en" data-lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title data-i18n="au.page_title">Sign in - Vedic Birth Chart</title>
{{ lang_boot | safe }}
{{ theme_boot | safe }}
<script src="/i18n.js"></script>
<style>
  :root { --bg: #0b0d17; --surface: #151829; --border: #282d4c; --text: #f3f2fa; --muted: #9a9db8; --primary: #7c6bf2; --danger: #ff6b81; --ok: #7ee2a8; }
  html[data-theme="light"] { --bg: #eef0f7; --surface: #ffffff; --border: #ccd1e4; --text: #1b1d2b; --muted: #5b5f78; --primary: #5341d8; --danger: #c4293f; --ok: #1e7b46; }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 16px;
         background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans Tamil", sans-serif; }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 28px;
          width: 100%; max-width: 380px; display: flex; flex-direction: column; gap: 14px; }
  h1 { margin: 0; font-size: 1.3rem; }
  p { margin: 0; line-height: 1.5; }
  .muted { color: var(--muted); font-size: .9rem; }
  label { font-size: .85rem; color: var(--muted); }
  input { width: 100%; margin-top: 4px; padding: 12px; border-radius: 10px; border: 1px solid var(--border);
          background: var(--bg); color: var(--text); font-size: 1.05rem; }
  input.code { letter-spacing: .4em; text-align: center; font-size: 1.4rem; font-variant-numeric: tabular-nums; }
  button, .btn { padding: 12px; border-radius: 10px; border: none; background: var(--primary); color: #fff;
                 font-weight: 600; cursor: pointer; font-size: 1rem; text-align: center; text-decoration: none; }
  .link { background: none; color: var(--primary); padding: 4px 0; font-weight: 500; }
  .error { color: var(--danger); font-size: .9rem; }
  .ok { color: var(--ok); font-size: .9rem; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .lang-row { display: flex; justify-content: center; }
{{ lang_switch_css | safe }}{{ theme_switch_css | safe }}
</style>
</head>
<body>
<div class="card">
  <div class="lang-row">{{ theme_switch | safe }} {{ lang_switch | safe }}</div>
"""

LOGIN_TEMPLATE = _HEAD + """
  <h1 data-i18n="{{ 'au.code_title' if step == 'code' else 'au.title' }}">{{ t('au.code_title' if step == 'code' else 'au.title') }}</h1>
  {% if error %}<p class="error" data-i18n="{{ error }}">{{ t(error) }}</p>{% endif %}
  {% if step == 'email' %}
  <p class="muted" data-i18n="au.intro">{{ t('au.intro') }}</p>
  <form method="POST" action="{{ url_for('auth.login') }}" style="display:flex;flex-direction:column;gap:14px">
    <div>
      <label for="email" data-i18n="au.email_label">{{ t('au.email_label') }}</label>
      <input type="email" id="email" name="email" value="{{ email }}" autocomplete="email" inputmode="email" autofocus required>
    </div>
    <input type="hidden" name="next" value="{{ next }}">
    <button type="submit" data-i18n="au.send">{{ t('au.send') }}</button>
  </form>
  <p class="muted" data-i18n="au.privacy">{{ t('au.privacy') }}</p>
  {% else %}
  <p class="ok" id="sentTo" data-email="{{ email }}">{{ t('au.code_sent', email=email) }}</p>
  {% if dev %}<p class="muted" data-i18n="au.dev_code">{{ t('au.dev_code') }}</p>{% endif %}
  <form method="POST" action="{{ url_for('auth.verify') }}" style="display:flex;flex-direction:column;gap:14px">
    <div>
      <label for="code" data-i18n="au.code_label">{{ t('au.code_label') }}</label>
      <input class="code" type="text" id="code" name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{6,7}" maxlength="7" autofocus required>
    </div>
    <input type="hidden" name="next" value="{{ next }}">
    <button type="submit" data-i18n="au.verify">{{ t('au.verify') }}</button>
  </form>
  <div class="row">
    <form method="POST" action="{{ url_for('auth.login') }}">
      <input type="hidden" name="email" value="{{ email }}"><input type="hidden" name="next" value="{{ next }}">
      <button class="link" type="submit" data-i18n="au.resend">{{ t('au.resend') }}</button>
    </form>
    <a class="link btn" href="{{ url_for('auth.login', next=next) }}" data-i18n="au.other_email">{{ t('au.other_email') }}</a>
  </div>
  <script>
    (function () {
      var el = document.getElementById("sentTo");
      function fill() { el.textContent = I18N.t("au.code_sent", { email: el.getAttribute("data-email") }); }
      fill(); I18N.onChange(fill);
    })();
  </script>
  {% endif %}
  <a class="link btn" href="/" data-i18n="au.home">{{ t('au.home') }}</a>
</div>
</body>
</html>
"""

ACCOUNT_TEMPLATE = _HEAD.replace('data-i18n="au.page_title">Sign in', 'data-i18n="au.account">My account') + """
  <h1 data-i18n="au.account">{{ t('au.account') }}</h1>
  <p id="who" data-email="{{ email }}">{{ t('au.signed_in_as', email=email) }}</p>
  {% if is_admin %}<a class="btn" href="/admin" data-i18n="nav.admin">{{ t('nav.admin') }}</a>{% endif %}
  <form method="POST" action="{{ url_for('auth.logout') }}" style="display:flex;flex-direction:column">
    <button type="submit" data-i18n="au.sign_out">{{ t('au.sign_out') }}</button>
  </form>
  <a class="link btn" href="/" data-i18n="au.home">{{ t('au.home') }}</a>
  <script>
    (function () {
      var el = document.getElementById("who");
      function fill() { el.textContent = I18N.t("au.signed_in_as", { email: el.getAttribute("data-email") }); }
      fill(); I18N.onChange(fill);
    })();
  </script>
</div>
</body>
</html>
"""
