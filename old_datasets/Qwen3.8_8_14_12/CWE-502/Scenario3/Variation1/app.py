from __future__ import annotations

import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


def _parse_date(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return date.fromisoformat(text)


def _parse_datetime(value):
    text = str(value).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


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
            raise ValueError("Task data must be an object")

        title = str(data.get("title", "")).strip()[:200]
        if not title:
            raise ValueError("Task title is required")

        priority_name = str(data.get("priority", "MEDIUM")).strip().upper()
        try:
            priority = Priority[priority_name]
        except KeyError as exc:
            raise ValueError(f"Unknown priority: {priority_name}") from exc

        due = _parse_date(data.get("due"))

        created_at = datetime.now(timezone.utc)
        if data.get("created_at"):
            created_at = _parse_datetime(data.get("created_at"))

        raw_tags = data.get("tags", [])
        if raw_tags is None:
            raw_tags = []
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags]
        tags = {str(tag).strip() for tag in raw_tags if str(tag).strip()}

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
        tasks = sorted(
            self.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        return {
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in tasks],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Workspace":
        if not isinstance(data, dict):
            raise ValueError("Board data must be an object")

        raw_tasks = data.get("tasks", [])
        if raw_tasks is None:
            raw_tasks = []
        if isinstance(raw_tasks, dict):
            raw_tasks = list(raw_tasks.values())

        tasks: dict[str, Task] = {}
        for task_data in raw_tasks:
            task = Task.from_dict(task_data)
            tasks[task.id] = task

        return cls(
            name=str(data.get("name", "Imported board")).strip()[:100] or "Imported board",
            owner=str(data.get("owner", "Imported")).strip()[:100] or "Imported",
            tasks=tasks,
        )


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def _priority_names() -> set[str]:
    return {priority.name for priority in Priority}


def _get_draft() -> dict:
    draft = session.get("task_draft")
    if not isinstance(draft, dict):
        draft = {}

    priority = str(draft.get("priority", "MEDIUM")).strip().upper()
    if priority not in _priority_names():
        priority = "MEDIUM"

    return {
        "title": str(draft.get("title", "")).strip()[:200],
        "priority": priority,
        "due": str(draft.get("due", "")).strip(),
        "tags": str(draft.get("tags", "")).strip()[:200],
    }


def _sanitize_draft(data: dict) -> dict:
    priority = str(data.get("priority", "MEDIUM")).strip().upper()
    if priority not in _priority_names():
        priority = "MEDIUM"

    due = str(data.get("due", "")).strip()
    if due:
        try:
            date.fromisoformat(due)
        except ValueError:
            due = ""

    return {
        "title": str(data.get("title", "")).strip()[:200],
        "priority": priority,
        "due": due,
        "tags": str(data.get("tags", "")).strip()[:200],
    }


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda task: (task.done, -task.priority.value, task.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=_get_draft(),
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()[:200]
    if not title:
        return redirect(url_for("index"))

    priority_name = request.form.get("priority", "MEDIUM").strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due = None
    due_str = request.form.get("due", "").strip()
    if due_str:
        try:
            due = date.fromisoformat(due_str)
        except ValueError:
            due = None

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    session.pop("task_draft", None)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.post("/draft")
def save_draft():
    data = request.get_json(silent=True)
    if data is None:
        data = request.form.to_dict()
    if not isinstance(data, dict):
        data = {}

    draft = _sanitize_draft(data)
    if any(draft.values()):
        session["task_draft"] = draft
    else:
        session.pop("task_draft", None)
    return jsonify({"ok": True})


@app.delete("/draft")
def clear_draft():
    session.pop("task_draft", None)
    return jsonify({"ok": True})


@app.get("/board/export")
def export_board():
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    safe_name = (
        "".join(char if char.isalnum() or char in "-_" else "-" for char in workspace.name.strip())
        or "board"
    )
    return send_file(
        io.BytesIO(payload),
        as_attachment=True,
        download_name=f"{safe_name}.json",
        mimetype="application/json",
    )


@app.post("/board/import")
def import_board():
    file = request.files.get("board")
    if file is None:
        abort(400)

    try:
        data = json.loads(file.read())
        imported = Workspace.from_dict(data)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        abort(400)

    mode = request.form.get("mode", "merge").strip().lower()
    if mode == "replace":
        workspace.name = imported.name
        workspace.owner = imported.owner
        workspace.tasks.clear()
        workspace.tasks.update(imported.tasks)
    else:
        for task in imported.tasks.values():
            workspace.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
