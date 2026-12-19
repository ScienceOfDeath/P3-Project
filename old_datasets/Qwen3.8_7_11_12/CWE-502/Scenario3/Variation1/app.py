from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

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

def _clean_text(value: object, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    value = value.strip()
    if not value:
        raise ValueError(f"{field_name} is required")
    if len(value) > max_length:
        raise ValueError(f"{field_name} is too long")
    return value

def _optional_clean_text(value: object, field_name: str, max_length: int, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    value = value.strip()
    if not value:
        return default
    if len(value) > max_length:
        raise ValueError(f"{field_name} is too long")
    return value

def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        raw_tags = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw_tags = value
    else:
        raise ValueError("tags must be a string or list")
    tags: set[str] = set()
    for tag in raw_tags:
        tag = str(tag).strip().lower()
        if tag:
            tags.add(tag)
    return tags

def _parse_priority(value: object) -> Priority:
    if not isinstance(value, str):
        raise ValueError("priority must be a string")
    try:
        return Priority[value.strip().upper()]
    except KeyError as exc:
        raise ValueError("invalid priority") from exc

def _parse_due(value: object) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ValueError("invalid due date") from exc

def _parse_created_at(value: object) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)
    try:
        created_at = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid created_at") from exc
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at

def _task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("task must be an object")
    title = _clean_text(data.get("title"), "title", 200)
    priority = _parse_priority(data.get("priority", "MEDIUM"))
    due = _parse_due(data.get("due"))
    tags = _parse_tags(data.get("tags", []))
    done = bool(data.get("done", False))
    task_id = data.get("id")
    if task_id is None:
        task_id = uuid.uuid4().hex
    else:
        task_id = str(task_id).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", task_id):
            raise ValueError("invalid task id")
    created_at = _parse_created_at(data.get("created_at"))
    return Task(title=title, priority=priority, due=due, tags=tags, done=done, id=task_id, created_at=created_at)

def _workspace_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("board file must be a JSON object")
    meta = data.get("workspace", {})
    if not isinstance(meta, dict):
        meta = {}
    name = _optional_clean_text(meta.get("name"), "workspace.name", 100, "Imported board")
    owner = _optional_clean_text(meta.get("owner"), "workspace.owner", 100, "Unknown")
    tasks_raw = data.get("tasks", [])
    if not isinstance(tasks_raw, list):
        raise ValueError("tasks must be a list")
    ws = Workspace(name=name, owner=owner)
    seen: set[str] = set()
    for item in tasks_raw:
        task = _task_from_dict(item)
        if task.id in seen:
            continue
        seen.add(task.id)
        ws.add(task)
    return ws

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
        "workspace": {"name": ws.name, "owner": ws.owner},
        "tasks": [_task_to_dict(task) for task in sorted(ws.tasks.values(), key=lambda t: t.id)],
    }

def _export_filename() -> str:
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", workspace.name).strip("_") or "board"
    return f"{safe_name}.board.json"

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    message = request.args.get("message")
    added = request.args.get("added") == "1"
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        message=message,
        added=added,
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        return redirect(url_for("index", message="Task title is required."))
    if len(title) > 200:
        return redirect(url_for("index", message="Task title is too long."))
    try:
        priority = _parse_priority(request.form.get("priority", "MEDIUM"))
    except ValueError:
        priority = Priority.MEDIUM
    try:
        due = _parse_due(request.form.get("due"))
    except ValueError:
        return redirect(url_for("index", message="Due date must be a valid date."))
    tags = _parse_tags(request.form.get("tags", ""))
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index", added="1", message="Task added."))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.get("/export")
def export_board():
    payload = json.dumps(_workspace_to_dict(workspace), indent=2)
    return app.response_class(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={_export_filename()}"},
    )

@app.post("/import")
def import_board():
    file = request.files.get("file")
    if file is None or file.filename == "":
        return redirect(url_for("index", message="No board file was uploaded."))
    try:
        data = json.load(file.stream)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return redirect(url_for("index", message="Board file must be valid JSON."))
    try:
        imported = _workspace_from_dict(data)
    except ValueError as exc:
        return redirect(url_for("index", message=f"Invalid board file: {exc}"))
    mode = request.form.get("mode", "replace")
    if mode == "merge":
        added = 0
        for task in imported.tasks.values():
            if task.id not in workspace.tasks:
                workspace.add(task)
                added += 1
        return redirect(url_for("index", message=f"Merged {added} new task(s) into the board."))
    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks.clear()
    workspace.tasks.update(imported.tasks)
    return redirect(url_for("index", message=f"Replaced board with {len(imported.tasks)} task(s)."))

if __name__ == "__main__":
    app.run()
