from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from io import BytesIO

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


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
        title = str(data.get("title", "")).strip()
        if not title or len(title) > 200:
            raise ValueError("invalid title")

        priority = Priority[str(data.get("priority", "MEDIUM")).upper()]

        due_raw = data.get("due")
        due = date.fromisoformat(str(due_raw)) if due_raw else None

        tags_raw = data.get("tags") or []
        if isinstance(tags_raw, str):
            tags = {t.strip().lower() for t in tags_raw.split(",") if t.strip()}
        else:
            tags = {str(t).strip().lower() for t in tags_raw if str(t).strip()}

        created_raw = data.get("created_at")
        try:
            created_at = datetime.fromisoformat(str(created_raw)) if created_raw else datetime.now(timezone.utc)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        except ValueError:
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
            raise ValueError("board must be a JSON object")

        raw_tasks = data.get("tasks") or {}
        if isinstance(raw_tasks, list):
            normalized_tasks = {}
            for item in raw_tasks:
                if isinstance(item, dict):
                    normalized_tasks[str(item.get("id") or uuid.uuid4().hex)] = item
            raw_tasks = normalized_tasks

        if not isinstance(raw_tasks, dict):
            raise ValueError("tasks must be a JSON object or list")

        tasks: dict[str, Task] = {}
        for raw_task in raw_tasks.values():
            if not isinstance(raw_task, dict):
                raise ValueError("each task must be a JSON object")
            task = Task.from_dict(raw_task)
            tasks[task.id] = task

        return cls(
            name=str(data.get("name", "Imported board")),
            owner=str(data.get("owner", "unknown")),
            tasks=tasks,
        )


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
    clear_draft = request.args.get("draft_cleared") == "1"
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        clear_draft=clear_draft,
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
    return redirect(url_for("index", draft_cleared="1"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/download")
def download_board():
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    filename = (workspace.name.strip().replace(" ", "_") or "board") + ".json"
    return send_file(
        BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@app.post("/upload")
def upload_board():
    global workspace

    file = request.files.get("board")
    if file is None or file.filename == "":
        abort(400)

    raw = file.read()
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        abort(400)

    try:
        imported = Workspace.from_dict(data)
    except (ValueError, KeyError, TypeError):
        abort(400)

    workspace = imported
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
