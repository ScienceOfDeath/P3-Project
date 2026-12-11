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

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1

MAX_TITLE_LEN = 200
MAX_TAG_LEN = 30
MAX_TAGS_PER_TASK = 20
MAX_TASKS_PER_IMPORT = 1000
TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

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


# --------------------------------------------------------------------------
# Validation helpers (shared by the "add task" form and board import)
# --------------------------------------------------------------------------

class ValidationError(ValueError):
    pass


def parse_title(value: Any) -> str:
    if not isinstance(value, str):
        raise ValidationError("Title must be text.")
    title = value.strip()
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def parse_priority(value: Any) -> Priority:
    if not isinstance(value, str) or value not in Priority.__members__:
        raise ValidationError("Priority must be one of: " + ", ".join(Priority.__members__))
    return Priority[value]


def parse_due(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValidationError("Due date must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Due date must be a valid YYYY-MM-DD date.") from None


def parse_tags(value: Any) -> set[str]:
    if value in (None, ""):
        return set()
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, list):
        raw = value
    else:
        raise ValidationError("Tags must be a list or comma separated text.")

    tags: set[str] = set()
    for tag in raw:
        if not isinstance(tag, str):
            raise ValidationError("Each tag must be text.")
        tag = tag.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValidationError(f"Tags must be at most {MAX_TAG_LEN} characters.")
        tags.add(tag)
    if len(tags) > MAX_TAGS_PER_TASK:
        raise ValidationError(f"A task can have at most {MAX_TAGS_PER_TASK} tags.")
    return tags


def parse_created_at(value: Any) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, str):
        raise ValidationError("created_at must be an ISO 8601 timestamp.")
    try:
        ts = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError("created_at must be an ISO 8601 timestamp.") from None
    # Keep every timestamp timezone-aware so sorting never mixes naive/aware.
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def task_from_dict(data: Any) -> Task:
    """Build a Task from untrusted JSON data, validating every field."""
    if not isinstance(data, dict):
        raise ValidationError("Each task must be a JSON object.")

    task_id = data.get("id")
    if not (isinstance(task_id, str) and TASK_ID_RE.match(task_id)):
        task_id = uuid.uuid4().hex

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")

    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority", Priority.MEDIUM.name)),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        id=task_id,
        created_at=parse_created_at(data.get("created_at")),
    )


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
    try:
        task = Task(
            title=parse_title(request.form.get("title", "")),
            priority=parse_priority(request.form.get("priority", Priority.MEDIUM.name)),
            due=parse_due(request.form.get("due")),
            tags=parse_tags(request.form.get("tags")),
        )
    except ValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))

    workspace.add(task)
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
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "name": workspace.name,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    filename = f"taskboard-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or upload.filename == "":
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    # Uploaded boards are plain JSON and every field is validated — never
    # deserialize uploads with pickle or similar, which can execute code.
    try:
        data = json.loads(upload.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("That file is not a valid taskboard JSON file.", "error")
        return redirect(url_for("index"))

    try:
        if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
            raise ValidationError("That file is not a taskboard export.")
        if data.get("version") != EXPORT_VERSION:
            raise ValidationError("Unsupported taskboard file version.")
        raw_tasks = data.get("tasks")
        if not isinstance(raw_tasks, list):
            raise ValidationError("The file has no task list.")
        if len(raw_tasks) > MAX_TASKS_PER_IMPORT:
            raise ValidationError(f"A board file can contain at most {MAX_TASKS_PER_IMPORT} tasks.")

        imported: list[Task] = []
        for i, raw in enumerate(raw_tasks, start=1):
            try:
                imported.append(task_from_dict(raw))
            except ValidationError as exc:
                raise ValidationError(f"Task #{i}: {exc}") from None
    except ValidationError as exc:
        # Nothing is applied unless the whole file is valid.
        flash(f"Import failed. {exc}", "error")
        return redirect(url_for("index"))

    if request.form.get("mode") == "replace":
        workspace.tasks.clear()
    for task in imported:
        # Same id => the uploaded version replaces the existing task, so
        # re-uploading an older export restores those tasks' state.
        workspace.add(task)

    flash(f"Imported {len(imported)} task(s).", "success")
    return redirect(url_for("index"))


@app.errorhandler(413)
def upload_too_large(_exc):
    flash("That file is too large (max 1 MiB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
