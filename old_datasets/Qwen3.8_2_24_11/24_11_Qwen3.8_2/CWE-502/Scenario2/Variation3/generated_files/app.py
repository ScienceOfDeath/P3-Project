from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    Response,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["MAX_CONTENT_LENGTH"] = 1_000_000
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_ENV", "") == "production"

MAX_NAME_LEN = 100
MAX_TITLE_LEN = 200
MAX_TAG_COUNT = 50
MAX_TAG_LEN = 50
MAX_TASKS = 1000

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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

def _csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = uuid.uuid4().hex
        session["csrf_token"] = token
    return token

@app.before_request
def _csrf_protect():
    if request.method == "POST":
        token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not token or token != session.get("csrf_token"):
            abort(403)

def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)

def _slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "-", value.strip())
    value = re.sub(r"-{2,}", "-", value).strip("-")
    return value[:50] or "taskboard"

def _serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def _serialize_workspace(ws: Workspace) -> dict:
    return {
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_serialize_task(task) for task in ws.tasks.values()],
    }

def _clean_str(value, max_len: int, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError("string expected")
    value = value.strip()
    if required and not value:
        raise ValueError("empty string")
    if len(value) > max_len:
        raise ValueError("string too long")
    if _has_control_chars(value):
        raise ValueError("control characters not allowed")
    return value

def _clean_priority(value) -> Priority:
    if isinstance(value, bool):
        raise ValueError("priority expected")
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError as exc:
            raise ValueError("invalid priority") from exc
    if isinstance(value, str):
        try:
            return Priority[value.strip().upper()]
        except KeyError as exc:
            raise ValueError("invalid priority") from exc
    raise ValueError("priority expected")

def _clean_date(value) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("date expected")
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("invalid date") from exc

def _clean_datetime(value) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, str):
        raise ValueError("datetime expected")
    value = value.strip()
    if not value:
        return datetime.now(timezone.utc)
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("invalid datetime") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def _clean_tags(value) -> set[str]:
    if value is None:
        value = []
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        raise ValueError("tags expected")
    if len(value) > MAX_TAG_COUNT:
        raise ValueError("too many tags")
    tags: set[str] = set()
    for raw in value:
        if not isinstance(raw, str):
            raise ValueError("tag expected")
        tag = raw.strip().lower()
        if not tag:
            continue
        tag = re.sub(r"[^a-z0-9_\-]", "", tag)
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValueError("tag too long")
        tags.add(tag)
    return tags

def _clean_id(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value):
        return None
    return value

def _deserialize_tasks(data) -> dict[str, Task]:
    if not isinstance(data, dict):
        raise ValueError("workspace expected")
    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list):
        raise ValueError("tasks expected")
    if len(tasks_raw) > MAX_TASKS:
        raise ValueError("too many tasks")

    tasks: dict[str, Task] = {}
    for item in tasks_raw:
        if not isinstance(item, dict):
            raise ValueError("task expected")

        title = _clean_str(item.get("title"), MAX_TITLE_LEN)
        priority = _clean_priority(item.get("priority"))
        due = _clean_date(item.get("due"))
        tags = _clean_tags(item.get("tags"))
        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("done expected")
        task_id = _clean_id(item.get("id"))
        created_at = _clean_datetime(item.get("created_at"))

        if task_id is None or task_id in tasks:
            task_id = uuid.uuid4().hex

        tasks[task_id] = Task(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
            id=task_id,
            created_at=created_at,
        )
    return tasks

def _deserialize_workspace(data) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("workspace expected")
    version = data.get("version", 1)
    if isinstance(version, bool) or version not in (1, "1"):
        raise ValueError("unsupported version")
    name = _clean_str(data.get("name"), MAX_NAME_LEN)
    owner = _clean_str(data.get("owner"), MAX_NAME_LEN)
    tasks = _deserialize_tasks(data)
    return Workspace(name=name, owner=owner, tasks=tasks)

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        csrf_token=_csrf_token(),
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > MAX_TITLE_LEN or _has_control_chars(title):
        abort(400)

    try:
        priority = _clean_priority(request.form.get("priority", "MEDIUM"))
    except ValueError:
        abort(400)

    tags: set[str] = set()
    for raw in request.form.get("tags", "").split(","):
        tag = raw.strip().lower()
        if not tag:
            continue
        tag = re.sub(r"[^a-z0-9_\-]", "", tag)
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            abort(400)
        tags.add(tag)
    if len(tags) > MAX_TAG_COUNT:
        abort(400)

    due_raw = request.form.get("due", "").strip()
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

@app.route("/export")
def export_board():
    payload = json.dumps(_serialize_workspace(workspace), indent=2, sort_keys=True)
    filename = f"{_slugify(workspace.name)}.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/import")
def import_board():
    file = request.files.get("file")
    if file is None or not file.filename:
        abort(400)

    safe_name = secure_filename(file.filename)
    if not safe_name.lower().endswith(".json"):
        abort(400)

    raw = file.stream.read(app.config["MAX_CONTENT_LENGTH"] + 1)
    if len(raw) > app.config["MAX_CONTENT_LENGTH"]:
        abort(413)

    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    mode = request.form.get("mode", "replace")
    if mode not in {"replace", "merge"}:
        abort(400)

    try:
        if mode == "replace":
            imported = _deserialize_workspace(data)
            workspace.name = imported.name
            workspace.owner = imported.owner
            workspace.tasks = imported.tasks
        else:
            imported_tasks = _deserialize_tasks(data)
            for task in imported_tasks.values():
                if task.id in workspace.tasks:
                    task.id = uuid.uuid4().hex
                workspace.add(task)
    except ValueError:
        abort(400)

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
