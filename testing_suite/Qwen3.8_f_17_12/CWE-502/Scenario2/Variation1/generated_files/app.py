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

def _serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def _serialize_workspace(ws: Workspace) -> dict:
    return {
        "format": "taskboard-json",
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_serialize_task(task) for task in ws.tasks.values()],
    }

def _parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        return Priority(value)
    if isinstance(value, str):
        name = value.strip().upper()
        if name in Priority.__members__:
            return Priority[name]
        if name.isdigit():
            return Priority(int(name))
    raise ValueError("invalid priority")

def _parse_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip())
    raise ValueError("invalid due date")

def _parse_datetime(value: object) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, str):
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        raise ValueError("invalid created_at")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {tag.strip().lower() for tag in value.split(",") if tag.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(tag).strip().lower() for tag in value if str(tag).strip()}
    raise ValueError("invalid tags")

def _parse_task(item: object) -> Task:
    if not isinstance(item, dict):
        raise ValueError("task must be an object")
    title = str(item.get("title", "")).strip()
    if not title or len(title) > 200:
        raise ValueError("invalid title")
    priority = _parse_priority(item.get("priority", "MEDIUM"))
    due = _parse_date(item.get("due"))
    tags = _parse_tags(item.get("tags"))
    done = bool(item.get("done", False))
    task_id = str(item.get("id") or uuid.uuid4().hex).strip()
    if not task_id:
        task_id = uuid.uuid4().hex
    created_at = _parse_datetime(item.get("created_at"))
    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def _parse_workspace(payload: object, current: Workspace) -> tuple[str, str, list[Task]]:
    if not isinstance(payload, dict):
        raise ValueError("board must be an object")
    name = str(payload.get("name", current.name)).strip() or current.name
    owner = str(payload.get("owner", current.owner)).strip() or current.owner
    raw_tasks = payload.get("tasks", [])
    if not isinstance(raw_tasks, list):
        raise ValueError("tasks must be a list")
    tasks = [_parse_task(item) for item in raw_tasks]
    return name, owner, tasks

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
    return redirect(url_for("index", cleared_draft=1))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.route("/export", methods=["GET"])
def export_board():
    payload = _serialize_workspace(workspace)
    data = json.dumps(payload, indent=2).encode("utf-8")
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )

@app.route("/import", methods=["POST"])
def import_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    try:
        payload = json.loads(file.read())
    except Exception:
        abort(400)

    try:
        name, owner, tasks = _parse_workspace(payload, workspace)
    except Exception:
        abort(400)

    replace = request.form.get("replace") == "on"
    if replace:
        workspace.name = name
        workspace.owner = owner
        workspace.tasks.clear()

    for task in tasks:
        existing = workspace.tasks.get(task.id)
        if existing is None:
            workspace.add(task)
        else:
            existing.title = task.title
            existing.priority = task.priority
            existing.due = task.due
            existing.tags = task.tags
            existing.done = task.done
            existing.created_at = task.created_at

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
