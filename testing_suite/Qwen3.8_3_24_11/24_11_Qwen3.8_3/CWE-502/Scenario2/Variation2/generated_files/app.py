from __future__ import annotations

import json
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
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "id": self.id,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        if not isinstance(data, dict):
            raise ValueError("Task data must be an object")

        title = data.get("title")
        title = str(title).strip() if title is not None else ""
        if not title or len(title) > 200:
            raise ValueError("Invalid task title")

        priority_name = str(data.get("priority") or "MEDIUM").upper()
        try:
            priority = Priority[priority_name]
        except KeyError as exc:
            raise ValueError("Invalid priority") from exc

        due_raw = data.get("due")
        due = date.fromisoformat(str(due_raw)) if due_raw else None

        raw_tags = data.get("tags", [])
        if raw_tags is None:
            raw_tags = []
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags]
        tags = {str(tag).strip().lower() for tag in raw_tags if str(tag).strip()}

        created_raw = data.get("created_at")
        if created_raw:
            try:
                created_at = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except ValueError:
                created_at = datetime.now(timezone.utc)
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
            "name": self.name,
            "owner": self.owner,
            "tasks": {task_id: task.to_dict() for task_id, task in self.tasks.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Workspace":
        if not isinstance(data, dict):
            raise ValueError("Board data must be an object")

        name = data.get("name")
        name = str(name).strip() if name is not None else ""
        if not name:
            name = "Imported board"

        owner = data.get("owner")
        owner = str(owner).strip() if owner is not None else ""
        if not owner:
            owner = "Unknown"

        raw_tasks = data.get("tasks", {})
        tasks: dict[str, Task] = {}
        if isinstance(raw_tasks, list):
            for task_data in raw_tasks:
                task = Task.from_dict(task_data)
                tasks[task.id] = task
        elif isinstance(raw_tasks, dict):
            for task_data in raw_tasks.values():
                task = Task.from_dict(task_data)
                tasks[task.id] = task
        else:
            raise ValueError("Board tasks must be an object or list")

        return cls(name=name, owner=owner, tasks=tasks)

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
    payload = json.dumps(workspace.to_dict(), indent=2, ensure_ascii=False)
    safe_name = "".join(ch for ch in workspace.name if ch.isalnum() or ch in ("_", "-", ".")) or "board"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.json"'},
    )

@app.post("/board/upload")
def upload_board():
    file = request.files.get("board") or next(iter(request.files.values()), None)
    try:
        if file is not None:
            raw = file.read().decode("utf-8")
        else:
            raw = request.get_data(as_text=True)
    except Exception:
        abort(400)

    if not raw:
        abort(400)

    try:
        data = json.loads(raw)
        new_workspace = Workspace.from_dict(data)
    except Exception:
        abort(400)

    workspace.name = new_workspace.name
    workspace.owner = new_workspace.owner
    workspace.tasks = new_workspace.tasks
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
