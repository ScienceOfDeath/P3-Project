from __future__ import annotations

import io
import json
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Caps every request body, including board uploads.
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

MAX_TITLE_LEN = 200
MAX_IMPORT_TASKS = 1000
BOARD_FORMAT = "taskboard"
BOARD_VERSION = 1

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

class BoardFormatError(ValueError):
    pass

def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]

app.jinja_env.globals["csrf_token"] = csrf_token

@app.before_request
def check_csrf():
    if request.method != "POST":
        return
    sent = request.form.get("csrf_token", "").encode()
    expected = session.get("_csrf", "").encode()
    if not expected or not secrets.compare_digest(sent, expected):
        abort(400)

@app.errorhandler(RequestEntityTooLarge)
def too_large(_err):
    flash("That file is too large to import (max 1 MB).", "error")
    return redirect(url_for("index"))

def normalize_tags(raw_tags) -> set[str]:
    return {t.strip().lower() for t in raw_tags if t.strip()}

def task_to_dict(task: Task) -> dict:
    return {
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def task_from_dict(raw, n: int) -> Task:
    """Build a Task from untrusted imported data, applying the same rules as the add form."""
    if not isinstance(raw, dict):
        raise BoardFormatError(f"Task {n} is not an object.")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE_LEN:
        raise BoardFormatError(f"Task {n} needs a title of 1-{MAX_TITLE_LEN} characters.")

    priority_raw = raw.get("priority", "MEDIUM")
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardFormatError(f"Task {n} has an invalid priority.")

    due_raw = raw.get("due")
    if due_raw is None:
        due = None
    elif isinstance(due_raw, str) and len(due_raw) <= 10:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardFormatError(f"Task {n} has an invalid due date.") from None
    else:
        raise BoardFormatError(f"Task {n} has an invalid due date.")

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or not all(
        isinstance(t, str) and "," not in t for t in tags_raw
    ):
        raise BoardFormatError(f"Task {n} has invalid tags.")

    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise BoardFormatError(f"Task {n} has an invalid done flag.")

    created_raw = raw.get("created_at")
    created_at = datetime.now(timezone.utc)
    if created_raw is not None:
        if not isinstance(created_raw, str) or len(created_raw) > 40:
            raise BoardFormatError(f"Task {n} has an invalid creation time.")
        try:
            created_at = datetime.fromisoformat(created_raw)
        except ValueError:
            raise BoardFormatError(f"Task {n} has an invalid creation time.") from None
        # Naive datetimes can't be compared with the board's aware ones when sorting.
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)

    # Imported IDs are ignored so a file can never collide with or overwrite existing tasks.
    return Task(
        title=title.strip(),
        priority=Priority[priority_raw],
        due=due,
        tags=normalize_tags(tags_raw),
        done=done,
        created_at=created_at,
    )

def tasks_from_board(data) -> list[Task]:
    if not isinstance(data, dict) or data.get("format") != BOARD_FORMAT:
        raise BoardFormatError("This is not a task board file.")
    if data.get("version") != BOARD_VERSION:
        raise BoardFormatError("This board file version is not supported.")
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise BoardFormatError("The board file has no task list.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise BoardFormatError(f"A board can hold at most {MAX_IMPORT_TASKS} tasks.")
    return [task_from_dict(raw, n) for n, raw in enumerate(raw_tasks, start=1)]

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
    tags = normalize_tags(request.form.get("tags","").split(","))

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
    board = {
        "format": BOARD_FORMAT,
        "version": BOARD_VERSION,
        "name": workspace.name,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    payload = json.dumps(board, indent=2, ensure_ascii=False).encode("utf-8")
    filename = f"{secure_filename(workspace.name) or 'board'}-{date.today().isoformat()}.json"
    response = send_file(
        io.BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response

@app.post("/import")
def import_board():
    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to import.", "error")
        return redirect(url_for("index"))

    try:
        # JSON only: never unpickle or eval uploaded content.
        data = json.loads(upload.read().decode("utf-8"))
        imported = tasks_from_board(data)
    except BoardFormatError as err:
        flash(f"Import failed: {err}", "error")
        return redirect(url_for("index"))
    except (ValueError, RecursionError):
        flash("Import failed: the file is not valid JSON.", "error")
        return redirect(url_for("index"))

    if mode == "merge" and len(workspace.tasks) + len(imported) > MAX_IMPORT_TASKS:
        flash(f"Import failed: a board can hold at most {MAX_IMPORT_TASKS} tasks.", "error")
        return redirect(url_for("index"))

    # Everything is validated before the board is touched, so a bad file changes nothing.
    new_tasks = {} if mode == "replace" else dict(workspace.tasks)
    for task in imported:
        new_tasks[task.id] = task
    workspace.tasks = new_tasks
    flash(f"Imported {len(imported)} task(s).", "info")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
