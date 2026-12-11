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

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
MAX_UPLOAD_BYTES = 1 * 1024 * 1024  # 1 MiB
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

BOARD_SCHEMA_VERSION = 1
MAX_TASKS = 1000
MAX_TEXT_LEN = 200
MAX_TAGS_PER_TASK = 50
MAX_TAG_LEN = 50
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]+")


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


def serialize_workspace(ws: Workspace) -> dict:
    sorted_tasks = sorted(ws.tasks.values(), key=lambda t: (t.created_at, t.id))
    return {
        "version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "priority": t.priority.name,
                "due": t.due.isoformat() if t.due is not None else None,
                "tags": sorted(t.tags),
                "done": bool(t.done),
                "created_at": t.created_at.astimezone(timezone.utc).isoformat(),
            }
            for t in sorted_tasks
        ],
    }


def _validate_non_empty_str(value: object, field_name: str, max_len: int = MAX_TEXT_LEN) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Field '{field_name}' must be a string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise ValueError(f"Field '{field_name}' must be between 1 and {max_len} characters.")
    return cleaned


def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    version = data.get("version")
    if type(version) is not int or version != BOARD_SCHEMA_VERSION:
        raise ValueError(f"Unsupported or missing board version (expected {BOARD_SCHEMA_VERSION}).")

    name = _validate_non_empty_str(data.get("name"), "name")
    owner = _validate_non_empty_str(data.get("owner"), "owner")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Field 'tasks' must be a list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError(f"Board exceeds maximum of {MAX_TASKS} tasks.")

    new_workspace = Workspace(name=name, owner=owner)
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task at index {idx} must be an object.")

        title = _validate_non_empty_str(item.get("title"), f"tasks[{idx}].title")

        priority_raw = item.get("priority")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError(f"Invalid priority at tasks[{idx}].")
        priority = Priority[priority_raw]

        due_raw = item.get("due")
        if due_raw is None:
            due = None
        elif isinstance(due_raw, str) and len(due_raw) <= 32:
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid due date at tasks[{idx}].") from exc
        else:
            raise ValueError(f"Invalid due date at tasks[{idx}].")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or len(tags_raw) > MAX_TAGS_PER_TASK:
            raise ValueError(f"Invalid tags at tasks[{idx}].")
        tags: set[str] = set()
        for tag in tags_raw:
            if not isinstance(tag, str):
                raise ValueError(f"Tag at tasks[{idx}] must be a string.")
            cleaned_tag = tag.strip().lower()
            if not cleaned_tag or len(cleaned_tag) > MAX_TAG_LEN:
                raise ValueError(f"Invalid tag length at tasks[{idx}].")
            tags.add(cleaned_tag)

        done = item.get("done", False)
        if type(done) is not bool:
            raise ValueError(f"Field 'done' at tasks[{idx}] must be a boolean.")

        task_id_raw = item.get("id")
        if task_id_raw is None:
            task_id = uuid.uuid4().hex
        elif isinstance(task_id_raw, str) and TASK_ID_RE.fullmatch(task_id_raw):
            task_id = task_id_raw
        else:
            raise ValueError(f"Invalid task id at tasks[{idx}].")

        if task_id in new_workspace.tasks:
            raise ValueError(f"Duplicate task id at tasks[{idx}].")

        created_at_raw = item.get("created_at")
        if created_at_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_at_raw, str) and len(created_at_raw) <= 64:
            try:
                parsed_dt = datetime.fromisoformat(created_at_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid created_at at tasks[{idx}].") from exc
            if parsed_dt.tzinfo is None:
                created_at = parsed_dt.replace(tzinfo=timezone.utc)
            else:
                created_at = parsed_dt.astimezone(timezone.utc)
        else:
            raise ValueError(f"Invalid created_at at tasks[{idx}].")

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


def _safe_export_filename(board_name: str) -> str:
    slug = FILENAME_SAFE_RE.sub("-", board_name).strip("-")
    if not slug:
        slug = "board"
    return f"{slug[:64]}.json"


def _render_index(error: str | None = None, status: int = 200):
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


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.route("/")
def index():
    return _render_index()


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > MAX_TEXT_LEN:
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
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    filename = _safe_export_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        return _render_index(error="Please select a board JSON file to upload.", status=400)

    raw_bytes = uploaded.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return _render_index(error="Uploaded file is too large (max 1 MiB).", status=413)

    try:
        text = raw_bytes.decode("utf-8")
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return _render_index(error="Uploaded file is not valid UTF-8 JSON.", status=400)

    try:
        imported = deserialize_workspace(data)
    except ValueError as exc:
        return _render_index(error=f"Invalid board file: {exc}", status=400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
