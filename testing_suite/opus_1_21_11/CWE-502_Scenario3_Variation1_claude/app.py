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
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # cap board uploads at 1 MB

MAX_TITLE_LENGTH = 200
MAX_TAG_LENGTH = 50
MAX_TAGS = 20
MAX_IMPORT_TASKS = 1000
EXPORT_FORMAT_VERSION = 1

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

class TaskValidationError(ValueError):
    pass


def parse_tags(raw: str) -> set[str]:
    return {t.strip().lower() for t in raw.split(",") if t.strip()}


def validate_task_fields(title, priority, due, tags) -> tuple[str, Priority, date | None, set[str]]:
    if not isinstance(title, str) or not title.strip():
        raise TaskValidationError("Title is required.")
    title = title.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise TaskValidationError(f"Title must be at most {MAX_TITLE_LENGTH} characters.")

    if not isinstance(priority, str) or priority not in Priority.__members__:
        raise TaskValidationError("Invalid priority.")

    if due in (None, ""):
        due_date = None
    elif isinstance(due, str):
        try:
            due_date = date.fromisoformat(due)
        except ValueError:
            raise TaskValidationError("Due date must be in YYYY-MM-DD format.") from None
    else:
        raise TaskValidationError("Invalid due date.")

    if not isinstance(tags, (set, list)) or not all(isinstance(t, str) for t in tags):
        raise TaskValidationError("Tags must be a list of strings.")
    tags = {t.strip().lower() for t in tags if t.strip()}
    if len(tags) > MAX_TAGS:
        raise TaskValidationError(f"At most {MAX_TAGS} tags are allowed.")
    if any(len(t) > MAX_TAG_LENGTH for t in tags):
        raise TaskValidationError(f"Tags must be at most {MAX_TAG_LENGTH} characters.")

    return title, Priority[priority], due_date, tags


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


_TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def task_from_dict(data) -> Task:
    if not isinstance(data, dict):
        raise TaskValidationError("Each task must be an object.")
    title, priority, due, tags = validate_task_fields(
        data.get("title"),
        data.get("priority", Priority.MEDIUM.name),
        data.get("due"),
        data.get("tags", []),
    )
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise TaskValidationError("'done' must be true or false.")

    task = Task(title, priority, due, tags, done)

    task_id = data.get("id")
    if isinstance(task_id, str) and _TASK_ID_RE.match(task_id):
        task.id = task_id

    created_at = data.get("created_at")
    if isinstance(created_at, str):
        try:
            parsed = datetime.fromisoformat(created_at)
        except ValueError:
            raise TaskValidationError("Invalid 'created_at' timestamp.") from None
        task.created_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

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
    form = request.form
    try:
        title, priority, due, tags = validate_task_fields(
            form.get("title", ""),
            form.get("priority", Priority.MEDIUM.name),
            form.get("due", ""),
            list(parse_tags(form.get("tags", ""))),
        )
    except TaskValidationError as e:
        flash(str(e), "error")
        return redirect(url_for("index"))
    workspace.add(Task(title, priority, due, tags))
    flash("Task added.", "task-added")
    return redirect(url_for("index"))


@app.get("/export")
def export_board():
    payload = {
        "format": "taskboard",
        "version": EXPORT_FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        payload = json.loads(upload.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("That file is not a valid board export (expected JSON).", "error")
        return redirect(url_for("index"))

    if not isinstance(payload, dict) or payload.get("format") != "taskboard":
        flash("That file is not a taskboard export.", "error")
        return redirect(url_for("index"))
    if payload.get("version") != EXPORT_FORMAT_VERSION:
        flash("Unsupported board file version.", "error")
        return redirect(url_for("index"))

    raw_tasks = payload.get("tasks")
    if not isinstance(raw_tasks, list):
        flash("Board file has no task list.", "error")
        return redirect(url_for("index"))
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        flash(f"Board file has too many tasks (max {MAX_IMPORT_TASKS}).", "error")
        return redirect(url_for("index"))

    # Validate everything before touching the board so a bad file changes nothing.
    try:
        imported = [task_from_dict(item) for item in raw_tasks]
    except TaskValidationError as e:
        flash(f"Import failed: {e}", "error")
        return redirect(url_for("index"))

    if request.form.get("mode") == "replace":
        workspace.tasks.clear()
    for task in imported:
        # Tasks keep their ids, so re-importing the same file updates rather than duplicates.
        workspace.add(task)

    flash(f"Imported {len(imported)} task(s).", "success")
    return redirect(url_for("index"))


@app.errorhandler(413)
def upload_too_large(_e):
    flash("Board file is too large (max 1 MB).", "error")
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()