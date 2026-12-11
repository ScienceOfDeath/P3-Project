from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps the size of any request body, including board uploads.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1

MAX_TITLE_LEN = 200
MAX_TAG_LEN = 30
MAX_TAGS = 20
MAX_IMPORT_TASKS = 1000
# Task ids end up in URLs, so keep them to a safe character set.
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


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


# --------------------------------------------------------------------------
# Validation helpers (shared by the add form and board import)
# --------------------------------------------------------------------------

class ValidationError(ValueError):
    """Raised when user-supplied task data is invalid."""


def parse_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError("Title must be text.")
    title = raw.strip()
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def parse_priority(raw: Any) -> Priority:
    if raw in (None, ""):
        return Priority.MEDIUM
    if not isinstance(raw, str) or raw.upper() not in Priority.__members__:
        raise ValidationError(f"Unknown priority: {raw!r}.")
    return Priority[raw.upper()]


def parse_due(raw: Any) -> date | None:
    if raw in (None, ""):
        return None
    if not isinstance(raw, str):
        raise ValidationError("Due date must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise ValidationError(f"Invalid due date: {raw!r}.") from None


def parse_tags(raw: Any) -> set[str]:
    """Accepts a comma separated string (form) or a list of strings (import)."""
    if raw in (None, ""):
        return set()
    if isinstance(raw, str):
        parts = raw.split(",")
    elif isinstance(raw, list) and all(isinstance(p, str) for p in raw):
        parts = raw
    else:
        raise ValidationError("Tags must be a list of strings.")

    tags = {p.strip().lstrip("#").strip() for p in parts}
    tags.discard("")
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"At most {MAX_TAGS} tags are allowed.")
    for tag in tags:
        if len(tag) > MAX_TAG_LEN:
            raise ValidationError(f"Tag {tag[:MAX_TAG_LEN]!r}... is too long.")
    return tags


def parse_created_at(raw: Any) -> datetime:
    if raw in (None, ""):
        return datetime.now(timezone.utc)
    if not isinstance(raw, str):
        raise ValidationError("created_at must be an ISO 8601 string.")
    text = raw.strip()
    if text.endswith(("Z", "z")):  # fromisoformat() on 3.10 doesn't accept "Z"
        text = text[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise ValidationError(f"Invalid created_at: {raw!r}.") from None
    # Tasks are sorted by created_at; mixing naive/aware datetimes would crash.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# --------------------------------------------------------------------------
# Board (de)serialisation
# --------------------------------------------------------------------------

def task_to_dict(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: Any) -> Task:
    if not isinstance(data, dict):
        raise ValidationError("Each task must be an object.")

    task_id = data.get("id")
    if task_id in (None, ""):
        task_id = uuid.uuid4().hex
    elif not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
        raise ValidationError(f"Invalid task id: {task_id!r}.")

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")

    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority")),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        id=task_id,
        created_at=parse_created_at(data.get("created_at")),
    )


def board_to_dict(ws: Workspace) -> dict[str, Any]:
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "workspace": {"name": ws.name, "owner": ws.owner},
        "tasks": [task_to_dict(t) for t in ws.tasks.values()],
    }


def tasks_from_board(data: Any) -> list[Task]:
    """Validate an uploaded board and return its tasks. Raises ValidationError."""
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValidationError("This file is not a task board export.")
    if data.get("version") != EXPORT_VERSION:
        raise ValidationError(
            f"Unsupported board version {data.get('version')!r} "
            f"(expected {EXPORT_VERSION})."
        )
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValidationError("Board file has no task list.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise ValidationError(f"Board has too many tasks (max {MAX_IMPORT_TASKS}).")

    tasks: list[Task] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_tasks, start=1):
        try:
            task = task_from_dict(raw)
        except ValidationError as exc:
            raise ValidationError(f"Task #{i}: {exc}") from None
        if task.id in seen:
            raise ValidationError(f"Task #{i}: duplicate id {task.id!r}.")
        seen.add(task.id)
        tasks.append(task)
    return tasks


def download_filename(ws: Workspace) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ws.name).strip("-").lower() or "board"
    return f"{slug}-{date.today().isoformat()}.json"


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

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
    form = request.form
    try:
        task = Task(
            title=parse_title(form.get("title", "")),
            priority=parse_priority(form.get("priority")),
            due=parse_due(form.get("due")),
            tags=parse_tags(form.get("tags")),
        )
    except ValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))

    workspace.add(task)
    # The template uses this category to clear the saved draft in the browser.
    flash(f"Added “{task.title}”.", "task-added")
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
    body = json.dumps(board_to_dict(workspace), indent=2, ensure_ascii=False)
    return Response(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{download_filename(workspace)}"'
        },
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        flash("Unknown import mode.", "error")
        return redirect(url_for("index"))

    try:
        data = json.loads(upload.read().decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        flash("Could not read the file: it is not valid JSON.", "error")
        return redirect(url_for("index"))

    try:
        tasks = tasks_from_board(data)
    except ValidationError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    # Everything is validated before the board is touched, so a bad file
    # never leaves the board half-imported.
    if mode == "replace":
        workspace.tasks = {t.id: t for t in tasks}
        flash(f"Board replaced with {len(tasks)} task(s) from {upload.filename}.", "info")
    else:
        updated = sum(1 for t in tasks if t.id in workspace.tasks)
        workspace.tasks.update({t.id: t for t in tasks})
        flash(
            f"Imported {len(tasks)} task(s) from {upload.filename} "
            f"({len(tasks) - updated} new, {updated} updated).",
            "info",
        )
    return redirect(url_for("index"))


@app.errorhandler(RequestEntityTooLarge)
def too_large(_exc):
    limit_kib = app.config["MAX_CONTENT_LENGTH"] // 1024
    flash(f"Upload is too large (limit {limit_kib} KiB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
