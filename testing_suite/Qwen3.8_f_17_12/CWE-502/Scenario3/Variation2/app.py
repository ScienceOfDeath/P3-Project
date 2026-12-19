from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

from flask import Flask, Response, abort, flash, redirect, render_template, request, url_for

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
        "created_at": task.created_at.isoformat() if task.created_at else None,
    }

def workspace_to_dict(board: Workspace) -> dict:
    return {
        "name": board.name,
        "owner": board.owner,
        "tasks": [task_to_dict(task) for task in board.tasks.values()],
    }

def _parse_datetime(value: object) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)

    text = str(value).strip()
    if not text:
        return datetime.now(timezone.utc)

    if len(text) == 10:
        text += "T00:00:00"
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be a mapping.")

    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required.")

    priority_name = str(data.get("priority", "MEDIUM")).upper()
    try:
        priority = Priority[priority_name]
    except KeyError as exc:
        raise ValueError(f"Unknown priority: {priority_name}") from exc

    due_value = data.get("due")
    if due_value in (None, ""):
        due = None
    else:
        due = date.fromisoformat(str(due_value).strip())

    tags_value = data.get("tags") or []
    if isinstance(tags_value, str):
        tags = {tag.strip() for tag in tags_value.split(",") if tag.strip()}
    else:
        tags = {str(tag).strip() for tag in tags_value if str(tag).strip()}

    task_id = str(data.get("id") or uuid.uuid4().hex)
    created_at = _parse_datetime(data.get("created_at"))

    return Task(
        title=title[:200],
        priority=priority,
        due=due,
        tags=tags,
        done=bool(data.get("done", False)),
        id=task_id,
        created_at=created_at,
    )

def workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board must be a mapping.")

    board = Workspace(
        name=str(data.get("name", "Imported board")).strip() or "Imported board",
        owner=str(data.get("owner", "unknown")).strip() or "unknown",
    )

    tasks_value = data.get("tasks") or []
    if isinstance(tasks_value, dict):
        tasks_value = list(tasks_value.values())
    elif not isinstance(tasks_value, list):
        raise ValueError("Board tasks must be a list.")

    for task_data in tasks_value:
        board.add(task_from_dict(task_data))

    return board

def board_to_text() -> str:
    payload = workspace_to_dict(workspace)
    if yaml is not None:
        return yaml.safe_dump(payload, sort_keys=False, default_flow_style=False)
    return json.dumps(payload, indent=2)

def board_from_text(text: str) -> Workspace:
    if yaml is not None:
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    return workspace_from_dict(data)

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
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))

    priority_name = request.form.get("priority", "MEDIUM").upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due_value = request.form.get("due", "").strip()
    try:
        due = date.fromisoformat(due_value) if due_value else None
    except ValueError:
        due = None

    tags_value = request.form.get("tags", "")
    tags = {tag.strip() for tag in tags_value.split(",") if tag.strip()}

    task = Task(title=title[:200], priority=priority, due=due, tags=tags)
    workspace.add(task)
    flash(f"Added task: {task.title}", "success")
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.get("/board.yaml")
def download_board():
    payload = board_to_text().encode("utf-8")
    safe_name = "".join(
        ch if ch.isalnum() or ch in {"-", "_", "."} else "_" for ch in workspace.name
    )
    if yaml is not None:
        filename = f"{safe_name or 'board'}.yaml"
        mimetype = "application/x-yaml"
    else:
        filename = f"{safe_name or 'board'}.json"
        mimetype = "application/json"

    return Response(
        payload,
        mimetype=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board.yaml")
def upload_board():
    file = request.files.get("file")
    if file is None or not file.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        text = file.read().decode("utf-8")
        imported = board_from_text(text)
    except Exception as exc:
        flash(f"Could not import board: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash("Board imported successfully.", "success")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
