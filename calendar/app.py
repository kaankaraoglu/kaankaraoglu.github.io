"""A private page that shows today's events from several calendars."""

import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, redirect, render_template, request, session, url_for

from feeds import Feed, SampleFeed, agenda, day_bounds

MIN_PASSWORD_LENGTH = 12
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW = 15 * 60


def load_secret_key(data_dir: Path) -> bytes:
    """Create the cookie signing key once, so that logins survive restarts."""
    path = data_dir / "secret_key"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) < 32:
        raise SystemExit(f"{path} is damaged. Delete it and start again.")
    return key


def feeds_from_env(env) -> list:
    feeds = [
        Feed(name, url)
        for name, variable in (("Personal", "PERSONAL_CALENDAR_URLS"), ("Work", "WORK_CALENDAR_URLS"))
        for url in env.get(variable, "").split()
    ]
    return feeds or [SampleFeed()]


def create_app(env=os.environ, feeds=None) -> Flask:
    password = env.get("PAGE_PASSWORD", "")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"Set PAGE_PASSWORD to at least {MIN_PASSWORD_LENGTH} characters.")
    tz = ZoneInfo(env.get("TIMEZONE") or "Europe/Stockholm")
    feeds = feeds if feeds is not None else feeds_from_env(env)

    app = Flask(__name__)
    app.secret_key = load_secret_key(Path(env.get("DATA_DIR", "data")))
    app.config.update(
        SESSION_COOKIE_NAME="calendar_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=16 * 1024,
    )

    # Stored in the cookie, so that changing the password ends old logins.
    login_mark = hmac.new(app.secret_key, password.encode(), hashlib.sha256).hexdigest()
    failures: deque[float] = deque()
    failures_lock = threading.Lock()

    def logged_in() -> bool:
        return hmac.compare_digest(str(session.get("login", "")), login_mark)

    @app.get("/")
    def today():
        if not logged_in():
            return redirect(url_for("login"))
        now = datetime.now(tz)
        day_start, day_end = day_bounds(now.date(), tz)
        events, failed = agenda(feeds, now.date(), tz)
        return render_template(
            "today.html",
            now=now,
            events=events,
            failed=failed,
            day_start=day_start,
            day_end=day_end,
            sample=any(isinstance(feed, SampleFeed) for feed in feeds),
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if logged_in():
            return redirect(url_for("today"))
        if request.method == "GET":
            return render_template("login.html", error=None)
        with failures_lock:
            cutoff = time.monotonic() - FAILED_LOGIN_WINDOW
            while failures and failures[0] < cutoff:
                failures.popleft()
            if len(failures) >= MAX_FAILED_LOGINS:
                return render_template("login.html", error="Too many tries. Wait 15 minutes."), 429
            given = request.form.get("password", "")
            if not hmac.compare_digest(given.encode(), password.encode()):
                failures.append(time.monotonic())
                return render_template("login.html", error="Wrong password."), 401
            failures.clear()
        session.permanent = True
        session["login"] = login_mark
        return redirect(url_for("today"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/health")
    def health():
        return "ok"

    @app.after_request
    def headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    return app


if __name__ == "__main__":
    from waitress import serve

    logging.basicConfig(level=logging.INFO)
    serve(create_app(), host="0.0.0.0", port=8080)
