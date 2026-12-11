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
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB max upload

BOARD_SCHEMA_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_BOARD_FIELD_LENGTH = 200
MAX_IMPORT_TASKS = 10_000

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

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

def _sorted_tasks() -> list[Task]:
    return sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )


def _render_board(status: int = 200):
    return (
        render_template(
            "index.html",
            workspace=workspace,
            tasks=_sorted_tasks(),
            priorities=list(Priority),
        ),
        status,
    )


def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due is not None else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def _workspace_to_dict(ws: Workspace) -> dict:
    return {
        "version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_task_to_dict(t) for t in ws.tasks.values()],
    }


def _task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be a JSON object.")

    raw_title = data.get("title")
    if not isinstance(raw_title, str) or not raw_title.strip():
        raise ValueError("Task title must be a non-empty string.")
    title = raw_title.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"Task title exceeds {MAX_TITLE_LENGTH} characters.")

    raw_priority = data.get("priority", Priority.MEDIUM.name)
    if not isinstance(raw_priority, str):
        raise ValueError("Task priority must be a string.")
    try:
        priority = Priority[raw_priority.upper()]
    except KeyError as exc:
        raise ValueError(f"Invalid priority: {raw_priority!r}.") from exc

    raw_due = data.get("due")
    if raw_due is None or raw_due == "":
        due = None
    elif isinstance(raw_due, str):
        try:
            due = date.fromisoformat(raw_due)
        except ValueError as exc:
            raise ValueError(f"Invalid due date: {raw_due!r}.") from exc
    else:
        raise ValueError("Task due date must be an ISO date string or null.")

    raw_tags = data.get("tags", [])
    if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
        raise ValueError("Task tags must be a list of strings.")
    tags = {t.strip() for t in raw_tags if t.strip()}

    raw_done = data.get("done", False)
    if not isinstance(raw_done, bool):
        raise ValueError("Task done flag must be a boolean.")

    raw_id = data.get("id")
    if raw_id is None or raw_id == "":
        task_id = uuid.uuid4().hex
    elif isinstance(raw_id, str) and len(raw_id.strip()) <= 64:
        task_id = raw_id.strip()
    else:
        raise ValueError("Task id must be a string of at most 64 characters.")

    raw_created_at = data.get("created_at")
    if raw_created_at is None:
        created_at = datetime.now(timezone.utc)
    elif isinstance(raw_created_at, str):
        try:
            created_at = datetime.fromisoformat(raw_created_at)
        except ValueError as exc:
            raise ValueError(f"Invalid created_at timestamp: {raw_created_at!r}.") from exc
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        raise ValueError("Task created_at must be an ISO datetime string.")

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=raw_done,
        id=task_id,
        created_at=created_at,
    )


def _workspace_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    version = data.get("version", BOARD_SCHEMA_VERSION)
    if version != BOARD_SCHEMA_VERSION:
        raise ValueError(f"Unsupported board version: {version!r}.")

    raw_name = data.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise ValueError("Board name must be a non-empty string.")
    name = raw_name.strip()
    if len(name) > MAX_BOARD_FIELD_LENGTH:
        raise ValueError(f"Board name exceeds {MAX_BOARD_FIELD_LENGTH} characters.")

    raw_owner = data.get("owner")
    if not isinstance(raw_owner, str) or not raw_owner.strip():
        raise ValueError("Board owner must be a non-empty string.")
    owner = raw_owner.strip()
    if len(owner) > MAX_BOARD_FIELD_LENGTH:
        raise ValueError(f"Board owner exceeds {MAX_BOARD_FIELD_LENGTH} characters.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board tasks must be a JSON array.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise ValueError(f"Board contains too many tasks (max {MAX_IMPORT_TASKS}).")

    imported = Workspace(name=name, owner=owner)
    for item in raw_tasks:
        imported.add(_task_from_dict(item))
    return imported


@app.route("/")
def index():
    return _render_board()


@app.post("/tasks")
def add_task():
    title = (request.form.get("title") or "").strip()
    if not title:
        abort(400, "Task title is required.")
    if len(title) > MAX_TITLE_LENGTH:
        abort(400, f"Task title must be at most {MAX_TITLE_LENGTH} characters.")

    priority_raw = (request.form.get("priority") or Priority.MEDIUM.name).strip().upper()
    try:
        priority = Priority[priority_raw]
    except KeyError:
        abort(400, "Invalid priority.")

    due_raw = (request.form.get("due") or "").strip()
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            abort(400, "Invalid due date.")
    else:
        due = None

    tags_raw = request.form.get("tags") or ""
    tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    payload = json.dumps(_workspace_to_dict(workspace), indent=2)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name).strip("-").lower() or "taskboard"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Please select a board file to upload.", "error")
        return _render_board(400)

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        imported = _workspace_from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Invalid board file: expected UTF-8 JSON.", "error")
        return _render_board(400)
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return _render_board(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash(f"Loaded board '{workspace.name}' with {len(workspace.tasks)} task(s).", "success")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()