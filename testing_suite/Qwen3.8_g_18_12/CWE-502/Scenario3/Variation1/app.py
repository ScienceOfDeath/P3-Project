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
        if not isinstance(data, dict):
            raise ValueError("task must be an object")

        title = str(data.get("title", "")).strip()
        if not title:
            raise ValueError("task title is required")

        priority_name = str(data.get("priority", Priority.MEDIUM.name)).strip().upper()
        priority = Priority[priority_name]

        due_raw = str(data.get("due") or "").strip()
        due = date.fromisoformat(due_raw) if due_raw else None

        tags_raw = data.get("tags") or []
        if isinstance(tags_raw, str):
            tags_raw = [tags_raw]
        tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

        done = bool(data.get("done", False))
        task_id = str(data.get("id") or uuid.uuid4().hex)

        created_raw = str(data.get("created_at") or "").strip()
        if created_raw:
            created_at = datetime.fromisoformat(created_raw)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            created_at = datetime.now(timezone.utc)

        return cls(
            title=title[:200],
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
        tasks = sorted(
            self.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return {
            "version": 1,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in tasks],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Workspace":
        if not isinstance(data, dict):
            raise ValueError("workspace must be an object")

        name = str(data.get("name") or "Imported board").strip() or "Imported board"
        owner = str(data.get("owner") or "Unknown").strip() or "Unknown"

        tasks: dict[str, Task] = {}
        for item in data.get("tasks") or []:
            task = Task.from_dict(item)
            tasks[task.id] = task

        return cls(name=name, owner=owner, tasks=tasks)


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def _safe_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return slug or "taskboard"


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
    title = (request.form.get("title") or "").strip()
    if not title:
        abort(400)

    priority_name = (request.form.get("priority") or Priority.MEDIUM.name).strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due_raw = (request.form.get("due") or "").strip()
    due = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            abort(400)

    tags_raw = (request.form.get("tags") or "").strip()
    tags: set[str] = set()
    if tags_raw:
        tags = {tag.strip().lower() for tag in tags_raw.split(",") if tag.strip()}

    task = Task(title=title[:200], priority=priority, due=due, tags=tags)
    workspace.add(task)
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    payload = workspace.to_dict()
    data = json.dumps(payload, indent=2).encode("utf-8")
    filename = f"{_safe_filename(workspace.name)}.json"
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/board/download")
def download_board():
    return export_board()


@app.post("/board/import")
def import_board():
    file = request.files.get("board") or request.files.get("file") or request.files.get("tasks")
    if file is not None and file.filename:
        raw = file.read()
    else:
        raw = request.get_data()

    if not raw:
        abort(400)

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        abort(400)

    try:
        imported = Workspace.from_dict(data)
    except (KeyError, ValueError, TypeError, AttributeError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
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
