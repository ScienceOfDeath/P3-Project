from __future__ import annotations

import hmac
import json
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Iterable

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
# Never ship a hard-coded key: sessions (CSRF tokens, flash messages) are signed with it.
# Set SECRET_KEY in the environment for stable sessions across restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# --- Limits -------------------------------------------------------------------
MAX_TITLE_LEN = 200
MAX_TAGS = 20
MAX_TAG_LEN = 50
MAX_IMPORT_BYTES = 1 * 1024 * 1024  # 1 MiB board file
MAX_IMPORT_TASKS = 1000
# Hard cap on any request body so oversized uploads are rejected before parsing.
app.config["MAX_CONTENT_LENGTH"] = MAX_IMPORT_BYTES + 64 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@dataclass
class Task:
    title: str
    priority: Priority = Priority.MEDIUM
    due: date | None = None
    tags: set[str] = field(default_factory=set)
    done: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


# --- CSRF protection ------------------------------------------------------------
def csrf_token() -> str:
    token = session.get("_csrf")
    if token is None:
        token = session["_csrf"] = secrets.token_urlsafe(32)
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf")
        if not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
            abort(400, "Invalid or missing CSRF token.")


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    flash("Upload is too large (max 1 MB).", "error")
    return redirect(url_for("index"))


# --- Validation (shared by the form and the importer) ------------------------------
class ValidationError(ValueError):
    """Raised for invalid user-supplied task data. Messages are safe to show to users."""


def clean_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError("title must be text")
    title = raw.strip()
    if not title or len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"title must be 1-{MAX_TITLE_LEN} characters")
    return title


def clean_priority(raw: Any) -> Priority:
    if not isinstance(raw, str) or raw not in Priority.__members__:
        raise ValidationError("priority must be one of " + ", ".join(Priority.__members__))
    return Priority[raw]


def clean_due(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValidationError("due date must be text in YYYY-MM-DD format")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError("due date must be in YYYY-MM-DD format") from None


def clean_tags(raw: Iterable[Any]) -> set[str]:
    tags: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValidationError("tags must be text")
        tag = item.strip().lower()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN or "," in tag:
            raise ValidationError(f"each tag must be at most {MAX_TAG_LEN} characters, without commas")
        tags.add(tag)
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"at most {MAX_TAGS} tags are allowed")
    return tags


def clean_done(raw: Any) -> bool:
    if not isinstance(raw, bool):
        raise ValidationError("done must be true or false")
    return raw


def clean_created_at(raw: Any) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    if not isinstance(raw, str):
        raise ValidationError("created_at must be an ISO 8601 timestamp")
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise ValidationError("created_at must be an ISO 8601 timestamp") from None
    if value.tzinfo is None:
        raise ValidationError("created_at must include a timezone")
    return value.astimezone(timezone.utc)


# --- Export / import serialisation (JSON only; never pickle or eval) -------------
def task_to_dict(task: Task) -> dict[str, Any]:
    return {
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: dict[str, Any]) -> Task:
    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list):
        raise ValidationError("tags must be a list")
    # IDs from the file are deliberately ignored: fresh server-generated IDs avoid
    # collisions and keep attacker-chosen values out of URLs.
    return Task(
        title=clean_title(data.get("title")),
        priority=clean_priority(data.get("priority", "MEDIUM")),
        due=clean_due(data.get("due")),
        tags=clean_tags(tags_raw),
        done=clean_done(data.get("done", False)),
        created_at=clean_created_at(data.get("created_at")),
    )


def parse_board_file(raw: bytes) -> list[Task]:
    """Validate an uploaded board file completely before anything is changed."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):  # bad JSON, bad encoding, absurd nesting
        raise ValidationError("the file is not a valid board export (invalid JSON)") from None

    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValidationError("the file is not a task board export")
    version = data.get("version")
    if type(version) is not int or version != EXPORT_VERSION:
        raise ValidationError("unsupported board file version")

    items = data.get("tasks")
    if not isinstance(items, list):
        raise ValidationError("the file has no task list")
    if len(items) > MAX_IMPORT_TASKS:
        raise ValidationError(f"too many tasks (max {MAX_IMPORT_TASKS})")

    tasks = []
    for number, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValidationError(f"task #{number} is malformed")
        try:
            tasks.append(task_from_dict(item))
        except ValidationError as e:
            raise ValidationError(f"task #{number}: {e}") from None
    return tasks


# --- Routes ------------------------------------------------------------------------
@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        # Tells the page to discard the saved draft once a task was actually created.
        clear_draft=session.pop("clear_draft", False),
    )


@app.post("/tasks")
def add_task():
    try:
        title = clean_title(request.form.get("title", ""))
        priority = clean_priority(request.form.get("priority", "MEDIUM"))
        tags = clean_tags(request.form.get("tags", "").split(","))
        due = clean_due(request.form.get("due", ""))
    except ValidationError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session["clear_draft"] = True
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/export")
def export_board():
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    filename = f"taskboard-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"
    resp = Response(json.dumps(payload, indent=2, ensure_ascii=False), mimetype="application/json")
    # Fixed, server-built filename: no user data in the header.
    resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/import")
def import_board():
    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    upload = request.files.get("board_file")
    if upload is None or not upload.filename:
        flash("Choose a board file to import.", "error")
        return redirect(url_for("index"))

    # The file is only read into memory and parsed; it is never saved to disk,
    # so the client-supplied filename is never used.
    raw = upload.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        flash("Upload is too large (max 1 MB).", "error")
        return redirect(url_for("index"))

    try:
        tasks = parse_board_file(raw)
    except ValidationError as e:
        flash(f"Import failed: {e}.", "error")
        return redirect(url_for("index"))

    # All tasks validated; only now touch the board.
    if mode == "replace":
        workspace.tasks = {t.id: t for t in tasks}
        flash(f"Board replaced with {len(tasks)} imported task(s).", "success")
    else:
        existing = {(t.title, t.created_at) for t in workspace.tasks.values()}
        added = 0
        for task in tasks:
            if (task.title, task.created_at) in existing:
                continue  # already on this board (e.g. the same file imported twice)
            workspace.add(task)
            existing.add((task.title, task.created_at))
            added += 1
        skipped = len(tasks) - added
        msg = f"Imported {added} task(s)."
        if skipped:
            msg += f" Skipped {skipped} already on the board."
        flash(msg, "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
