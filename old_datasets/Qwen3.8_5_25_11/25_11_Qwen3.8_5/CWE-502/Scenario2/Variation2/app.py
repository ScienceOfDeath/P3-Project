from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    Response,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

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

DRAFT_FIELDS = ("title", "priority", "due", "tags")

def _task_to_dict(task: Task) -> dict:
    return {
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "id": task.id,
        "created_at": task.created_at.isoformat(),
    }

def _workspace_to_dict(board: Workspace) -> dict:
    return {
        "name": board.name,
        "owner": board.owner,
        "tasks": [_task_to_dict(task) for task in board.tasks.values()],
    }

def _parse_task(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Task must be an object")

    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required")
    if len(title) > 200:
        raise ValueError("Task title is too long")

    priority_name = str(data.get("priority", "MEDIUM")).strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError as exc:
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
    if isinstance(tags_raw, str):
        tags_raw = [tags_raw]
    if not isinstance(tags_raw, (list, tuple, set)):
        raise ValueError("Tags must be a list")
    tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

    done = bool(data.get("done", False))
    task_id = str(data.get("id") or uuid.uuid4().hex)

    created_raw = data.get("created_at")
    try:
        if isinstance(created_raw, (int, float)):
            created_at = datetime.fromtimestamp(created_raw, tz=timezone.utc)
        elif created_raw:
            created_at = datetime.fromisoformat(str(created_raw))
        else:
            created_at = datetime.now(timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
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
        raise ValueError("Board must be an object")

    name = str(data.get("name", "Imported board")).strip() or "Imported board"
    owner = str(data.get("owner", "")).strip()
    tasks_raw = data.get("tasks", [])
    if isinstance(tasks_raw, dict):
        tasks_raw = list(tasks_raw.values())
    if not isinstance(tasks_raw, list):
        raise ValueError("Tasks must be a list")

    board = Workspace(name=name, owner=owner)
    for item in tasks_raw:
        board.add(_parse_task(item))
    return board

def _current_draft() -> dict:
    draft = session.get("draft")
    if not isinstance(draft, dict):
        return {name: "" for name in DRAFT_FIELDS}
    return {name: str(draft.get(name, "")) for name in DRAFT_FIELDS}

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
        draft=_current_draft(),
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
    session.pop("draft", None)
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
    payload = json.dumps(_workspace_to_dict(workspace), indent=2)
    filename = f"{secure_filename(workspace.name) or 'board'}.board.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board/upload")
def upload_board():
    file = request.files.get("board_file")
    if file is not None and file.filename:
        try:
            data = json.loads(file.read())
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            abort(400)
    else:
        data = request.get_json(silent=True)
        if data is None:
            abort(400)

    try:
        imported = _workspace_from_dict(data)
    except (ValueError, TypeError, KeyError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks.clear()
    for task in imported.tasks.values():
        workspace.add(task)

    return redirect(url_for("index", uploaded="1"))

@app.post("/draft")
def save_draft():
    json_body = request.get_json(silent=True)
    if not isinstance(json_body, dict):
        json_body = {}

    draft = {}
    for name in DRAFT_FIELDS:
        if name in request.form:
            value = request.form.get(name, "")
        elif name in json_body:
            value = json_body.get(name, "")
        else:
            value = ""
        draft[name] = str(value)

    if any(value.strip() for value in draft.values()):
        session["draft"] = draft
    else:
        session.pop("draft", None)

    return "", 200

if __name__ == "__main__":
    app.run()
