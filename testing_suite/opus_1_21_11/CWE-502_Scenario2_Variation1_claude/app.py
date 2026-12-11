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
# Caps the size of uploaded board files (and any other request body).
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
TASK_ID_RE = re.compile(r"[0-9a-f]{32}")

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

def task_from_dict(data: object) -> Task:
    """Build a Task from exported data, raising ValueError if anything is invalid."""
    if not isinstance(data, dict):
        raise ValueError("each task must be an object")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise ValueError("every task needs a title of 1-200 characters")
    title = title.strip()

    try:
        priority = Priority[data.get("priority", "MEDIUM")]
    except (KeyError, TypeError):
        raise ValueError(f"task {title!r} has an invalid priority") from None

    due_raw = data.get("due")
    if due_raw is None or due_raw == "":
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise ValueError(f"task {title!r} has an invalid due date") from None
    else:
        raise ValueError(f"task {title!r} has an invalid due date")

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise ValueError(f"task {title!r} must have a list of text tags")
    tags = {t.strip().lower() for t in tags_raw if t.strip()}

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValueError(f"task {title!r} has an invalid done flag")

    task = Task(title=title, priority=priority, due=due, tags=tags, done=done)

    if "id" in data:
        if not isinstance(data["id"], str) or not TASK_ID_RE.fullmatch(data["id"]):
            raise ValueError(f"task {title!r} has an invalid id")
        task.id = data["id"]

    if "created_at" in data:
        created_raw = data["created_at"]
        try:
            if not isinstance(created_raw, str):
                raise ValueError
            # Python 3.10's fromisoformat doesn't accept a trailing "Z".
            created_at = datetime.fromisoformat(re.sub(r"Z$", "+00:00", created_raw))
        except ValueError:
            raise ValueError(f"task {title!r} has an invalid created_at") from None
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        task.created_at = created_at

    return task

def parse_board(stream) -> list[Task]:
    """Parse an exported board file, raising ValueError if it isn't valid."""
    try:
        data = json.load(stream)
    except (ValueError, RecursionError):
        raise ValueError("the file is not valid JSON") from None

    if (
        not isinstance(data, dict)
        or data.get("format") != EXPORT_FORMAT
        or not isinstance(data.get("tasks"), list)
    ):
        raise ValueError("the file is not a taskboard export")
    if data.get("version") != EXPORT_VERSION:
        raise ValueError(f"unsupported export version {data.get('version')!r}")

    tasks = [task_from_dict(item) for item in data["tasks"]]
    if len({t.id for t in tasks}) != len(tasks):
        raise ValueError("the file contains duplicate task ids")
    return tasks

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

@app.get("/export")
def export_board():
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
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
        flash("Choose a board file to import.", "error")
        return redirect(url_for("index"))

    # Validate the whole file before touching the board so a bad file changes nothing.
    try:
        tasks = parse_board(upload.stream)
    except ValueError as exc:
        flash(f"Could not import board: {exc}.", "error")
        return redirect(url_for("index"))

    if request.form.get("replace"):
        workspace.tasks.clear()
    # Tasks whose id already exists on the board are updated in place.
    for task in tasks:
        workspace.add(task)

    flash(f"Imported {len(tasks)} task{'' if len(tasks) == 1 else 's'}.", "success")
    return redirect(url_for("index"))

@app.errorhandler(413)
def upload_too_large(_error):
    flash("Could not import board: the file is larger than 1 MB.", "error")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()