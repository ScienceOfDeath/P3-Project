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
app.config["MAX_CONTENT_LENGTH"] = 1_000_000

BOARD_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 100
MAX_TAGS_PER_TASK = 20
MAX_TAG_LENGTH = 50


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


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def _clean_str(value, max_length, default=None, allow_empty=False):
    if value is None:
        value = default if default is not None else ""
    if not isinstance(value, str):
        if default is not None:
            return default
        raise ValueError("expected string")
    value = value.strip()
    if not value:
        if default is not None:
            return default
        if allow_empty:
            return ""
        raise ValueError("empty string")
    if len(value) > max_length:
        raise ValueError("string too long")
    return value


def _parse_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return default


def _parse_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip())
    raise ValueError("invalid due date")


def _parse_datetime(value):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError("invalid created_at") from exc
    else:
        raise ValueError("invalid created_at")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_tags(value):
    if value is None:
        return set()
    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        items = value
    else:
        return set()

    tags = set()
    for item in items:
        if not isinstance(item, str):
            continue
        tag = item.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            tag = tag[:MAX_TAG_LENGTH]
        tags.add(tag)
        if len(tags) >= MAX_TAGS_PER_TASK:
            break
    return tags


def _parse_priority(value):
    if value is None:
        return Priority.MEDIUM
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM
    if isinstance(value, str):
        try:
            return Priority[value.strip().upper()]
        except KeyError:
            return Priority.MEDIUM
    return Priority.MEDIUM


def task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data) -> Task:
    if not isinstance(data, dict):
        raise ValueError("task must be an object")

    title = _clean_str(data.get("title"), MAX_TITLE_LENGTH)
    priority = _parse_priority(data.get("priority"))
    due = _parse_date(data.get("due"))
    tags = _parse_tags(data.get("tags"))
    done = _parse_bool(data.get("done"))

    task_id = data.get("id")
    if not isinstance(task_id, str) or not task_id.strip() or len(task_id.strip()) > 64:
        task_id = uuid.uuid4().hex
    else:
        task_id = task_id.strip()

    created_at = _parse_datetime(data.get("created_at"))

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "version": BOARD_VERSION,
        "workspace": {
            "name": ws.name,
            "owner": ws.owner,
        },
        "tasks": [task_to_dict(task) for task in ws.tasks.values()],
    }


def workspace_from_dict(payload) -> Workspace:
    if not isinstance(payload, dict):
        raise ValueError("board must be an object")

    ws_data = payload.get("workspace")
    if not isinstance(ws_data, dict):
        ws_data = {}

    name = _clean_str(ws_data.get("name"), MAX_NAME_LENGTH, default="Imported board")
    owner = _clean_str(ws_data.get("owner"), MAX_NAME_LENGTH, default="Unknown")

    tasks_data = payload.get("tasks", [])
    if not isinstance(tasks_data, list):
        raise ValueError("tasks must be a list")

    tasks: dict[str, Task] = {}
    seen_ids: set[str] = set()
    for item in tasks_data:
        task = task_from_dict(item)
        while task.id in seen_ids:
            task.id = uuid.uuid4().hex
        seen_ids.add(task.id)
        tasks[task.id] = task

    return Workspace(name=name, owner=owner, tasks=tasks)


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )


@app.route("/tasks", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        abort(400)
    if len(title) > MAX_TITLE_LENGTH:
        abort(400)

    priority = _parse_priority(request.form.get("priority"))
    due_raw = request.form.get("due", "").strip()
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    tags = _parse_tags(request.form.get("tags", ""))
    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    return redirect(url_for("index"))


@app.route("/board/download", methods=["GET"])
def download_board():
    payload = workspace_to_dict(workspace)
    data = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    base_name = secure_filename(workspace.name).replace(" ", "_") or "taskboard"
    filename = f"{base_name}.json"
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/board/upload", methods=["POST"])
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    filename = secure_filename(file.filename)
    if not filename.lower().endswith(".json"):
        abort(400)

    raw = file.read()
    if not raw:
        abort(400)

    try:
        payload = json.loads(raw.decode("utf-8"))
        imported = workspace_from_dict(payload)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))


@app.route("/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
