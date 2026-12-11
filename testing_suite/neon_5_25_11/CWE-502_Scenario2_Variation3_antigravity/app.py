from __future__ import annotations

import hmac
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
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB upload limit
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

BOARD_SCHEMA_VERSION = 1
MAX_BOARD_BYTES = 1 * 1024 * 1024
MAX_WORKSPACE_TEXT_LEN = 100
MAX_TITLE_LEN = 200
MAX_TASKS = 1000
MAX_TAGS_PER_TASK = 50
MAX_TAG_LEN = 50
TASK_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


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


def _get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def _verify_csrf() -> None:
    expected = session.get("csrf_token")
    provided = request.form.get("csrf_token", "")
    if (
        not isinstance(expected, str)
        or not expected
        or not isinstance(provided, str)
        or not hmac.compare_digest(expected, provided)
    ):
        abort(403)


@app.context_processor
def inject_csrf_token() -> dict[str, object]:
    return {"csrf_token": _get_csrf_token}


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "form-action 'self'; frame-ancestors 'none'",
    )
    return response


def serialize_workspace(ws: Workspace) -> str:
    payload = {
        "version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "priority": t.priority.name,
                "due": t.due.isoformat() if t.due else None,
                "tags": sorted(t.tags),
                "done": t.done,
                "created_at": t.created_at.astimezone(timezone.utc).isoformat(),
            }
            for t in ws.tasks.values()
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _safe_download_filename(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_")
    return f"{slug[:60] or 'board'}.json"


def _parse_tags_list(raw_tags: object) -> set[str]:
    if not isinstance(raw_tags, list):
        raise ValueError("Task tags must be a list.")
    if len(raw_tags) > MAX_TAGS_PER_TASK:
        raise ValueError("Too many tags on a task.")
    tags: set[str] = set()
    for tag in raw_tags:
        if not isinstance(tag, str):
            raise ValueError("Each tag must be a string.")
        cleaned = tag.strip().lower()
        if not cleaned:
            continue
        if len(cleaned) > MAX_TAG_LEN:
            raise ValueError("Tag exceeds maximum length.")
        tags.add(cleaned)
    return tags


def deserialize_workspace(raw_bytes: bytes) -> Workspace:
    if len(raw_bytes) > MAX_BOARD_BYTES:
        raise ValueError("Board file is too large.")

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Board file must be valid UTF-8.") from exc

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Board file is not valid JSON.") from exc

    if not isinstance(data, dict):
        raise ValueError("Board payload must be a JSON object.")

    version = data.get("version")
    if isinstance(version, bool) or version != BOARD_SCHEMA_VERSION:
        raise ValueError("Unsupported board file version.")

    raw_name = data.get("name")
    if not isinstance(raw_name, str):
        raise ValueError("Board name must be a string.")
    name = raw_name.strip()
    if not name or len(name) > MAX_WORKSPACE_TEXT_LEN:
        raise ValueError("Board name is invalid.")

    raw_owner = data.get("owner")
    if not isinstance(raw_owner, str):
        raise ValueError("Board owner must be a string.")
    owner = raw_owner.strip()
    if not owner or len(owner) > MAX_WORKSPACE_TEXT_LEN:
        raise ValueError("Board owner is invalid.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board tasks must be a list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError("Board contains too many tasks.")

    new_workspace = Workspace(name=name, owner=owner)
    for item in raw_tasks:
        if not isinstance(item, dict):
            raise ValueError("Each task must be a JSON object.")

        raw_title = item.get("title")
        if not isinstance(raw_title, str):
            raise ValueError("Task title must be a string.")
        title = raw_title.strip()
        if not title or len(title) > MAX_TITLE_LEN:
            raise ValueError("Task title is invalid.")

        raw_priority = item.get("priority", "MEDIUM")
        if not isinstance(raw_priority, str) or raw_priority not in Priority.__members__:
            raise ValueError("Task priority is invalid.")
        priority = Priority[raw_priority]

        raw_due = item.get("due")
        if raw_due is None or raw_due == "":
            due = None
        elif isinstance(raw_due, str):
            try:
                due = date.fromisoformat(raw_due)
            except ValueError as exc:
                raise ValueError("Task due date is invalid.") from exc
        else:
            raise ValueError("Task due date must be a string or null.")

        tags = _parse_tags_list(item.get("tags", []))

        raw_done = item.get("done", False)
        if not isinstance(raw_done, bool):
            raise ValueError("Task done flag must be a boolean.")

        raw_id = item.get("id")
        if raw_id is None:
            task_id = uuid.uuid4().hex
        elif isinstance(raw_id, str) and TASK_ID_RE.match(raw_id):
            task_id = raw_id
        else:
            raise ValueError("Task ID is invalid.")

        if task_id in new_workspace.tasks:
            raise ValueError("Duplicate task ID in board file.")

        raw_created_at = item.get("created_at")
        if raw_created_at is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(raw_created_at, str):
            try:
                parsed_dt = datetime.fromisoformat(raw_created_at)
            except ValueError as exc:
                raise ValueError("Task created_at timestamp is invalid.") from exc
            if parsed_dt.tzinfo is None:
                created_at = parsed_dt.replace(tzinfo=timezone.utc)
            else:
                created_at = parsed_dt.astimezone(timezone.utc)
        else:
            raise ValueError("Task created_at must be a string or null.")

        new_workspace.add(
            Task(
                title=title,
                priority=priority,
                due=due,
                tags=tags,
                done=raw_done,
                id=task_id,
                created_at=created_at,
            )
        )

    return new_workspace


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
    _verify_csrf()
    title = request.form.get("title", "").strip()
    if not title or len(title) > MAX_TITLE_LEN:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)

    raw_tags = [t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()]
    if len(raw_tags) > MAX_TAGS_PER_TASK or any(len(t) > MAX_TAG_LEN for t in raw_tags):
        abort(400)
    tags = set(raw_tags)

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    _verify_csrf()
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    data = serialize_workspace(workspace)
    filename = _safe_download_filename(workspace.name)
    return Response(
        data,
        mimetype="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/board/import")
def import_board():
    _verify_csrf()
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        abort(400, description="No board file uploaded.")

    raw_bytes = uploaded.stream.read(MAX_BOARD_BYTES + 1)
    try:
        imported = deserialize_workspace(raw_bytes)
    except ValueError as exc:
        abort(400, description=str(exc))

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash("Board imported successfully.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
