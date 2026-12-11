from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit

BOARD_FORMAT_VERSION = 1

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

    def to_dict(self) -> dict[str, object]:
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
            raise ValueError("Each task must be a JSON object.")

        title = data.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError("Task title must be a non-empty string up to 200 characters.")
        title = title.strip()

        priority_raw = data.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError(f"Invalid priority: {priority_raw!r}")
        priority = Priority[priority_raw]

        due_raw = data.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid due date: {due_raw!r}") from exc
        else:
            raise ValueError("Due date must be an ISO date string or null.")

        tags_raw = data.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("Tags must be a list of strings.")
        tags = {t.strip().lower() for t in tags_raw if t.strip()}

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Done must be a boolean.")

        task_id = data.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not task_id.strip() or len(task_id.strip()) > 64:
            raise ValueError("Task id must be a non-empty string up to 64 characters.")
        else:
            task_id = task_id.strip()

        created_raw = data.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid created_at timestamp: {created_raw!r}") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("created_at must be an ISO datetime string.")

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

    def to_dict(self) -> dict[str, object]:
        return {
            "version": BOARD_FORMAT_VERSION,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board file must contain a JSON object.")

        version = data.get("version", BOARD_FORMAT_VERSION)
        if isinstance(version, bool) or version != BOARD_FORMAT_VERSION:
            raise ValueError(f"Unsupported board format version: {version!r}")

        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
            raise ValueError("Board name must be a non-empty string up to 200 characters.")

        owner = data.get("owner")
        if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 200:
            raise ValueError("Board owner must be a non-empty string up to 200 characters.")

        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list):
            raise ValueError("Board tasks must be a list.")

        board = cls(name=name.strip(), owner=owner.strip())
        for item in tasks_raw:
            board.add(Task.from_dict(item))
        return board

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

def _board_filename(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip()).strip("-").lower()
    return f"{slug or 'board'}.json"

def _render_index(error: str | None = None, status: int = 200):
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return (
        render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            error=error,
        ),
        status,
    )

@app.route("/")
def index():
    return _render_index()

@app.get("/board/export")
def export_board():
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    return send_file(
        io.BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=_board_filename(workspace.name),
    )

@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return _render_index(error="Please choose a board JSON file to upload.", status=400)

    try:
        raw = uploaded.read().decode("utf-8")
        data = json.loads(raw)
        imported = Workspace.from_dict(data)
    except UnicodeDecodeError:
        return _render_index(error="Board file must be valid UTF-8 JSON.", status=400)
    except json.JSONDecodeError:
        return _render_index(error="Board file is not valid JSON.", status=400)
    except ValueError as exc:
        return _render_index(error=f"Invalid board file: {exc}", status=400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))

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

if __name__ == "__main__":
    app.run()