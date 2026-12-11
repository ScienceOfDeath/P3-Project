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
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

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
    def from_dict(cls, data: object) -> Task:
        if not isinstance(data, dict):
            raise ValueError("Task entry must be an object.")

        title_raw = data.get("title")
        if not isinstance(title_raw, str):
            raise ValueError("Task title must be a string.")
        title = title_raw.strip()
        if not title or len(title) > 200:
            raise ValueError("Task title must be 1-200 characters.")

        priority_raw = data.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str):
            raise ValueError("Task priority must be a string.")
        try:
            priority = Priority[priority_raw]
        except KeyError as exc:
            raise ValueError(f"Unknown priority: {priority_raw}") from exc

        due_raw = data.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            due = date.fromisoformat(due_raw)
        else:
            raise ValueError("Task due date must be an ISO date string or null.")

        tags_raw = data.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("Task tags must be a list of strings.")
        tags = {t.strip().lower() for t in tags_raw if t.strip()}

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Task done flag must be a boolean.")

        task_id_raw = data.get("id")
        if task_id_raw is None:
            task_id = uuid.uuid4().hex
        elif isinstance(task_id_raw, str) and 0 < len(task_id_raw.strip()) <= 100:
            task_id = task_id_raw.strip()
        else:
            raise ValueError("Task id must be a non-empty string.")

        created_raw = data.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            created_at = datetime.fromisoformat(created_raw)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("Task created_at must be an ISO datetime string.")

        return cls(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
            id=task_id,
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
            "version": 1,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board data must be a JSON object.")

        version = data.get("version", 1)
        if isinstance(version, bool) or version != 1:
            raise ValueError("Unsupported board format version.")

        name_raw = data.get("name")
        owner_raw = data.get("owner")
        if not isinstance(name_raw, str) or not name_raw.strip() or len(name_raw.strip()) > 200:
            raise ValueError("Board name must be a non-empty string.")
        if not isinstance(owner_raw, str) or not owner_raw.strip() or len(owner_raw.strip()) > 200:
            raise ValueError("Board owner must be a non-empty string.")

        tasks_raw = data.get("tasks", [])
        if not isinstance(tasks_raw, list):
            raise ValueError("Board tasks must be a list.")

        ws = cls(name=name_raw.strip(), owner=owner_raw.strip())
        for item in tasks_raw:
            ws.add(Task.from_dict(item))
        return ws

    def replace_with(self, other: Workspace) -> None:
        self.name = other.name
        self.owner = other.owner
        self.tasks = dict(other.tasks)

def _export_filename(board_name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", board_name.strip().lower()).strip("-")
    return f"{slug or 'board'}.json"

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

@app.get("/board/export")
def export_board():
    payload = json.dumps(workspace.to_dict(), indent=2)
    filename = _export_filename(workspace.name)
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
        raw_text = uploaded.read().decode("utf-8")
        data = json.loads(raw_text)
        imported = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        abort(400, description=f"Invalid board file: {exc}")

    workspace.replace_with(imported)
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()