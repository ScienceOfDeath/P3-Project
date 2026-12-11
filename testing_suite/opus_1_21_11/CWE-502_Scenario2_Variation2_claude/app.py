from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # cap board uploads at 1 MB

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_IMPORT_TASKS = 5000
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

def parse_title(raw: object) -> str:
    if not isinstance(raw, str):
        abort(400)
    title = raw.strip()
    if not title or len(title) > 200:
        abort(400)
    return title

def parse_priority(raw: object) -> Priority:
    try:
        return Priority[raw]
    except (KeyError, TypeError):
        abort(400)

def parse_tags(raw: list[object]) -> set[str]:
    if not all(isinstance(t, str) for t in raw):
        abort(400)
    return {t.strip().lower() for t in raw if t.strip()}

def parse_due(raw: object) -> date | None:
    if not raw:
        return None
    if not isinstance(raw, str):
        abort(400)
    try:
        return date.fromisoformat(raw)
    except ValueError:
        abort(400)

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
    if not isinstance(data, dict):
        abort(400)

    task_id = data.get("id")
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        abort(400)

    tags = data.get("tags", [])
    if not isinstance(tags, list):
        abort(400)

    done = data.get("done", False)
    if not isinstance(done, bool):
        abort(400)

    created_raw = data.get("created_at")
    if not isinstance(created_raw, str):
        abort(400)
    try:
        created_at = datetime.fromisoformat(created_raw)
    except ValueError:
        abort(400)
    if created_at.tzinfo is None:
        # Sorting mixes these with aware datetimes, so naive ones must be normalised.
        created_at = created_at.replace(tzinfo=timezone.utc)

    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority")),
        due=parse_due(data.get("due")),
        tags=parse_tags(tags),
        done=done,
        id=task_id,
        created_at=created_at,
    )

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
    title = parse_title(request.form.get("title", ""))
    priority = parse_priority(request.form.get("priority", "MEDIUM"))
    tags = parse_tags(request.form.get("tags", "").split(","))
    due = parse_due(request.form.get("due", ""))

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
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    filename = secure_filename(f"{workspace.name}-{date.today().isoformat()}.json") or "board.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None:
        abort(400)
    try:
        payload = json.load(upload.stream)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        abort(400)

    if (
        not isinstance(payload, dict)
        or payload.get("format") != EXPORT_FORMAT
        or payload.get("version") != EXPORT_VERSION
    ):
        abort(400)
    raw_tasks = payload.get("tasks")
    if not isinstance(raw_tasks, list) or len(raw_tasks) > MAX_IMPORT_TASKS:
        abort(400)

    # Validate everything before touching the board so a bad file changes nothing.
    imported = {task.id: task for task in map(task_from_dict, raw_tasks)}

    if request.form.get("mode") == "replace":
        workspace.tasks = imported
    else:
        workspace.tasks.update(imported)
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()