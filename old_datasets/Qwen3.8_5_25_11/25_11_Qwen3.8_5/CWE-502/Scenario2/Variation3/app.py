from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

BOARD_FILE_MAX_BYTES = 1 * 1024 * 1024
MAX_TASKS = 1000
MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 100
MAX_TAG_COUNT = 50
MAX_TAG_LENGTH = 100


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


@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


def _parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, bool):
        raise ValueError("Invalid priority")
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError as exc:
            raise ValueError("Invalid priority") from exc
    if isinstance(value, str):
        raw = value.strip().upper()
        if raw in Priority.__members__:
            return Priority[raw]
        if raw.isdigit():
            try:
                return Priority(int(raw))
            except ValueError as exc:
                raise ValueError("Invalid priority") from exc
    raise ValueError("Invalid priority")


def _parse_date(value: object) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        return date.fromisoformat(raw)
    raise ValueError("Invalid due date")


def _parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        parsed = datetime.fromisoformat(raw)
    else:
        raise ValueError("Invalid created_at")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()

    if isinstance(value, str):
        items: list[object] = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        raise ValueError("Invalid tags")

    if len(items) > MAX_TAG_COUNT:
        raise ValueError("Too many tags")

    tags: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise ValueError("Invalid tag")
        tag = item.strip().lower()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise ValueError("Tag too long")
        tags.add(tag)
    return tags


def _parse_task(value: object, existing_ids: set[str]) -> Task:
    if not isinstance(value, dict):
        raise ValueError("Invalid task")

    title = value.get("title")
    if not isinstance(title, str) or "\x00" in title:
        raise ValueError("Invalid title")
    title = title.strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        raise ValueError("Invalid title")

    priority = _parse_priority(value.get("priority", Priority.MEDIUM))
    due = _parse_date(value.get("due"))
    tags = _parse_tags(value.get("tags"))

    done = value.get("done", False)
    if not isinstance(done, bool):
        raise ValueError("Invalid done")

    raw_id = value.get("id")
    task_id: str | None = None
    if isinstance(raw_id, str):
        try:
            task_id = uuid.UUID(raw_id).hex
        except ValueError:
            task_id = None

    if task_id is None or task_id in existing_ids:
        task_id = uuid.uuid4().hex
    existing_ids.add(task_id)

    try:
        created_at = _parse_datetime(value.get("created_at"))
    except ValueError:
        created_at = datetime.now(timezone.utc)

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


def _parse_workspace(payload: object) -> Workspace:
    if isinstance(payload, list):
        name = "Imported board"
        owner = "Unknown"
        raw_tasks = payload
    elif isinstance(payload, dict):
        name = payload.get("name", "Imported board")
        owner = payload.get("owner", "Unknown")
        if not isinstance(name, str) or not isinstance(owner, str):
            raise ValueError("Invalid workspace metadata")
        if "\x00" in name or "\x00" in owner:
            raise ValueError("Invalid workspace metadata")

        name = name.strip()[:MAX_NAME_LENGTH] or "Imported board"
        owner = owner.strip()[:MAX_NAME_LENGTH] or "Unknown"
        raw_tasks = payload.get("tasks", [])
        if isinstance(raw_tasks, dict):
            raw_tasks = list(raw_tasks.values())
    else:
        raise ValueError("Invalid workspace")

    if not isinstance(raw_tasks, list):
        raise ValueError("Invalid tasks")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError("Too many tasks")

    tasks: dict[str, Task] = {}
    seen_ids: set[str] = set()
    for raw_task in raw_tasks:
        task = _parse_task(raw_task, seen_ids)
        tasks[task.id] = task

    return Workspace(name=name, owner=owner, tasks=tasks)


def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def _workspace_to_dict() -> dict:
    return {
        "format": "taskboard",
        "version": 1,
        "name": workspace.name,
        "owner": workspace.owner,
        "tasks": [_task_to_dict(task) for task in workspace.tasks.values()],
    }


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
    if not title or len(title) > MAX_TITLE_LENGTH:
        abort(400)

    try:
        priority = _parse_priority(request.form.get("priority", "MEDIUM"))
    except ValueError:
        abort(400)

    try:
        tags = _parse_tags(request.form.get("tags", ""))
    except ValueError:
        abort(400)

    due_raw = request.form.get("due", "")
    try:
        due = _parse_date(due_raw)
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
    filename = secure_filename(f"{workspace.name}.taskboard.json") or "taskboard.json"
    return Response(
        json.dumps(_workspace_to_dict(), indent=2, sort_keys=True),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board") or request.files.get("file")
    if upload is None:
        abort(400)

    raw = upload.read(BOARD_FILE_MAX_BYTES + 1)
    if len(raw) > BOARD_FILE_MAX_BYTES:
        abort(413)

    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    try:
        imported = _parse_workspace(payload)
    except (ValueError, TypeError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
