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
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        title = str(data.get("title", "")).strip()
        if not title or len(title) > 200:
            raise ValueError("Invalid task title")

        priority = Priority[str(data.get("priority", "MEDIUM"))]

        due_raw = data.get("due")
        due = date.fromisoformat(str(due_raw)) if due_raw else None

        tags_raw = data.get("tags", [])
        if isinstance(tags_raw, str):
            tags_raw = [tags_raw]
        tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

        created_raw = data.get("created_at")
        if created_raw:
            created_raw = str(created_raw)
            if created_raw.endswith("Z"):
                created_raw = created_raw[:-1] + "+00:00"
            created_at = datetime.fromisoformat(created_raw)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            created_at = datetime.now(timezone.utc)

        return cls(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=bool(data.get("done", False)),
            id=str(data.get("id") or uuid.uuid4().hex),
            created_at=created_at,
        )

@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

    def to_dict(self) -> dict:
        return {
            "format": "taskboard",
            "version": 1,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Workspace":
        workspace = cls(
            name=str(data.get("name", "Imported board")),
            owner=str(data.get("owner", "Unknown")),
        )
        for task_data in data.get("tasks", []):
            workspace.add(Task.from_dict(task_data))
        return workspace

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

def _board_filename() -> str:
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", workspace.name).strip("._")
    return f"{safe_name or 'board'}.taskboard.json"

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
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={_board_filename()}"},
    )

@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    try:
        data = json.loads(file.read().decode("utf-8"))
        if not isinstance(data, dict):
            abort(400)
        imported = Workspace.from_dict(data)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks.clear()
    for task in imported.tasks.values():
        workspace.add(task)

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
