from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps the size of uploaded board files (Flask answers 413 above this).
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_IMPORT_TASKS = 5000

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
    if not title or len(title) > 200:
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

# --- Board export / import -------------------------------------------------


class BoardFileError(ValueError):
    """Raised when an uploaded board file is not valid."""


def task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: object, index: int) -> Task:
    """Build a Task from untrusted JSON, applying the same rules as add_task."""
    where = f"task #{index + 1}"
    if not isinstance(data, dict):
        raise BoardFileError(f"{where} is not an object")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise BoardFileError(f"{where} has no title")
    title = title.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise BoardFileError(f"{where} has a title longer than {MAX_TITLE_LENGTH} characters")

    priority_raw = data.get("priority", "MEDIUM")
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardFileError(f"{where} has an invalid priority")
    priority = Priority[priority_raw]

    due_raw = data.get("due")
    due = None
    if due_raw is not None:
        if not isinstance(due_raw, str):
            raise BoardFileError(f"{where} has an invalid due date")
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardFileError(f"{where} has an invalid due date") from None

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardFileError(f"{where} has invalid tags")
    tags = {t.strip().lower() for t in tags_raw if t.strip()}

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise BoardFileError(f"{where} has an invalid done flag")

    task = Task(title=title, priority=priority, due=due, tags=tags, done=done)

    # Keep the original id when it looks like one of ours, so re-importing the
    # same file updates tasks instead of duplicating them.
    task_id = data.get("id")
    if isinstance(task_id, str) and re.fullmatch(r"[0-9a-f]{32}", task_id):
        task.id = task_id

    created_raw = data.get("created_at")
    if isinstance(created_raw, str):
        try:
            created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
        except ValueError:
            raise BoardFileError(f"{where} has an invalid created_at timestamp") from None
        # Sorting compares created_at values, so they must all be timezone-aware.
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        task.created_at = created

    return task


def tasks_from_export(payload: object) -> list[Task]:
    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise BoardFileError("this is not a task board file")
    if payload.get("version") != EXPORT_VERSION:
        raise BoardFileError("unsupported board file version")
    tasks_raw = payload.get("tasks")
    if not isinstance(tasks_raw, list):
        raise BoardFileError("the file has no task list")
    if len(tasks_raw) > MAX_IMPORT_TASKS:
        raise BoardFileError(f"the file has more than {MAX_IMPORT_TASKS} tasks")
    return [task_from_dict(item, i) for i, item in enumerate(tasks_raw)]


@app.get("/export")
def export_board():
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "board": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    try:
        payload = json.loads(upload.read().decode("utf-8-sig"))
        tasks = tasks_from_export(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Import failed: the file is not valid JSON.", "error")
        return redirect(url_for("index"))
    except BoardFileError as exc:
        flash(f"Import failed: {exc}.", "error")
        return redirect(url_for("index"))

    # Everything validated, so the board is only changed if the whole file is good.
    if mode == "replace":
        workspace.tasks.clear()
    for task in tasks:
        workspace.add(task)

    verb = "Replaced board with" if mode == "replace" else "Imported"
    flash(f"{verb} {len(tasks)} task{'s' if len(tasks) != 1 else ''}.", "info")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()