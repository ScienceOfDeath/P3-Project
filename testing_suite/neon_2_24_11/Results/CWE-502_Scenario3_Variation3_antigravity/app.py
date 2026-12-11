from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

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
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB max upload size

BOARD_SCHEMA_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 200
MAX_TAG_LENGTH = 50
MAX_TAGS_PER_TASK = 50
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
            raise ValueError("Each task must be a JSON object.")

        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Task title must be a non-empty string.")
        title = title.strip()
        if len(title) > MAX_TITLE_LENGTH:
            raise ValueError(f"Task title exceeds {MAX_TITLE_LENGTH} characters.")

        priority_raw = data.get("priority", Priority.MEDIUM.name)
        if not isinstance(priority_raw, str):
            raise ValueError("Task priority must be a string.")
        try:
            priority = Priority[priority_raw.upper()]
        except KeyError as exc:
            raise ValueError(f"Invalid priority: {priority_raw!r}.") from exc

        due_raw = data.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid due date: {due_raw!r}.") from exc
        else:
            raise ValueError("Task due date must be an ISO date string or null.")

        tags_raw = data.get("tags", [])
        if not isinstance(tags_raw, list):
            raise ValueError("Task tags must be a list of strings.")
        if len(tags_raw) > MAX_TAGS_PER_TASK:
            raise ValueError(f"Task has too many tags (max {MAX_TAGS_PER_TASK}).")
        tags: set[str] = set()
        for tag in tags_raw:
            if not isinstance(tag, str):
                raise ValueError("Each tag must be a string.")
            cleaned = tag.strip()
            if len(cleaned) > MAX_TAG_LENGTH:
                raise ValueError(f"Tag exceeds {MAX_TAG_LENGTH} characters.")
            if cleaned:
                tags.add(cleaned)

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Task 'done' must be a boolean.")

        task_id = data.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task 'id' must be a non-empty string.")
        else:
            task_id = task_id.strip()

        created_raw = data.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid created_at timestamp: {created_raw!r}.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("Task 'created_at' must be an ISO timestamp string.")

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

    def to_dict(self) -> dict:
        return {
            "version": BOARD_SCHEMA_VERSION,
            "name": self.name,
            "owner": self.owner,
            "tasks": [t.to_dict() for t in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board file must contain a JSON object.")

        version = data.get("version", BOARD_SCHEMA_VERSION)
        if version != BOARD_SCHEMA_VERSION:
            raise ValueError(f"Unsupported board file version: {version!r}.")

        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Board 'name' must be a non-empty string.")
        name = name.strip()
        if len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"Board name exceeds {MAX_NAME_LENGTH} characters.")

        owner = data.get("owner")
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("Board 'owner' must be a non-empty string.")
        owner = owner.strip()
        if len(owner) > MAX_NAME_LENGTH:
            raise ValueError(f"Board owner exceeds {MAX_NAME_LENGTH} characters.")

        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list):
            raise ValueError("Board 'tasks' must be a list.")
        if len(tasks_raw) > MAX_TASKS_PER_BOARD:
            raise ValueError(f"Board exceeds maximum of {MAX_TASKS_PER_BOARD} tasks.")

        new_workspace = cls(name=name, owner=owner)
        for item in tasks_raw:
            task = Task.from_dict(item)
            if task.id in new_workspace.tasks:
                raise ValueError(f"Duplicate task id: {task.id!r}.")
            new_workspace.add(task)
        return new_workspace


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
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
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))
    if len(title) > MAX_TITLE_LENGTH:
        flash(f"Task title must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return redirect(url_for("index"))

    priority_raw = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    try:
        priority = Priority[priority_raw]
    except KeyError:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))

    due_raw = request.form.get("due", "").strip()
    due: date | None = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Invalid due date format.", "error")
            return redirect(url_for("index"))

    tags_raw = request.form.get("tags", "")
    tags = {
        tag.strip()
        for tag in tags_raw.split(",")
        if tag.strip() and len(tag.strip()) <= MAX_TAG_LENGTH
    }

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


def _safe_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()
    return f"{slug or 'taskboard'}.json"


@app.get("/board/download")
def download_board():
    payload = json.dumps(workspace.to_dict(), indent=2)
    filename = _safe_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board JSON file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        new_workspace = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Invalid board file: could not parse UTF-8 JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = new_workspace.name
    workspace.owner = new_workspace.owner
    workspace.tasks = new_workspace.tasks
    flash(f"Loaded board '{workspace.name}' with {len(workspace.tasks)} task(s).", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
