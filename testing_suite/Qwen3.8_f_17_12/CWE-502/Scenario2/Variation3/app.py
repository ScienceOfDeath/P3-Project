from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2_000_000

MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 100
MAX_OWNER_LENGTH = 100
MAX_TAG_LENGTH = 50
MAX_TAGS_PER_TASK = 10
MAX_TASKS = 1000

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

_board_lock = threading.RLock()

def _clean_str(value: object, max_length: int, default: str = "") -> str:
    if not isinstance(value, str):
        return default
    value = value.strip()
    if len(value) > max_length:
        value = value[:max_length]
    return value

def _clean_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    return default

def _clean_date(value: object) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("due must be an ISO date string")
    value = value.strip()
    if not value:
        return None
    if len(value) > 10:
        raise ValueError("due must be an ISO date string")
    return date.fromisoformat(value)

def _clean_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        if len(value) > 1000:
            value = value[:1000]
        items = value.split(",")
    elif isinstance(value, list):
        items = value[:MAX_TAGS_PER_TASK]
    else:
        raise ValueError("tags must be a string or list")

    tags: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            continue
        tag = item.strip().lower()
        tag = re.sub(r"[^a-z0-9_\-]", "", tag)
        if tag:
            tags.add(tag[:MAX_TAG_LENGTH])
        if len(tags) >= MAX_TAGS_PER_TASK:
            break
    return tags

def _clean_task_id(value: object) -> str:
    if isinstance(value, str):
        value = value.strip().lower()
        if len(value) == 32 and re.fullmatch(r"[a-f0-9]{32}", value):
            return value
    return uuid.uuid4().hex

def _clean_created_at(value: object) -> datetime:
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 50:
            return datetime.now(timezone.utc)
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return datetime.now(timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return datetime.now(timezone.utc)

def _task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("task must be an object")

    title = _clean_str(data.get("title"), MAX_TITLE_LENGTH)
    if not title:
        raise ValueError("task title is required")

    priority_name = data.get("priority", "MEDIUM")
    if not isinstance(priority_name, str) or len(priority_name) > 20:
        raise ValueError("priority must be a string")
    priority = Priority[priority_name.strip().upper()]

    due = _clean_date(data.get("due"))
    tags = _clean_tags(data.get("tags"))
    done = _clean_bool(data.get("done", False))

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=_clean_task_id(data.get("id")),
        created_at=_clean_created_at(data.get("created_at")),
    )

def _board_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("board must be an object")

    name = _clean_str(data.get("name"), MAX_NAME_LENGTH, default="Imported board")
    owner = _clean_str(data.get("owner"), MAX_OWNER_LENGTH, default="Imported")

    raw_tasks = data.get("tasks", [])
    if isinstance(raw_tasks, dict):
        raw_tasks = list(raw_tasks.values())
    if not isinstance(raw_tasks, list):
        raise ValueError("tasks must be a list")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError("too many tasks")

    tasks: dict[str, Task] = {}
    for raw_task in raw_tasks:
        task = _task_from_dict(raw_task)
        if task.id in tasks:
            while True:
                new_id = uuid.uuid4().hex
                if new_id not in tasks:
                    task.id = new_id
                    break
        tasks[task.id] = task

    return Workspace(name=name, owner=owner, tasks=tasks)

def _board_to_dict(board: Workspace) -> dict[str, object]:
    return {
        "name": board.name,
        "owner": board.owner,
        "tasks": [
            {
                "title": task.title,
                "priority": task.priority.name,
                "due": task.due.isoformat() if task.due else None,
                "tags": sorted(task.tags),
                "done": task.done,
                "id": task.id,
                "created_at": task.created_at.isoformat(),
            }
            for task in board.tasks.values()
        ],
    }

@app.route("/")
def index():
    with _board_lock:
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
    if not title or len(title) > MAX_TITLE_LENGTH:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM").strip().upper()]
    except KeyError:
        abort(400)

    tags = _clean_tags(request.form.get("tags", ""))

    due_raw = request.form.get("due", "").strip()
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    with _board_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with _board_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))

@app.route("/board/export")
@app.route("/export")
@app.route("/download")
def export_board():
    with _board_lock:
        payload = json.dumps(_board_to_dict(workspace), indent=2, sort_keys=True)
    return Response(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="taskboard.json"',
            "X-Content-Type-Options": "nosniff",
        },
    )

@app.route("/board/import", methods=["POST"])
@app.route("/import", methods=["POST"])
@app.route("/upload", methods=["POST"])
def import_board():
    global workspace

    file = request.files.get("file")
    if file is None or not file.filename:
        file = request.files.get("board")

    if file is not None and file.filename:
        _ = secure_filename(file.filename)
        raw = file.read()
    else:
        raw = request.get_data(cache=True)

    if not raw:
        abort(400)
    if len(raw) > app.config["MAX_CONTENT_LENGTH"]:
        abort(400)

    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        abort(400)

    try:
        board = _board_from_dict(data)
    except Exception:
        abort(400)

    with _board_lock:
        workspace = board
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
