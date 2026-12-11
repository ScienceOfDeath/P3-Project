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
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

# Validation limits shared by the "add task" form and board imports.
MAX_TITLE_LEN = 200
MAX_TAGS = 20
MAX_TAG_LEN = 30
MAX_IMPORT_TASKS = 1000
EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
_TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")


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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


class ValidationError(ValueError):
    """Raised when user-supplied task data is invalid."""


# --------------------------------------------------------------------------
# Validation helpers (used for both form input and uploaded files)
# --------------------------------------------------------------------------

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
        raise ValidationError("Unknown priority.")
    return Priority[value]


def parse_due(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValidationError("Due date must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Due date must be a valid YYYY-MM-DD date.") from None


def parse_tags(value: Any) -> set[str]:
    if value is None or value == "":
        return set()
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, list) and all(isinstance(t, str) for t in value):
        raw = value
    else:
        raise ValidationError("Tags must be a list of strings.")
    tags = {t.strip().lstrip("#").strip() for t in raw}
    tags.discard("")
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"At most {MAX_TAGS} tags are allowed.")
    if any(len(t) > MAX_TAG_LEN for t in tags):
        raise ValidationError(f"Tags must be at most {MAX_TAG_LEN} characters.")
    return tags


def parse_created_at(value: Any) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, str):
        raise ValidationError("created_at must be an ISO 8601 timestamp.")
    try:
        # Python 3.10's fromisoformat() doesn't accept a trailing "Z".
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError("created_at must be an ISO 8601 timestamp.") from None
    # Keep every timestamp timezone-aware so sorting never mixes naive/aware.
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def task_from_dict(data: Any) -> Task:
    """Build a Task from an untrusted dict, validating every field."""
    if not isinstance(data, dict):
        raise ValidationError("Each task must be an object.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")
    task_id = data.get("id")
    if not (isinstance(task_id, str) and _TASK_ID_RE.match(task_id)):
        task_id = uuid.uuid4().hex
    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority", Priority.MEDIUM.name)),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        id=task_id,
        created_at=parse_created_at(data.get("created_at")),
    )


def parse_board_file(raw: bytes) -> list[Task]:
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValidationError("The file is not valid JSON.") from None
    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise ValidationError("The file is not a task board export.")
    if payload.get("version") != EXPORT_VERSION:
        raise ValidationError("Unsupported board file version.")
    tasks = payload.get("tasks")
    if not isinstance(tasks, list):
        raise ValidationError("The file has no task list.")
    if len(tasks) > MAX_IMPORT_TASKS:
        raise ValidationError(f"A board file may contain at most {MAX_IMPORT_TASKS} tasks.")
    parsed = []
    for i, item in enumerate(tasks, start=1):
        try:
            parsed.append(task_from_dict(item))
        except ValidationError as exc:
            raise ValidationError(f"Task #{i}: {exc}") from None
    return parsed


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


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
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        max_title_len=MAX_TITLE_LEN,
    )


@app.post("/tasks")
def add_task():
    form = request.form
    try:
        task = Task(
            title=parse_title(form.get("title", "")),
            priority=parse_priority(form.get("priority", Priority.MEDIUM.name)),
            due=parse_due(form.get("due", "")),
            tags=parse_tags(form.get("tags", "")),
        )
    except ValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    workspace.add(task)
    # The "task-added" category tells the page it may discard the saved draft.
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
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "board": {"name": workspace.name},
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    filename = secure_filename(f"{workspace.name}.json") or "taskboard.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board_file")
    if upload is None or upload.filename == "":
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))
    try:
        tasks = parse_board_file(upload.read())
    except ValidationError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    # Validation is complete before anything is modified, so a bad file
    # never leaves the board half-imported.
    if request.form.get("mode") == "replace":
        workspace.tasks.clear()
    for task in tasks:
        workspace.add(task)  # same id => the imported version wins
    flash(f"Imported {len(tasks)} task(s).", "info")
    return redirect(url_for("index"))


@app.errorhandler(RequestEntityTooLarge)
def too_large(_exc):
    limit_kb = app.config["MAX_CONTENT_LENGTH"] // 1024
    flash(f"Upload too large (limit is {limit_kb} KB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
