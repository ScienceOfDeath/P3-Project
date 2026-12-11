from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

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
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB upload limit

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

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title","").strip()
    if not title or len(title) > 200:
        abort(400)
    
    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags","").split(",") if t.strip()}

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


def _safe_export_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name.strip().lower()).strip("-")
    return f"{slug or 'board'}.json"


def serialize_workspace(ws: Workspace) -> dict[str, Any]:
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


def deserialize_workspace(data: Any) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board data must be a JSON object.")

    version = data.get("version", 1)
    if type(version) is not int or version != 1:
        raise ValueError("Unsupported board file version.")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise ValueError("Board 'name' must be a non-empty string (max 200 chars).")

    owner = data.get("owner")
    if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 200:
        raise ValueError("Board 'owner' must be a non-empty string (max 200 chars).")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list) or len(raw_tasks) > 10000:
        raise ValueError("Board 'tasks' must be a list of at most 10000 items.")

    new_workspace = Workspace(name=name.strip(), owner=owner.strip())
    for item in raw_tasks:
        if not isinstance(item, dict):
            raise ValueError("Each task must be a JSON object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError("Task 'title' must be a non-empty string (max 200 chars).")

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError("Task 'priority' must be LOW, MEDIUM, or HIGH.")
        priority = Priority[priority_raw]

        due_raw = item.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError("Task 'due' must be an ISO date (YYYY-MM-DD).") from exc
        else:
            raise ValueError("Task 'due' must be an ISO date string or null.")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("Task 'tags' must be a list of strings.")
        tags = {t.strip().lower() for t in tags_raw if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Task 'done' must be a boolean.")

        task_id_raw = item.get("id")
        if task_id_raw is None:
            task_id = uuid.uuid4().hex
        elif isinstance(task_id_raw, str) and task_id_raw.strip() and len(task_id_raw.strip()) <= 64:
            task_id = task_id_raw.strip()
        else:
            raise ValueError("Task 'id' must be a non-empty string (max 64 chars).")

        if task_id in new_workspace.tasks:
            raise ValueError(f"Duplicate task id: {task_id}")

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError("Task 'created_at' must be an ISO datetime string.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("Task 'created_at' must be an ISO datetime string.")

        new_workspace.add(
            Task(
                title=title.strip(),
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                id=task_id,
                created_at=created_at,
            )
        )

    return new_workspace


@app.get("/board/export")
def export_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    filename = _safe_export_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        abort(400, description="No board file uploaded.")

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        imported = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        abort(400, description=f"Invalid board file: {exc}")

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash(f"Imported board '{workspace.name}' ({len(workspace.tasks)} tasks).")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()