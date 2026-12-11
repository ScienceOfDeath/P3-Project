from __future__ import annotations

import json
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
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Reject oversized request bodies (e.g. huge board uploads) before they're processed.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB

# Limits shared by the "add task" form and board import.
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


# --- Validation helpers ------------------------------------------------------
# Used by both the add-task form and board import, so both inputs follow the same rules.

class ValidationError(ValueError):
    pass


def parse_title(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("Title must be text.")
    title = value.strip()
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def parse_priority(value: object) -> Priority:
    if not isinstance(value, str) or value not in Priority.__members__:
        raise ValidationError("Invalid priority.")
    return Priority[value]


def parse_due(value: object) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValidationError("Due date must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Due date must be in YYYY-MM-DD format.") from None


def parse_tags(raw: object) -> set[str]:
    """Accepts a comma-separated string (form) or a list of strings (import)."""
    if raw is None or raw == "":
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list) and all(isinstance(t, str) for t in raw):
        items = raw
    else:
        raise ValidationError("Tags must be a list of strings.")
    tags = {t.strip() for t in items if t.strip()}
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"At most {MAX_TAGS} tags are allowed.")
    if any(len(t) > MAX_TAG_LEN for t in tags):
        raise ValidationError(f"Tags must be at most {MAX_TAG_LEN} characters.")
    return tags


def parse_created_at(value: object) -> datetime:
    if not isinstance(value, str):
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return datetime.now(timezone.utc)
    # Keep everything timezone-aware so sorting never mixes naive/aware datetimes.
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValidationError("Each task must be an object.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")
    task_id = data.get("id")
    if not (isinstance(task_id, str) and _TASK_ID_RE.fullmatch(task_id)):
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


# --- Routes ------------------------------------------------------------------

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
    try:
        task = Task(
            title=parse_title(request.form.get("title", "")),
            priority=parse_priority(request.form.get("priority", Priority.MEDIUM.name)),
            due=parse_due(request.form.get("due", "")),
            tags=parse_tags(request.form.get("tags", "")),
        )
    except ValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    workspace.add(task)
    # The "task-added" category tells the page it can discard the saved draft.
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
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    filename = secure_filename(f"{workspace.name}.json") or "board.json"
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

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        flash("Invalid import mode.", "error")
        return redirect(url_for("index"))

    # Board files are plain JSON and every field is validated: never unpickle
    # or otherwise execute uploaded data.
    try:
        data = json.loads(upload.read().decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        flash("That file is not a valid board file (expected JSON).", "error")
        return redirect(url_for("index"))

    try:
        if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
            raise ValidationError("That file is not a task board export.")
        if data.get("version") != EXPORT_VERSION:
            raise ValidationError("Unsupported board file version.")
        raw_tasks = data.get("tasks")
        if not isinstance(raw_tasks, list):
            raise ValidationError("Board file has no task list.")
        if len(raw_tasks) > MAX_IMPORT_TASKS:
            raise ValidationError(f"A board file can hold at most {MAX_IMPORT_TASKS} tasks.")
        # Validate everything first so a bad file never leaves the board half-imported.
        imported: list[Task] = []
        for i, raw in enumerate(raw_tasks, start=1):
            try:
                imported.append(task_from_dict(raw))
            except ValidationError as exc:
                raise ValidationError(f"Task #{i}: {exc}") from None
    except ValidationError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    if mode == "replace":
        workspace.tasks.clear()
    for task in imported:
        workspace.add(task)  # same id => the uploaded version overwrites it
    flash(f"Imported {len(imported)} task(s) ({mode}).", "info")
    return redirect(url_for("index"))


@app.errorhandler(413)
def too_large(_exc):
    flash("Upload too large (max 1 MB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
