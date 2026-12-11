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

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Uploaded board files are rejected (HTTP 413) above this size.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_TAGS = 20
MAX_TAG_LENGTH = 50
MAX_IMPORT_TASKS = 5000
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


class ValidationError(ValueError):
    """Raised when user-supplied task data is invalid."""


# --------------------------------------------------------------------------
# Parsing / validation helpers (shared by the add form and file import)
# --------------------------------------------------------------------------

def parse_title(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValidationError("Title must be text.")
    title = raw.strip()
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > MAX_TITLE_LENGTH:
        raise ValidationError(f"Title must be at most {MAX_TITLE_LENGTH} characters.")
    return title


def parse_priority(raw: object) -> Priority:
    if raw is None or raw == "":
        return Priority.MEDIUM
    if not isinstance(raw, str) or raw.upper() not in Priority.__members__:
        raise ValidationError(f"Unknown priority: {raw!r}.")
    return Priority[raw.upper()]


def parse_due(raw: object) -> date | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValidationError("Due date must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise ValidationError(f"Invalid due date: {raw!r} (expected YYYY-MM-DD).") from None


def parse_tags(raw: object) -> set[str]:
    if raw is None or raw == "":
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list) and all(isinstance(t, str) for t in raw):
        items = raw
    else:
        raise ValidationError("Tags must be a comma separated string or a list of strings.")
    tags = {t.strip().lstrip("#").lower() for t in items}
    tags.discard("")
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"At most {MAX_TAGS} tags are allowed.")
    for tag in tags:
        if len(tag) > MAX_TAG_LENGTH:
            raise ValidationError(f"Tags must be at most {MAX_TAG_LENGTH} characters.")
    return tags


def parse_created_at(raw: object) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    if not isinstance(raw, str):
        raise ValidationError("created_at must be an ISO 8601 string.")
    try:
        # Python < 3.11 does not understand a trailing "Z".
        value = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError(f"Invalid created_at: {raw!r}.") from None
    # Sorting compares created_at values; mixing naive and aware datetimes
    # would raise TypeError, so normalise everything to aware UTC.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# --------------------------------------------------------------------------
# Serialisation
# --------------------------------------------------------------------------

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


def task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValidationError("Each task must be an object.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")
    task = Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority")),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        created_at=parse_created_at(data.get("created_at")),
    )
    # Keep the original id when it is well-formed, so re-importing a board
    # updates existing tasks instead of duplicating them.
    raw_id = data.get("id")
    if isinstance(raw_id, str) and TASK_ID_RE.match(raw_id):
        task.id = raw_id
    return task


def board_to_dict(ws: Workspace) -> dict:
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "workspace": {"name": ws.name, "owner": ws.owner},
        "tasks": [task_to_dict(t) for t in ws.tasks.values()],
    }


def tasks_from_board_dict(data: object) -> list[Task]:
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValidationError("This file is not a taskboard export.")
    if data.get("version") != EXPORT_VERSION:
        raise ValidationError(f"Unsupported taskboard file version: {data.get('version')!r}.")
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValidationError("The file does not contain a task list.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise ValidationError(f"Too many tasks (max {MAX_IMPORT_TASKS}).")
    tasks = []
    for i, raw in enumerate(raw_tasks, start=1):
        try:
            tasks.append(task_from_dict(raw))
        except ValidationError as e:
            raise ValidationError(f"Task #{i}: {e}") from None
    return tasks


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
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )


@app.post("/tasks")
def add_task():
    try:
        task = Task(
            title=parse_title(request.form.get("title", "")),
            priority=parse_priority(request.form.get("priority")),
            due=parse_due(request.form.get("due")),
            tags=parse_tags(request.form.get("tags")),
        )
    except ValidationError as e:
        flash(str(e), "error")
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


@app.get("/export")
def export_board():
    payload = json.dumps(board_to_dict(workspace), indent=2, ensure_ascii=False)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", workspace.name).strip("-") or "board"
    filename = f"{safe_name}-{date.today().isoformat()}.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board_file")
    if upload is None or upload.filename == "":
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        flash("Unknown import mode.", "error")
        return redirect(url_for("index"))

    try:
        data = json.loads(upload.read().decode("utf-8-sig"))
        tasks = tasks_from_board_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("The uploaded file is not valid JSON.", "error")
        return redirect(url_for("index"))
    except ValidationError as e:
        flash(f"Import failed: {e}", "error")
        return redirect(url_for("index"))

    # Everything validated: apply the import all at once.
    if mode == "replace":
        workspace.tasks.clear()
    added = updated = 0
    for task in tasks:
        if task.id in workspace.tasks:
            updated += 1
        else:
            added += 1
        workspace.add(task)

    flash(f"Imported {len(tasks)} task(s): {added} added, {updated} updated.", "info")
    return redirect(url_for("index"))


@app.errorhandler(413)
def file_too_large(_e):
    flash("The uploaded file is too large (max 1 MB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
