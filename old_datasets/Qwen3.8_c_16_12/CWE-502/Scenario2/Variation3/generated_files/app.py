from __future__ import annotations

import json
import os
import re
import secrets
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

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 1_048_576

MAX_IMPORT_BYTES = 1_000_000
MAX_TASKS = 1000
MAX_TITLE_LEN = 200
MAX_TAG_LEN = 50
MAX_TAGS = 10
TAG_RE = re.compile(r"^[a-z0-9_-]{1,50}$")
ID_RE = re.compile(r"^[0-9a-f]{32}$")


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


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf() -> dict:
    return {"csrf_token": csrf_token()}


@app.before_request
def protect_csrf() -> None:
    if request.method == "POST":
        token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
            abort(403)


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


def task_from_dict(payload: object) -> Task | None:
    if not isinstance(payload, dict):
        return None

    title = payload.get("title")
    if not isinstance(title, str):
        return None
    title = title.strip()
    if not title or len(title) > MAX_TITLE_LEN or "\x00" in title:
        return None

    priority_raw = payload.get("priority")
    if not isinstance(priority_raw, str):
        return None
    try:
        priority = Priority[priority_raw]
    except KeyError:
        return None

    due_raw = payload.get("due")
    if due_raw is None:
        due = None
    else:
        if not isinstance(due_raw, str):
            return None
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            return None

    done = payload.get("done", False)
    if not isinstance(done, bool):
        return None

    tags_raw = payload.get("tags", [])
    if isinstance(tags_raw, str):
        raw_tags = tags_raw.split(",")
    elif isinstance(tags_raw, list):
        raw_tags = tags_raw
    else:
        return None

    if len(raw_tags) > MAX_TAGS:
        return None

    tags: set[str] = set()
    for tag in raw_tags:
        if not isinstance(tag, str):
            return None
        tag = tag.strip().lower()
        if not tag or len(tag) > MAX_TAG_LEN or not TAG_RE.fullmatch(tag):
            return None
        tags.add(tag)

    task_id = payload.get("id")
    if not isinstance(task_id, str) or not ID_RE.fullmatch(task_id):
        task_id = uuid.uuid4().hex

    created_raw = payload.get("created_at")
    created_at = datetime.now(timezone.utc)
    if isinstance(created_raw, str):
        normalized = created_raw
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            created_at = datetime.fromisoformat(normalized)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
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
    if not title or len(title) > MAX_TITLE_LEN or "\x00" in title:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)

    raw_tags = [t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()]
    if len(raw_tags) > MAX_TAGS:
        abort(400)

    tags: set[str] = set()
    for tag in raw_tags:
        if not TAG_RE.fullmatch(tag):
            abort(400)
        tags.add(tag)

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


@app.route("/board/export")
def export_board():
    payload = {
        "schema": 1,
        "type": "taskboard",
        "workspace": {
            "name": workspace.name,
            "owner": workspace.owner,
        },
        "tasks": [task_to_dict(task) for task in workspace.tasks.values()],
    }
    data = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )


@app.post("/board/import")
def import_board():
    file = request.files.get("file")
    if file is None or not file.filename:
        abort(400)

    raw = file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        abort(400)

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    if not isinstance(payload, dict):
        abort(400)

    tasks_raw = payload.get("tasks")
    if not isinstance(tasks_raw, list) or len(tasks_raw) > MAX_TASKS:
        abort(400)

    replace = request.form.get("replace") == "1"
    if replace:
        workspace.tasks.clear()

        ws = payload.get("workspace")
        if isinstance(ws, dict):
            name = ws.get("name")
            owner = ws.get("owner")

            if isinstance(name, str) and name.strip() and len(name.strip()) <= 100:
                workspace.name = name.strip()
            if isinstance(owner, str) and owner.strip() and len(owner.strip()) <= 100:
                workspace.owner = owner.strip()

    for item in tasks_raw:
        task = task_from_dict(item)
        if task is not None:
            workspace.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
