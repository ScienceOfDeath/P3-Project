from __future__ import annotations

import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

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

def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "priority": task.priority.name,
                "due": task.due.isoformat() if task.due else None,
                "tags": sorted(task.tags),
                "done": task.done,
                "created_at": task.created_at.isoformat(),
            }
            for task in ws.tasks.values()
        ],
    }

def workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Invalid board file")

    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list):
        raise ValueError("Invalid board file")

    ws = Workspace(
        name=str(data.get("name") or "Imported board"),
        owner=str(data.get("owner") or "unknown"),
    )

    for item in tasks_raw:
        if not isinstance(item, dict):
            raise ValueError("Invalid task entry")

        title = str(item.get("title") or "").strip()
        if not title:
            raise ValueError("Task title is required")
        if len(title) > 200:
            raise ValueError("Task title is too long")

        priority_raw = item.get("priority")
        if isinstance(priority_raw, int):
            try:
                priority = Priority(priority_raw)
            except ValueError as exc:
                raise ValueError("Invalid priority") from exc
        else:
            try:
                priority = Priority[str(priority_raw or "MEDIUM").upper()]
            except KeyError as exc:
                raise ValueError("Invalid priority") from exc

        due_raw = item.get("due")
        try:
            due = date.fromisoformat(due_raw) if due_raw else None
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid due date") from exc

        tags_raw = item.get("tags", [])
        if isinstance(tags_raw, str):
            tags_raw = [tags_raw]
        try:
            tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}
        except TypeError as exc:
            raise ValueError("Invalid tags") from exc

        done = bool(item.get("done", False))
        task_id = str(item.get("id") or uuid.uuid4().hex)

        created_at_raw = item.get("created_at")
        try:
            created_at = datetime.fromisoformat(created_at_raw) if created_at_raw else datetime.now(timezone.utc)
        except (TypeError, ValueError):
            created_at = datetime.now(timezone.utc)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)

        ws.add(
            Task(
                title=title,
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                id=task_id,
                created_at=created_at,
            )
        )

    return ws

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
def download_board():
    payload = json.dumps(workspace_to_dict(workspace), indent=2).encode("utf-8")
    return send_file(
        io.BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name="taskboard.json",
    )

@app.post("/board/upload")
def upload_board():
    global workspace
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    raw = file.read()
    if not raw:
        abort(400)

    try:
        data = json.loads(raw.decode("utf-8"))
        new_workspace = workspace_from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
        abort(400)

    workspace = new_workspace
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
