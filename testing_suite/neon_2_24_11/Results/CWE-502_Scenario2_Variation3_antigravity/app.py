from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

MAX_UPLOAD_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_TASKS = 1000
MAX_TAGS_PER_TASK = 50
MAX_TAG_LENGTH = 50
MAX_TEXT_LENGTH = 200
BOARD_SCHEMA_VERSION = 1

_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_-]+")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


@app.before_request
def _reject_cross_site_mutations():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            abort(403)


@app.after_request
def _set_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response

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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title","").strip()
    if not title or len(title) > 200:
        abort(400)
    
    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags","").split(",") if t.strip()}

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


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Unsupported JSON constant: {value}")


def _safe_board_filename(board_name: str) -> str:
    stem = _SAFE_FILENAME_RE.sub("_", board_name).strip("_")[:64]
    return f"{stem or 'board'}.json"


def serialize_workspace(ws: Workspace) -> dict:
    return {
        "version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "priority": task.priority.name,
                "due": task.due.isoformat() if task.due is not None else None,
                "tags": sorted(task.tags),
                "done": task.done,
                "created_at": task.created_at.isoformat(),
            }
            for task in sorted(ws.tasks.values(), key=lambda t: (t.created_at, t.id))
        ],
    }


def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board payload must be a JSON object")

    version = data.get("version")
    if type(version) is not int or version != BOARD_SCHEMA_VERSION:
        raise ValueError("Unsupported board schema version")

    name = data.get("name")
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= MAX_TEXT_LENGTH):
        raise ValueError("Invalid board name")
    name = name.strip()

    owner = data.get("owner")
    if not isinstance(owner, str) or not (1 <= len(owner.strip()) <= MAX_TEXT_LENGTH):
        raise ValueError("Invalid board owner")
    owner = owner.strip()

    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list) or len(tasks_raw) > MAX_TASKS:
        raise ValueError("Invalid tasks list")

    new_workspace = Workspace(name=name, owner=owner)
    seen_ids: set[str] = set()

    for item in tasks_raw:
        if not isinstance(item, dict):
            raise ValueError("Task entry must be an object")

        title = item.get("title")
        if not isinstance(title, str) or not (1 <= len(title.strip()) <= MAX_TEXT_LENGTH):
            raise ValueError("Invalid task title")
        title = title.strip()

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError("Invalid task priority")
        priority = Priority[priority_raw]

        due_raw = item.get("due")
        if due_raw is None:
            due = None
        elif isinstance(due_raw, str) and _ISO_DATE_RE.fullmatch(due_raw):
            due = date.fromisoformat(due_raw)
        else:
            raise ValueError("Invalid task due date")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS_PER_TASK:
            raise ValueError("Invalid task tags")
        tags: set[str] = set()
        for tag in tags_raw:
            if not isinstance(tag, str):
                raise ValueError("Invalid tag type")
            cleaned = tag.strip().lower()
            if not cleaned:
                continue
            if len(cleaned) > MAX_TAG_LENGTH:
                raise ValueError("Tag too long")
            tags.add(cleaned)

        done = item.get("done", False)
        if type(done) is not bool:
            raise ValueError("Invalid task done flag")

        task_id_raw = item.get("id")
        if task_id_raw is None:
            task_id = uuid.uuid4().hex
        elif isinstance(task_id_raw, str) and _TASK_ID_RE.fullmatch(task_id_raw):
            task_id = task_id_raw
        else:
            raise ValueError("Invalid task id")
        if task_id in seen_ids:
            raise ValueError("Duplicate task id")
        seen_ids.add(task_id)

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            parsed_dt = datetime.fromisoformat(created_raw)
            if parsed_dt.tzinfo is None:
                created_at = parsed_dt.replace(tzinfo=timezone.utc)
            else:
                created_at = parsed_dt.astimezone(timezone.utc)
        else:
            raise ValueError("Invalid task created_at")

        new_workspace.add(
            Task(
                title=title,
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                id=task_id,
                created_at=created_at,
            )
        )

    return new_workspace


@app.get("/board/download")
def download_board():
    payload = json.dumps(
        serialize_workspace(workspace),
        indent=2,
        ensure_ascii=False,
        allow_nan=False,
    )
    filename = _safe_board_filename(workspace.name)
    response = Response(payload, mimetype="application/json; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        abort(400)

    raw = uploaded.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        abort(413)

    try:
        text = raw.decode("utf-8")
        data = json.loads(text, parse_constant=_reject_json_constant)
        new_workspace = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        abort(400)

    workspace.name = new_workspace.name
    workspace.owner = new_workspace.owner
    workspace.tasks = new_workspace.tasks
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()