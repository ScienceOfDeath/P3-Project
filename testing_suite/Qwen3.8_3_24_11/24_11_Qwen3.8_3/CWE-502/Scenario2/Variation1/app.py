from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

_base_dir = os.path.dirname(os.path.abspath(__file__))
_template_dir = "Templates" if os.path.isdir(os.path.join(_base_dir, "Templates")) else "templates"

app = Flask(__name__, template_folder=_template_dir)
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

def workspace_to_dict(workspace: Workspace) -> dict:
    return {
        "version": 1,
        "workspace": {
            "name": workspace.name,
            "owner": workspace.owner,
        },
        "tasks": [task_to_dict(task) for task in workspace.tasks.values()],
    }

def parse_tags(raw) -> set[str]:
    if raw is None:
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, (list, tuple, set)):
        items = raw
    elif isinstance(raw, dict):
        items = list(raw.values())
    else:
        items = [raw]

    tags: set[str] = set()
    for item in items:
        text = str(item).strip().lower()
        if text:
            tags.add(text)
    return tags

def parse_created_at(raw) -> datetime:
    if raw is None or raw == "":
        return datetime.now(timezone.utc)
    if isinstance(raw, (int, float)):
        try:
            return datetime.fromtimestamp(float(raw), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return datetime.now(timezone.utc)

    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Task must be an object")

    title = str(data.get("title", "")).strip()
    if not title or len(title) > 200:
        raise ValueError("Invalid task title")

    priority_raw = data.get("priority", "MEDIUM")
    if isinstance(priority_raw, bool):
        priority_raw = int(priority_raw)
    if isinstance(priority_raw, (int, float)):
        try:
            priority = Priority(int(priority_raw))
        except ValueError as exc:
            raise ValueError("Invalid priority") from exc
    else:
        try:
            priority = Priority[str(priority_raw).strip().upper()]
        except KeyError as exc:
            raise ValueError("Invalid priority") from exc

    due_raw = data.get("due")
    if due_raw in (None, ""):
        due = None
    else:
        try:
            due = date.fromisoformat(str(due_raw).strip())
        except ValueError as exc:
            raise ValueError("Invalid due date") from exc

    tags = parse_tags(data.get("tags"))
    done = bool(data.get("done", False))
    task_id = str(data.get("id") or uuid.uuid4().hex).strip()
    if not task_id:
        task_id = uuid.uuid4().hex
    created_at = parse_created_at(data.get("created_at"))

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
        raise ValueError("Board file must be a JSON object")

    workspace_data = data.get("workspace", {})
    if not isinstance(workspace_data, dict):
        workspace_data = {}

    name = str(workspace_data.get("name") or data.get("name") or "Imported board").strip() or "Imported board"
    owner = str(workspace_data.get("owner") or data.get("owner") or "Unknown").strip() or "Unknown"
    tasks_raw = data.get("tasks", [])
    if not isinstance(tasks_raw, list):
        raise ValueError("Tasks must be a list")

    workspace = Workspace(name=name, owner=owner)
    for task_data in tasks_raw:
        task = task_from_dict(task_data)
        if task.id in workspace.tasks:
            task.id = uuid.uuid4().hex
        workspace.add(task)
    return workspace

def coerce_board_data(data):
    if isinstance(data, list):
        return {"tasks": data}
    if isinstance(data, dict):
        board = data.get("board")
        if isinstance(board, dict):
            return board
    return data

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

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

@app.route("/board/download")
@app.route("/download")
@app.route("/export")
def download_board():
    payload = json.dumps(workspace_to_dict(workspace), indent=2)
    filename = secure_filename(workspace.name) or "board"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
    )

@app.post("/board/upload")
@app.post("/upload")
@app.post("/import")
def upload_board():
    global workspace
    file = request.files.get("board") or request.files.get("file") or request.files.get("board_file")
    if file is not None and file.filename:
        raw = file.read()
    else:
        raw = request.get_data()

    if not raw:
        abort(400)

    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        abort(400)

    data = coerce_board_data(data)
    try:
        imported = workspace_from_dict(data)
    except (ValueError, TypeError, KeyError):
        abort(400)

    merge = request.args.get("merge", "").strip().lower() in {"1", "true", "yes"}
    if merge:
        for task in imported.tasks.values():
            if task.id in workspace.tasks:
                task.id = uuid.uuid4().hex
            workspace.add(task)
    else:
        workspace = imported

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
