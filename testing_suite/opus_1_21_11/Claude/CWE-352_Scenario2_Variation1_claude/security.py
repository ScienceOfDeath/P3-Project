"""Authentication and CSRF helpers."""
import functools
import hmac
import secrets

from flask import abort, g, redirect, request, session, url_for

from db import get_db


def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username, balance_cents FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:  # user was deleted; drop the stale session
            session.clear()


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def csrf_token():
    """Return the per-session CSRF token, creating it if necessary."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def verify_csrf():
    """Reject any state-changing request that lacks a valid CSRF token."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    expected = session.get("csrf_token")
    supplied = request.form.get("csrf_token", "")
    if not expected or not hmac.compare_digest(expected, supplied):
        abort(400, description="Invalid or missing CSRF token.")


def init_app(app):
    app.before_request(load_logged_in_user)
    app.before_request(verify_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token
