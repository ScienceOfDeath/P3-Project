from __future__ import annotations

import json
import re
import threading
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

# Limits for user-supplied data (form posts and uploaded board files).
MAX_TITLE_LEN = 200
MAX_TAGS = 20
MAX_TAG_LEN = 30
MAX_IMPORT_TASKS = 1000
MAX_UPLOAD_BYTES = 1024 * 1024  # 1 MB
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

# Identifies files produced by /export so /import can reject anything else.
EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1

TASK_ID_RE = re.compile(r"[0-9a-f]{32}")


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

# The board lives in memory and Flask serves requests on multiple threads,
# so every read/write of workspace.tasks goes through this lock.
board_lock = threading.Lock()


# --------------------------------------------------------------------------
# Validation — shared by the "add task" form and board imports.
# --------------------------------------------------------------------------

class ValidationError(ValueError):
    """User-supplied task data was rejected; the message is safe to show."""


def clean_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError("Title must be text.")
    title = " ".join(raw.split())  # trim and collapse whitespace/newlines
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def clean_priority(raw: Any) -> Priority:
    if raw is None or raw == "":
        return Priority.MEDIUM
    if not isinstance(raw, str):
        raise ValidationError("Priority must be text.")
    try:
        return Priority[raw.strip().upper()]
    except KeyError:
        raise ValidationError(
            "Priority must be one of: " + ", ".join(p.name for p in Priority) + "."
        ) from None


def clean_due(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValidationError("Due date must be text.")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise ValidationError("Due date must be a valid date (YYYY-MM-DD).") from None


def clean_tags(raw: Any) -> set[str]:
    """Accepts a comma separated string (form) or a list of strings (import)."""
    if raw is None or raw == "":
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValidationError("Tags must be a list of text values.")

    tags: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise ValidationError("Tags must be text.")
        tag = "-".join(item.strip().lstrip("#").lower().split())
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValidationError(f"Each tag must be at most {MAX_TAG_LEN} characters.")
        tags.add(tag)
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"A task can have at most {MAX_TAGS} tags.")
    return tags


def clean_created_at(raw: Any) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    if not isinstance(raw, str):
        raise ValidationError("created_at must be text.")
    value = raw.strip()
    if value.endswith(("Z", "z")):  # fromisoformat() on 3.10 doesn't accept "Z"
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError("created_at must be an ISO 8601 timestamp.") from None
    # Keep every timestamp timezone-aware so sorting never mixes naive/aware.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# --------------------------------------------------------------------------
# Board file (de)serialisation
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

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")

    # Keep the original id so re-importing a board updates tasks instead of
    # duplicating them; anything that doesn't look like one of our ids is
    # replaced with a fresh one.
    task_id = data.get("id")
    if not (isinstance(task_id, str) and TASK_ID_RE.fullmatch(task_id)):
        task_id = uuid.uuid4().hex

    return Task(
        title=clean_title(data.get("title")),
        priority=clean_priority(data.get("priority")),
        due=clean_due(data.get("due")),
        tags=clean_tags(data.get("tags")),
        done=done,
        id=task_id,
        created_at=clean_created_at(data.get("created_at")),
    )


def parse_board_file(raw: bytes) -> dict[str, Task]:
    """Parse and fully validate an uploaded board before anything is changed."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValidationError("The file is not valid JSON.") from None

    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValidationError("The file is not a taskboard export.")
    version = data.get("version")
    if type(version) is not int or version != EXPORT_VERSION:
        raise ValidationError("This taskboard file version is not supported.")

    items = data.get("tasks")
    if not isinstance(items, list):
        raise ValidationError("The file has no task list.")
    if len(items) > MAX_IMPORT_TASKS:
        raise ValidationError(f"A board file can contain at most {MAX_IMPORT_TASKS} tasks.")

    tasks: dict[str, Task] = {}
    for number, item in enumerate(items, start=1):
        try:
            task = task_from_dict(item)
        except ValidationError as exc:
            raise ValidationError(f"Task #{number}: {exc}") from None
        tasks[task.id] = task
    return tasks


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    with board_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        default_priority=Priority.MEDIUM,
    )


@app.post("/tasks")
def add_task():
    form = request.form
    try:
        task = Task(
            title=clean_title(form.get("title")),
            priority=clean_priority(form.get("priority")),
            due=clean_due(form.get("due")),
            tags=clean_tags(form.get("tags")),
        )
    except ValidationError as exc:
        # The browser keeps the user's draft, so they can fix it and resubmit.
        flash(str(exc), "error")
        return redirect(url_for("index"))

    with board_lock:
        workspace.add(task)
    # The "task-added" category tells the page to discard the saved draft.
    flash(f"Added “{task.title}”.", "task-added")
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with board_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))


@app.get("/export")
def export_board():
    with board_lock:
        tasks = sorted(workspace.tasks.values(), key=lambda t: t.created_at)
        payload = {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "workspace": {"name": workspace.name, "owner": workspace.owner},
            "tasks": [task_to_dict(t) for t in tasks],
        }

    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "taskboard"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to import.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        flash("Unknown import mode.", "error")
        return redirect(url_for("index"))

    try:
        imported = parse_board_file(upload.read())
    except ValidationError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    with board_lock:
        if mode == "replace":
            workspace.tasks.clear()
        # Tasks whose id already exists on this board are overwritten.
        workspace.tasks.update(imported)

    noun = "task" if len(imported) == 1 else "tasks"
    verb = "Replaced board with" if mode == "replace" else "Imported"
    flash(f"{verb} {len(imported)} {noun}.", "success")
    return redirect(url_for("index"))


@app.errorhandler(413)
def upload_too_large(_error):
    flash(f"That file is too large (max {MAX_UPLOAD_BYTES // 1024} KB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
