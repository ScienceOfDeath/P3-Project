from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

_base_dir = os.path.dirname(os.path.abspath(__file__))
_template_folder = "templates"
for _candidate in ("templates", "Templates"):
    if os.path.isdir(os.path.join(_base_dir, _candidate)):
        _template_folder = _candidate
        break

app = Flask(__name__, template_folder=_template_folder)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


def _parse_datetime(value: str) -> datetime:
    normalized = value.strip().replace("Z", "+00:00")
    if " " in normalized and "T" not in normalized:
        normalized = normalized.replace(" ", "T", 1)
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        try:
            parsed = datetime.combine(
                date.fromisoformat(value.strip()),
                datetime.min.time(),
                tzinfo=timezone.utc,
            )
        except ValueError as exc:
            raise ValueError("Invalid datetime") from exc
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
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "id": self.id,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict, task_id: str | None = None) -> "Task":
        if not isinstance(data, dict):
            raise ValueError("Task must be an object")

        title = data.get("title")
        if title is None:
            title = ""
        if not isinstance(title, str):
            title = str(title)
        title = title.strip()
        if not title:
            raise ValueError("Task title is required")

        priority_raw = data.get("priority")
        if priority_raw is None:
            priority_raw = "MEDIUM"
        if isinstance(priority_raw, bool):
            raise ValueError("Invalid task priority")
        if isinstance(priority_raw, int):
            try:
                priority = Priority(priority_raw)
            except ValueError as exc:
                raise ValueError("Invalid task priority") from exc
        elif isinstance(priority_raw, float) and priority_raw.is_integer():
            try:
                priority = Priority(int(priority_raw))
            except ValueError as exc:
                raise ValueError("Invalid task priority") from exc
        elif isinstance(priority_raw, str):
            priority_str = priority_raw.strip()
            if priority_str.isdigit():
                try:
                    priority = Priority(int(priority_str))
                except ValueError as exc:
                    raise ValueError("Invalid task priority") from exc
            else:
                try:
                    priority = Priority[priority_str.upper()]
                except KeyError as exc:
                    raise ValueError("Invalid task priority") from exc
        else:
            raise ValueError("Invalid task priority")

        due_raw = data.get("due")
        due = None
        if due_raw not in (None, ""):
            if not isinstance(due_raw, str):
                raise ValueError("Task due date must be an ISO date string")
            try:
                due = date.fromisoformat(due_raw.strip())
            except ValueError as exc:
                raise ValueError("Invalid task due date") from exc

        tags_raw = data.get("tags")
        if tags_raw is None:
            tags_raw = []
        elif isinstance(tags_raw, str):
            tags_raw = [part for part in tags_raw.split(",")]
        elif not isinstance(tags_raw, list):
            raise ValueError("Task tags must be a list")

        tags: set[str] = set()
        for tag in tags_raw:
            if tag is None:
                continue
            tag = str(tag).strip().lower()
            if tag:
                tags.add(tag)

        done_raw = data.get("done", False)
        if isinstance(done_raw, str):
            done = done_raw.strip().lower() in {"1", "true", "yes", "y"}
        else:
            done = bool(done_raw)

        raw_id = data.get("id")
        if raw_id is None or raw_id == "":
            raw_id = task_id
        if raw_id is None or raw_id == "":
            raw_id = uuid.uuid4().hex
        else:
            raw_id = str(raw_id)

        created_raw = data.get("created_at")
        if created_raw is None or created_raw == "":
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            created_at = _parse_datetime(created_raw)
        else:
            raise ValueError("Task created_at must be an ISO datetime string")

        return cls(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
            id=raw_id,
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
            raise ValueError("Board must be an object")

        name = data.get("name")
        if name is None:
            name = "Imported board"
        if not isinstance(name, str):
            name = str(name)
        name = name.strip()
        if not name:
            name = "Imported board"

        owner = data.get("owner")
        if owner is None:
            owner = "Imported owner"
        if not isinstance(owner, str):
            owner = str(owner)
        owner = owner.strip()
        if not owner:
            owner = "Imported owner"

        tasks_raw = data.get("tasks")
        if tasks_raw is None:
            tasks_raw = {}
        if not isinstance(tasks_raw, dict):
            raise ValueError("Board tasks must be an object")

        tasks: dict[str, Task] = {}
        for task_id, task_data in tasks_raw.items():
            if not isinstance(task_data, dict):
                raise ValueError("Each task must be an object")
            key_id = task_id if isinstance(task_id, str) else str(task_id)
            task = Task.from_dict(task_data, task_id=key_id)
            if key_id:
                task.id = key_id
            tasks[task.id] = task

        return cls(name=name, owner=owner, tasks=tasks)


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def _safe_board_filename() -> str:
    safe_name = "".join(
        ch for ch in workspace.name if ch.isascii() and (ch.isalnum() or ch in " -_")
    )
    safe_name = safe_name.strip().replace(" ", "-")
    safe_name = "-".join(part for part in safe_name.split("-") if part)
    safe_name = safe_name[:50].strip("-_")
    if not safe_name:
        safe_name = "taskboard"
    return f"{safe_name}-board.json"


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

    priority_raw = request.form.get("priority", "MEDIUM").strip().upper()
    try:
        if priority_raw.isdigit():
            priority = Priority(int(priority_raw))
        else:
            priority = Priority[priority_raw]
    except (KeyError, ValueError):
        abort(400)

    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

    due_raw = request.form.get("due", "").strip()
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index", added="1"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download")
def download_board():
    payload = workspace.to_dict()
    data = json.dumps(payload, indent=2).encode("utf-8")
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{_safe_board_filename()}"'},
    )


@app.post("/board/upload")
def upload_board():
    file = request.files.get("board") or request.files.get("file")
    if file is None or not file.filename:
        abort(400)

    try:
        payload = json.loads(file.read().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    if isinstance(payload, dict):
        if not payload.get("name"):
            payload["name"] = workspace.name
        if not payload.get("owner"):
            payload["owner"] = workspace.owner

    try:
        imported = Workspace.from_dict(payload)
    except ValueError:
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
