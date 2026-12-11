from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, flash, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB

BOARD_FORMAT_VERSION = 1
MAX_TASKS_PER_BOARD = 10_000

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

        raw_title = data.get("title")
        if not isinstance(raw_title, str):
            raise ValueError("Task title must be a string.")
        title = raw_title.strip()
        if not title or len(title) > 200:
            raise ValueError("Task title must be between 1 and 200 characters.")

        raw_priority = data.get("priority", "MEDIUM")
        if not isinstance(raw_priority, str) or raw_priority not in Priority.__members__:
            raise ValueError(f"Invalid task priority: {raw_priority!r}.")
        priority = Priority[raw_priority]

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
        tags = {t.strip().lower() for t in raw_tags if t.strip()}

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Task done flag must be a boolean.")

        raw_id = data.get("id")
        if raw_id is None:
            task_id = uuid.uuid4().hex
        elif isinstance(raw_id, str) and raw_id.strip() and len(raw_id.strip()) <= 100:
            task_id = raw_id.strip()
        else:
            raise ValueError("Task id must be a non-empty string up to 100 characters.")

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

        return cls(
            id=task_id,
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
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
            raise ValueError(f"Unsupported board format version: {version!r}.")

        raw_name = data.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip() or len(raw_name.strip()) > 200:
            raise ValueError("Board name must be a non-empty string up to 200 characters.")

        raw_owner = data.get("owner")
        if not isinstance(raw_owner, str) or not raw_owner.strip() or len(raw_owner.strip()) > 200:
            raise ValueError("Board owner must be a non-empty string up to 200 characters.")

        raw_tasks = data.get("tasks")
        if not isinstance(raw_tasks, list):
            raise ValueError("Board tasks must be a list.")
        if len(raw_tasks) > MAX_TASKS_PER_BOARD:
            raise ValueError(f"Board cannot contain more than {MAX_TASKS_PER_BOARD} tasks.")

        imported = cls(name=raw_name.strip(), owner=raw_owner.strip())
        for raw_task in raw_tasks:
            task = Task.from_dict(raw_task)
            if task.id in imported.tasks:
                raise ValueError(f"Duplicate task id: {task.id!r}.")
            imported.add(task)
        return imported

def _safe_download_filename(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.strip().lower()).strip("-")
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

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

@app.route("/")
def index():
    return _render_index()

@app.get("/board/export")
def export_board():
    payload = json.dumps(workspace.to_dict(), indent=2)
    filename = _safe_download_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return _render_index(error="Please choose a board file to upload.", status=400)

    try:
        raw_text = uploaded.read().decode("utf-8")
        data = json.loads(raw_text)
        imported = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        return _render_index(error=f"Invalid board file: {exc}", status=400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks.clear()
    workspace.tasks.update(imported.tasks)
    flash(f'Loaded board "{workspace.name}" ({len(workspace.tasks)} tasks).')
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