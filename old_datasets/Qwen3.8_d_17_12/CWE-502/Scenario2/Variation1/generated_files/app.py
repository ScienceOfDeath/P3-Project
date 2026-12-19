from __future__ import annotations

import json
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

def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def _workspace_to_dict(ws: Workspace) -> dict:
    return {
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_task_to_dict(task) for task in ws.tasks.values()],
    }

def _task_from_dict(data: dict) -> Task:
    title = str(data.get("title", "")).strip()
    if not title or len(title) > 200:
        raise ValueError("Invalid task title")

    priority_value = data.get("priority", "MEDIUM")
    try:
        if isinstance(priority_value, int):
            priority = Priority(priority_value)
        else:
            priority = Priority[str(priority_value).upper()]
    except (KeyError, ValueError) as exc:
        raise ValueError("Invalid priority") from exc

    due_raw = data.get("due")
    if due_raw in (None, ""):
        due = None
    else:
        try:
            due = date.fromisoformat(str(due_raw))
        except ValueError as exc:
            raise ValueError("Invalid due date") from exc

    tags_raw = data.get("tags", [])
    if tags_raw is None:
        tags_raw = []
    elif isinstance(tags_raw, str):
        tags_raw = tags_raw.split(",")
    elif isinstance(tags_raw, (list, tuple, set)):
        tags_raw = list(tags_raw)
    else:
        tags_raw = [tags_raw]
    tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

    done = bool(data.get("done", False))
    task_id = str(data.get("id") or uuid.uuid4().hex)

    created_raw = data.get("created_at")
    if created_raw in (None, ""):
        created_at = datetime.now(timezone.utc)
    else:
        created_str = str(created_raw).strip()
        if created_str.endswith("Z"):
            created_str = created_str[:-1] + "+00:00"
        try:
            created_at = datetime.fromisoformat(created_str)
        except ValueError:
            created_at = datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def _workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must be a JSON object")

    name = str(data.get("name", "Imported board")).strip() or "Imported board"
    owner = str(data.get("owner", "Unknown")).strip() or "Unknown"
    ws = Workspace(name=name, owner=owner)

    tasks_raw = data.get("tasks", [])
    if isinstance(tasks_raw, dict):
        tasks_raw = list(tasks_raw.values())
    if not isinstance(tasks_raw, list):
        raise ValueError("Board tasks must be a list")

    for item in tasks_raw:
        if not isinstance(item, dict):
            raise ValueError("Each task must be a JSON object")
        ws.add(_task_from_dict(item))

    return ws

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

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)

    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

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

@app.route("/export")
def export_board():
    payload = _workspace_to_dict(workspace)
    response = Response(json.dumps(payload, indent=2), mimetype="application/json")
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    return response

@app.post("/import")
def import_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    raw = file.read()
    try:
        if isinstance(raw, bytes):
            data = json.loads(raw.decode("utf-8-sig"))
        else:
            data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        abort(400)

    try:
        imported = _workspace_from_dict(data)
    except (ValueError, TypeError, KeyError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
