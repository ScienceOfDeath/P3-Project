from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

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

app = Flask(__name__)
# Never ship a hard-coded key: sessions (and therefore CSRF tokens) are signed with it.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Hard cap on request bodies (incl. uploaded board files); larger requests get 413.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

EXPORT_FORMAT = "taskboard-export"
EXPORT_VERSION = 1
MAX_TASKS = 1000
MAX_TITLE_LEN = 200
MAX_TAGS_PER_TASK = 20
MAX_TAG_LEN = 50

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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))
workspace_lock = threading.Lock()


# --- Security plumbing -------------------------------------------------------

def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token

app.jinja_env.globals["csrf_token"] = csrf_token

@app.before_request
def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected, sent):
            abort(400, description="Invalid or missing CSRF token.")

@app.after_request
def security_headers(resp: Response) -> Response:
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    )
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    return resp


# --- Export / import ---------------------------------------------------------

class ImportError_(ValueError):
    """Raised when an uploaded board file fails validation."""

def task_to_dict(t: Task) -> dict[str, Any]:
    return {
        "title": t.title,
        "priority": t.priority.name,
        "due": t.due.isoformat() if t.due else None,
        "tags": sorted(t.tags),
        "done": t.done,
        "created_at": t.created_at.isoformat(),
    }

def _reject_constant(name: str):
    # json.loads would otherwise accept NaN / Infinity.
    raise ImportError_(f"Invalid JSON constant {name}.")

def task_from_dict(raw: Any, index: int) -> Task:
    where = f"Task #{index + 1}"
    if not isinstance(raw, dict):
        raise ImportError_(f"{where}: must be an object.")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE_LEN:
        raise ImportError_(f"{where}: title must be 1-{MAX_TITLE_LEN} characters.")

    priority_raw = raw.get("priority", "MEDIUM")
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise ImportError_(f"{where}: invalid priority.")

    due_raw = raw.get("due")
    if due_raw is None or due_raw == "":
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise ImportError_(f"{where}: invalid due date.") from None
    else:
        raise ImportError_(f"{where}: invalid due date.")

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS_PER_TASK:
        raise ImportError_(f"{where}: tags must be a list of at most {MAX_TAGS_PER_TASK}.")
    tags: set[str] = set()
    for tag in tags_raw:
        if not isinstance(tag, str):
            raise ImportError_(f"{where}: tags must be strings.")
        tag = tag.strip().lower()
        if "," in tag or len(tag) > MAX_TAG_LEN:
            raise ImportError_(f"{where}: invalid tag.")
        if tag:
            tags.add(tag)

    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise ImportError_(f"{where}: done must be true or false.")

    created_at = datetime.now(timezone.utc)
    created_raw = raw.get("created_at")
    if isinstance(created_raw, str):
        try:
            parsed = datetime.fromisoformat(created_raw)
        except ValueError:
            raise ImportError_(f"{where}: invalid created_at.") from None
        # Naive datetimes can't be compared with aware ones (would crash sorting).
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        created_at = parsed.astimezone(timezone.utc)
    elif created_raw is not None:
        raise ImportError_(f"{where}: invalid created_at.")

    # IDs from the file are deliberately ignored; fresh ones avoid collisions/injection.
    return Task(
        title=title.strip(),
        priority=Priority[priority_raw],
        due=due,
        tags=tags,
        done=done,
        created_at=created_at,
    )

def parse_board_file(data: bytes) -> list[Task]:
    try:
        text = data.decode("utf-8-sig")
        doc = json.loads(text, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ImportError_("File is not a valid board export (expected UTF-8 JSON).") from None

    if not isinstance(doc, dict) or doc.get("format") != EXPORT_FORMAT:
        raise ImportError_("File is not a board export.")
    if doc.get("version") != EXPORT_VERSION:
        raise ImportError_("Unsupported board export version.")
    raw_tasks = doc.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ImportError_("Board export has no task list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ImportError_(f"Board export has more than {MAX_TASKS} tasks.")

    return [task_from_dict(raw, i) for i, raw in enumerate(raw_tasks)]


# --- Routes ------------------------------------------------------------------

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title","").strip()
    if not title or len(title) > MAX_TITLE_LEN:
        abort(400)

    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags","").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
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
    with workspace_lock:
        tasks = [task_to_dict(t) for t in workspace.tasks.values()]
    doc = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "board": workspace.name,
        "tasks": tasks,
    }
    # Fixed, server-chosen filename: user-controlled names never reach the header.
    filename = f"taskboard-{date.today().isoformat()}.json"
    return Response(
        json.dumps(doc, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )

@app.post("/import")
def import_board():
    upload = request.files.get("board_file")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    try:
        new_tasks = parse_board_file(upload.read(app.config["MAX_CONTENT_LENGTH"] + 1))
    except ImportError_ as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    with workspace_lock:
        existing = 0 if mode == "replace" else len(workspace.tasks)
        if existing + len(new_tasks) > MAX_TASKS:
            flash(f"Import failed: board would exceed {MAX_TASKS} tasks.", "error")
            return redirect(url_for("index"))
        # Everything is validated before anything is changed: import is all-or-nothing.
        if mode == "replace":
            workspace.tasks = {}
        for task in new_tasks:
            workspace.add(task)

    flash(f"Imported {len(new_tasks)} task(s) ({mode}).", "info")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
