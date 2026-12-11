from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MiB max upload size

BOARD_SCHEMA_VERSION = 1
MAX_TASKS = 10_000
VALID_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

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

def serialize_workspace(ws: Workspace) -> dict:
    return {
        "version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "priority": t.priority.name,
                "due": t.due.isoformat() if t.due else None,
                "tags": sorted(t.tags),
                "done": t.done,
                "created_at": t.created_at.isoformat(),
            }
            for t in ws.tasks.values()
        ],
    }

def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board data must be a JSON object.")

    version = data.get("version", BOARD_SCHEMA_VERSION)
    if isinstance(version, bool) or version != BOARD_SCHEMA_VERSION:
        raise ValueError("Unsupported board schema version.")

    name = data.get("name")
    owner = data.get("owner")
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= 200):
        raise ValueError("Invalid workspace name.")
    if not isinstance(owner, str) or not (1 <= len(owner.strip()) <= 200):
        raise ValueError("Invalid workspace owner.")

    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list) or len(tasks_raw) > MAX_TASKS:
        raise ValueError("Invalid tasks list.")

    new_ws = Workspace(name=name.strip(), owner=owner.strip())
    for item in tasks_raw:
        if not isinstance(item, dict):
            raise ValueError("Each task must be a JSON object.")

        title = item.get("title")
        if not isinstance(title, str) or not (1 <= len(title.strip()) <= 200):
            raise ValueError("Invalid task title.")

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError("Invalid task priority.")
        priority = Priority[priority_raw]

        due_raw = item.get("due")
        if due_raw is None:
            due = None
        elif isinstance(due_raw, str):
            due = date.fromisoformat(due_raw)
        else:
            raise ValueError("Invalid task due date.")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("Invalid task tags.")
        tags = {t.strip().lower() for t in tags_raw if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Invalid task done flag.")

        task_id = item.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not VALID_TASK_ID_RE.match(task_id):
            raise ValueError("Invalid task id.")
        if task_id in new_ws.tasks:
            raise ValueError("Duplicate task id.")

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            created_at = datetime.fromisoformat(created_raw)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("Invalid task created_at timestamp.")

        new_ws.add(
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

    return new_ws

@app.get("/board/export")
def export_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )

@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        abort(400)

    try:
        raw = uploaded.read().decode("utf-8")
        data = json.loads(raw)
        imported = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()