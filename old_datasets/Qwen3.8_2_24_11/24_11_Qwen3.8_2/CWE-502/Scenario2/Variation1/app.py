from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"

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

def _slugify(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return slug or "board"

def _parse_date(value):
    if value in (None, ""):
        return None
    return date.fromisoformat(str(value).strip())

def _parse_datetime(value):
    if value in (None, ""):
        return datetime.now(timezone.utc)
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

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

def workspace_to_dict(board: Workspace) -> dict:
    return {
        "version": 1,
        "name": board.name,
        "owner": board.owner,
        "tasks": [task_to_dict(task) for task in board.tasks.values()],
    }

def task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Task must be an object")

    title = str(data.get("title", "")).strip()
    if not title or len(title) > 200:
        raise ValueError("Invalid task title")

    priority_name = str(data.get("priority", "MEDIUM")).strip().upper()
    priority = Priority[priority_name]

    due = _parse_date(data.get("due"))

    tags_raw = data.get("tags") or []
    if isinstance(tags_raw, str):
        tags_raw = [tags_raw]
    if not isinstance(tags_raw, (list, tuple, set)):
        raise ValueError("Invalid tags")
    tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

    done = bool(data.get("done", False))
    task_id = str(data.get("id") or uuid.uuid4().hex)
    created_at = _parse_datetime(data.get("created_at"))

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board must be an object")

    name = str(data.get("name", "Imported board")).strip() or "Imported board"
    owner = str(data.get("owner", "Unknown")).strip() or "Unknown"
    tasks_raw = data.get("tasks") or []
    if not isinstance(tasks_raw, list):
        raise ValueError("Board tasks must be a list")

    board = Workspace(name=name, owner=owner)
    seen_ids = set()
    for task_data in tasks_raw:
        task = task_from_dict(task_data)
        if task.id in seen_ids:
            task.id = uuid.uuid4().hex
        seen_ids.add(task.id)
        board.add(task)
    return board

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        abort(400)

    priority_raw = str(request.form.get("priority", "MEDIUM")).strip().upper()
    try:
        priority = Priority[priority_raw]
    except KeyError:
        abort(400)

    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

    due_raw = request.form.get("due", "").strip()
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index", added="1"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.route("/board/export")
def export_board():
    payload = workspace_to_dict(workspace)
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={
            "Content-Disposition": f"attachment; filename={_slugify(workspace.name)}.json"
        },
    )

@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        abort(400)

    try:
        data = json.loads(upload.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    try:
        imported = workspace_from_dict(data)
    except (ValueError, KeyError, TypeError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
