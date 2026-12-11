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

BOARD_SCHEMA_VERSION = 1
MAX_UPLOAD_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_TASKS = 1000
MAX_TITLE_LEN = 200
MAX_NAME_LEN = 100
MAX_TAGS_PER_TASK = 50
MAX_TAG_LEN = 50
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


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
    token = session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def protect_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if (
            not isinstance(expected, str)
            or not isinstance(provided, str)
            or not hmac.compare_digest(expected, provided)
        ):
            abort(403)


@app.after_request
def set_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
    )
    return response


def serialize_workspace(ws: Workspace) -> dict:
    return {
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


def _reject_json_constant(value: str):
    raise ValueError(f"Unsupported JSON constant: {value}")


def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    allowed_top_keys = {"version", "name", "owner", "tasks"}
    extra_keys = set(data.keys()) - allowed_top_keys
    if extra_keys:
        raise ValueError("Board file contains unexpected fields.")

    version = data.get("version")
    if type(version) is not int or version != BOARD_SCHEMA_VERSION:
        raise ValueError("Unsupported board file version.")

    name = data.get("name")
    if not isinstance(name, str):
        raise ValueError("Board name must be a string.")
    name = name.strip()
    if not name or len(name) > MAX_NAME_LEN:
        raise ValueError("Board name must be between 1 and 100 characters.")

    owner = data.get("owner")
    if not isinstance(owner, str):
        raise ValueError("Board owner must be a string.")
    owner = owner.strip()
    if not owner or len(owner) > MAX_NAME_LEN:
        raise ValueError("Board owner must be between 1 and 100 characters.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board tasks must be a list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError(f"Board cannot contain more than {MAX_TASKS} tasks.")

    allowed_task_keys = {"id", "title", "priority", "due", "tags", "done", "created_at"}
    imported = Workspace(name=name, owner=owner)

    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task #{idx + 1} must be an object.")
        if set(item.keys()) - allowed_task_keys:
            raise ValueError(f"Task #{idx + 1} contains unexpected fields.")

        title = item.get("title")
        if not isinstance(title, str):
            raise ValueError(f"Task #{idx + 1} title must be a string.")
        title = title.strip()
        if not title or len(title) > MAX_TITLE_LEN:
            raise ValueError(
                f"Task #{idx + 1} title must be between 1 and {MAX_TITLE_LEN} characters."
            )

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError(f"Task #{idx + 1} has an invalid priority.")
        priority = Priority[priority_raw]

        due_raw = item.get("due")
        if due_raw is None:
            due = None
        elif isinstance(due_raw, str) and ISO_DATE_RE.fullmatch(due_raw):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid due date.") from exc
        else:
            raise ValueError(f"Task #{idx + 1} has an invalid due date.")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS_PER_TASK:
            raise ValueError(f"Task #{idx + 1} has invalid tags.")
        tags: set[str] = set()
        for tag in tags_raw:
            if not isinstance(tag, str):
                raise ValueError(f"Task #{idx + 1} tags must be strings.")
            cleaned = tag.strip().lower()
            if not cleaned or len(cleaned) > MAX_TAG_LEN:
                raise ValueError(f"Task #{idx + 1} contains an invalid tag.")
            tags.add(cleaned)

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task #{idx + 1} 'done' field must be a boolean.")

        task_id = item.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
            raise ValueError(f"Task #{idx + 1} has an invalid id.")
        if task_id in imported.tasks:
            raise ValueError(f"Duplicate task id: {task_id}")

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str) and len(created_raw) <= 64:
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(
                    f"Task #{idx + 1} has an invalid created_at timestamp."
                ) from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            else:
                created_at = created_at.astimezone(timezone.utc)
        else:
            raise ValueError(f"Task #{idx + 1} has an invalid created_at timestamp.")

        imported.add(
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

    return imported


def _render_index(error: str | None = None):
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        error=error,
    )


def _safe_download_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()
    return (slug[:64] or "board") + ".json"


@app.errorhandler(413)
def handle_request_entity_too_large(_exc):
    return _render_index(error="Uploaded file is too large (max 1 MB)."), 413


@app.route("/")
def index():
    return _render_index()


@app.post("/tasks")
def add_task():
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
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/download")
def download_board():
    payload = json.dumps(
        serialize_workspace(workspace), indent=2, ensure_ascii=False
    )
    filename = _safe_download_filename(workspace.name)
    response = Response(payload, mimetype="application/json; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        return _render_index(error="Please select a JSON board file to upload."), 400

    raw_bytes = uploaded.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return _render_index(error="Uploaded file is too large (max 1 MB)."), 413

    try:
        text = raw_bytes.decode("utf-8")
        data = json.loads(text, parse_constant=_reject_json_constant)
        imported = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _render_index(error="Invalid board file: must be valid UTF-8 JSON."), 400
    except ValueError as exc:
        return _render_index(error=f"Invalid board file: {exc}"), 400

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash("Board uploaded successfully.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
