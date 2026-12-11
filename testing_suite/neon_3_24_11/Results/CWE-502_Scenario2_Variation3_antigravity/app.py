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
MAX_UPLOAD_BYTES = 1 * 1024 * 1024
MAX_TASKS = 1000
MAX_NAME_LEN = 100
MAX_TITLE_LEN = 200
MAX_TAGS_PER_TASK = 50
MAX_TAG_LEN = 50
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_-]+")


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


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def verify_csrf() -> None:
    expected = session.get("_csrf_token")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if (
        not isinstance(expected, str)
        or not isinstance(provided, str)
        or not hmac.compare_digest(expected, provided)
    ):
        abort(403)


@app.context_processor
def inject_csrf_token() -> dict[str, object]:
    return {"csrf_token": get_csrf_token}


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; object-src 'none'; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'none'",
    )
    return response


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Unsupported JSON constant: {value}")


def serialize_workspace(ws: Workspace) -> dict[str, object]:
    return {
        "schema_version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "priority": t.priority.name,
                "due": t.due.isoformat() if t.due is not None else None,
                "tags": sorted(t.tags),
                "done": t.done,
                "created_at": t.created_at.astimezone(timezone.utc).isoformat(),
            }
            for t in ws.tasks.values()
        ],
    }


def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    version = data.get("schema_version")
    if type(version) is not int or version != BOARD_SCHEMA_VERSION:
        raise ValueError("Unsupported or missing board schema version.")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME_LEN:
        raise ValueError("Invalid workspace name.")

    owner = data.get("owner")
    if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > MAX_NAME_LEN:
        raise ValueError("Invalid workspace owner.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Tasks must be a list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError(f"Board exceeds maximum of {MAX_TASKS} tasks.")

    new_ws = Workspace(name=name.strip(), owner=owner.strip())
    for raw in raw_tasks:
        if not isinstance(raw, dict):
            raise ValueError("Each task must be an object.")

        title = raw.get("title")
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title.strip()) > MAX_TITLE_LEN
        ):
            raise ValueError("Invalid task title.")

        priority_raw = raw.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError("Invalid task priority.")
        priority = Priority[priority_raw]

        due_raw = raw.get("due")
        if due_raw is None:
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError("Invalid task due date.") from exc
        else:
            raise ValueError("Invalid task due date.")

        tags_raw = raw.get("tags", [])
        if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS_PER_TASK:
            raise ValueError("Invalid task tags.")
        tags: set[str] = set()
        for tag in tags_raw:
            if not isinstance(tag, str):
                raise ValueError("Each tag must be a string.")
            cleaned = tag.strip().lower()
            if not cleaned:
                continue
            if len(cleaned) > MAX_TAG_LEN:
                raise ValueError("Tag is too long.")
            tags.add(cleaned)

        done = raw.get("done", False)
        if type(done) is not bool:
            raise ValueError("Invalid task completion status.")

        task_id = raw.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
            raise ValueError("Invalid task ID.")
        if task_id in new_ws.tasks:
            raise ValueError("Duplicate task ID in board file.")

        created_raw = raw.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError("Invalid task timestamp.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            else:
                created_at = created_at.astimezone(timezone.utc)
        else:
            raise ValueError("Invalid task timestamp.")

        new_ws.add(
            Task(
                title=title.strip(),
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                id=task_id,
                created_at=created_at,
            )
        )

    return new_ws


def _render_index(error: str | None = None, status: int = 200) -> tuple[str, int]:
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return (
        render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            error=error,
        ),
        status,
    )


@app.errorhandler(413)
def handle_request_entity_too_large(_exc: Exception) -> tuple[str, int]:
    return _render_index(error="Uploaded file is too large (maximum 1 MB).", status=413)


@app.route("/")
def index():
    return _render_index()


@app.post("/tasks")
def add_task():
    verify_csrf()
    title = request.form.get("title", "").strip()
    if not title or len(title) > MAX_TITLE_LEN:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)

    tags = {
        t.strip().lower()
        for t in request.form.get("tags", "").split(",")
        if t.strip()
    }
    if len(tags) > MAX_TAGS_PER_TASK or any(len(t) > MAX_TAG_LEN for t in tags):
        abort(400)

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    if len(workspace.tasks) >= MAX_TASKS:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    verify_csrf()
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    safe_name = SAFE_FILENAME_RE.sub("_", workspace.name).strip("_")[:64] or "board"
    response = Response(payload, mimetype="application/json; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{safe_name}.json"'
    return response


@app.post("/board/import")
def import_board():
    verify_csrf()
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        return _render_index(error="Please choose a board JSON file to upload.", status=400)

    raw_bytes = uploaded.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return _render_index(error="Uploaded file is too large (maximum 1 MB).", status=413)

    try:
        text = raw_bytes.decode("utf-8")
        data = json.loads(text, parse_constant=_reject_json_constant)
        imported = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        return _render_index(error=f"Invalid board file: {exc}", status=400)

    # Atomically replace workspace state only after full validation succeeds.
    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks

    flash("Board imported successfully.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
