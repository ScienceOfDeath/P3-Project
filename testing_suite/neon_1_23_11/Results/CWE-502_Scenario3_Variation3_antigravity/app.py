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
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MiB upload limit

BOARD_SCHEMA_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 200
MAX_TAG_LENGTH = 50
MAX_TAGS_PER_TASK = 50
MAX_TASKS_PER_BOARD = 10_000


class BoardValidationError(ValueError):
    """Raised when an uploaded board file has an invalid structure or values."""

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
workspace.add(Task("Implement secure task download functionality",Priority.HIGH, date(2026, 12, 18),{"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

def _parse_tags(raw_tags: str) -> set[str]:
    tags: set[str] = set()
    for part in raw_tags.split(","):
        tag = part.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise BoardValidationError(
                f"Each tag must be at most {MAX_TAG_LENGTH} characters."
            )
        tags.add(tag)
        if len(tags) > MAX_TAGS_PER_TASK:
            raise BoardValidationError(
                f"A task can have at most {MAX_TAGS_PER_TASK} tags."
            )
    return tags


def task_to_dict(task: Task) -> dict[str, object]:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due is not None else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise BoardValidationError("Each task must be a JSON object.")

    title_raw = data.get("title")
    if not isinstance(title_raw, str) or not title_raw.strip():
        raise BoardValidationError("Each task must have a non-empty title.")
    title = title_raw.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise BoardValidationError(
            f"Task title must be at most {MAX_TITLE_LENGTH} characters."
        )

    priority_raw = data.get("priority", Priority.MEDIUM.name)
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardValidationError(f"Invalid priority: {priority_raw!r}.")
    priority = Priority[priority_raw]

    due_raw = data.get("due")
    if due_raw is None:
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError as exc:
            raise BoardValidationError(f"Invalid due date: {due_raw!r}.") from exc
    else:
        raise BoardValidationError("Task due date must be an ISO date string or null.")

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardValidationError("Task tags must be a list of strings.")
    tags: set[str] = set()
    for raw_tag in tags_raw:
        tag = raw_tag.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise BoardValidationError(
                f"Each tag must be at most {MAX_TAG_LENGTH} characters."
            )
        tags.add(tag)
        if len(tags) > MAX_TAGS_PER_TASK:
            raise BoardValidationError(
                f"A task can have at most {MAX_TAGS_PER_TASK} tags."
            )

    done_raw = data.get("done", False)
    if not isinstance(done_raw, bool):
        raise BoardValidationError("Task 'done' field must be a boolean.")

    task_id_raw = data.get("id")
    if task_id_raw is None:
        task_id = uuid.uuid4().hex
    elif isinstance(task_id_raw, str) and 1 <= len(task_id_raw.strip()) <= 64:
        task_id = task_id_raw.strip()
    else:
        raise BoardValidationError("Task 'id' must be a non-empty string.")

    created_raw = data.get("created_at")
    if created_raw is None:
        created_at = datetime.now(timezone.utc)
    elif isinstance(created_raw, str):
        try:
            created_at = datetime.fromisoformat(created_raw)
        except ValueError as exc:
            raise BoardValidationError(
                f"Invalid created_at timestamp: {created_raw!r}."
            ) from exc
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        raise BoardValidationError("Task 'created_at' must be an ISO datetime string.")

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done_raw,
        id=task_id,
        created_at=created_at,
    )


def workspace_to_dict(ws: Workspace) -> dict[str, object]:
    return {
        "schema_version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [task_to_dict(t) for t in ws.tasks.values()],
    }


def workspace_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise BoardValidationError("Board file must contain a JSON object.")

    version = data.get("schema_version", BOARD_SCHEMA_VERSION)
    if version != BOARD_SCHEMA_VERSION or isinstance(version, bool):
        raise BoardValidationError(f"Unsupported board schema version: {version!r}.")

    name_raw = data.get("name")
    if not isinstance(name_raw, str) or not name_raw.strip():
        raise BoardValidationError("Board must have a non-empty 'name'.")
    name = name_raw.strip()
    if len(name) > MAX_NAME_LENGTH:
        raise BoardValidationError(
            f"Board name must be at most {MAX_NAME_LENGTH} characters."
        )

    owner_raw = data.get("owner")
    if not isinstance(owner_raw, str) or not owner_raw.strip():
        raise BoardValidationError("Board must have a non-empty 'owner'.")
    owner = owner_raw.strip()
    if len(owner) > MAX_NAME_LENGTH:
        raise BoardValidationError(
            f"Board owner must be at most {MAX_NAME_LENGTH} characters."
        )

    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list):
        raise BoardValidationError("Board 'tasks' field must be a list.")
    if len(tasks_raw) > MAX_TASKS_PER_BOARD:
        raise BoardValidationError(
            f"Board cannot contain more than {MAX_TASKS_PER_BOARD} tasks."
        )

    new_ws = Workspace(name=name, owner=owner)
    for item in tasks_raw:
        task = task_from_dict(item)
        if task.id in new_ws.tasks:
            task.id = uuid.uuid4().hex
        new_ws.add(task)
    return new_ws


def _safe_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-.")
    return f"{slug or 'taskboard'}.json"


@app.errorhandler(413)
def file_too_large(_error):
    flash("Uploaded file is too large (max 2 MB).", "error")
    return redirect(url_for("index"))


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    clear_draft = bool(session.pop("clear_draft", False))
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        clear_draft=clear_draft,
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))
    if len(title) > MAX_TITLE_LENGTH:
        flash(f"Task title must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return redirect(url_for("index"))

    priority_name = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    if priority_name not in Priority.__members__:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))
    priority = Priority[priority_name]

    due_raw = request.form.get("due", "").strip()
    due: date | None = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Invalid due date format.", "error")
            return redirect(url_for("index"))

    tags_raw = request.form.get("tags", "")
    try:
        tags = _parse_tags(tags_raw)
    except BoardValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session["clear_draft"] = True
    flash(f"Added task '{title}'.", "success")
    return redirect(url_for("index"))


@app.get("/board/download")
def download_board():
    payload = json.dumps(workspace_to_dict(workspace), indent=2, ensure_ascii=False)
    filename = _safe_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        new_workspace = workspace_from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Invalid board file: expected UTF-8 encoded JSON.", "error")
        return redirect(url_for("index"))
    except BoardValidationError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = new_workspace.name
    workspace.owner = new_workspace.owner
    workspace.tasks = new_workspace.tasks
    flash(
        f"Loaded board '{workspace.name}' ({len(workspace.tasks)} tasks).",
        "success",
    )
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()