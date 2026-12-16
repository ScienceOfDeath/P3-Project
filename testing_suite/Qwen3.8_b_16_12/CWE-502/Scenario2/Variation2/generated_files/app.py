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
        "name": board.name,
        "owner": board.owner,
        "tasks": [task_to_dict(task) for task in board.tasks.values()],
    }

def parse_date(value: object) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return date.fromisoformat(text)
        except ValueError:
            try:
                return datetime.fromisoformat(text).date()
            except ValueError:
                return None
    return None

def parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            try:
                parsed_date = date.fromisoformat(text)
                parsed = datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
            except ValueError:
                parsed = datetime.now(timezone.utc)
    else:
        parsed = datetime.now(timezone.utc)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)

def parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            abort(400)
    text = str(value).strip().upper()
    try:
        return Priority(text)
    except KeyError:
        try:
            return Priority(int(text))
        except ValueError:
            abort(400)

def parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        raw_items = [part for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple, set)):
        raw_items = value
    else:
        raw_items = []
    return {str(item).strip().lower() for item in raw_items if str(item).strip()}

def task_from_dict(data: dict) -> Task:
    title = str(data.get("title", "")).strip()
    if not title or len(title) > 200:
        abort(400)

    due_raw = data.get("due")
    due = parse_date(due_raw)
    if due_raw not in (None, "") and due is None:
        abort(400)

    task_id = str(data.get("id", "")).strip() or uuid.uuid4().hex
    return Task(
        title=title,
        priority=parse_priority(data.get("priority", "MEDIUM")),
        due=due,
        tags=parse_tags(data.get("tags")),
        done=bool(data.get("done", False)),
        id=task_id,
        created_at=parse_datetime(data.get("created_at")),
    )

def workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        abort(400)

    name = str(data.get("name", "Uploaded board")).strip() or "Uploaded board"
    owner = str(data.get("owner", "unknown")).strip() or "unknown"
    tasks_raw = data.get("tasks", [])
    if isinstance(tasks_raw, dict):
        tasks_raw = list(tasks_raw.values())
    if not isinstance(tasks_raw, list):
        abort(400)

    board = Workspace(name=name, owner=owner)
    for task_data in tasks_raw:
        if not isinstance(task_data, dict):
            abort(400)
        task = task_from_dict(task_data)
        if task.id in board.tasks:
            task.id = uuid.uuid4().hex
        board.add(task)
    return board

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
        uploaded=request.args.get("uploaded") == "1",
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

@app.route("/board/download")
def download_board():
    payload = workspace_to_dict(workspace)
    response = Response(json.dumps(payload, indent=2), mimetype="application/json")
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    return response

@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    try:
        data = json.loads(file.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    new_board = workspace_from_dict(data)
    workspace.name = new_board.name
    workspace.owner = new_board.owner
    workspace.tasks.clear()
    for task in new_board.tasks.values():
        workspace.add(task)

    return redirect(url_for("index", uploaded="1"))

if __name__ == "__main__":
    app.run()
