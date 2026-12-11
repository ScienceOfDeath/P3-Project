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

MAX_TITLE_LEN = 200
MAX_TAG_LEN = 50
MAX_TAGS_PER_TASK = 20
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


# --------------------------------------------------------------------------
# Validation helpers (shared by the add form and the board upload)
# --------------------------------------------------------------------------

class ValidationError(ValueError):
    pass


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
    if not isinstance(raw, str) or raw not in Priority.__members__:
        raise ValidationError("Unknown priority.")
    return Priority[raw]


def parse_due(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValidationError("Due date must be YYYY-MM-DD.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError("Due date must be YYYY-MM-DD.") from None


def parse_tags(raw: Any) -> set[str]:
    if raw is None or raw == "":
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValidationError("Tags must be a list of text.")
    tags: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise ValidationError("Tags must be a list of text.")
        tag = item.strip().lstrip("#").strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValidationError(f"Tags must be at most {MAX_TAG_LEN} characters.")
        tags.add(tag)
    if len(tags) > MAX_TAGS_PER_TASK:
        raise ValidationError(f"A task can have at most {MAX_TAGS_PER_TASK} tags.")
    return tags


def parse_created_at(raw: Any) -> datetime:
    if not isinstance(raw, str):
        return datetime.now(timezone.utc)
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


# --------------------------------------------------------------------------
# Board (de)serialisation — plain JSON, never pickle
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
    task_id = data.get("id")
    if not isinstance(task_id, str) or not _TASK_ID_RE.match(task_id):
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


def board_from_json(raw: bytes) -> list[Task]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValidationError("The file is not a valid board export (JSON).") from None
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValidationError("The file is not a task board export.")
    if data.get("version") != EXPORT_VERSION:
        raise ValidationError("Unsupported board file version.")
    tasks = data.get("tasks")
    if not isinstance(tasks, list):
        raise ValidationError("The board file has no task list.")
    if len(tasks) > MAX_IMPORT_TASKS:
        raise ValidationError(f"A board file can contain at most {MAX_IMPORT_TASKS} tasks.")
    parsed = []
    for i, item in enumerate(tasks, start=1):
        try:
            parsed.append(task_from_dict(item))
        except ValidationError as exc:
            raise ValidationError(f"Task #{i}: {exc}") from None
    return parsed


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
    flash(f"Added “{task.title}”.", "task_added")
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
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="taskboard-{stamp}.json"'},
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or upload.filename == "":
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))
    try:
        tasks = board_from_json(upload.read())
    except ValidationError as exc:
        # Nothing is applied unless the whole file is valid.
        flash(f"Upload failed: {exc}", "error")
        return redirect(url_for("index"))

    if request.form.get("mode") == "replace":
        workspace.tasks.clear()
    added = updated = 0
    for task in tasks:
        if task.id in workspace.tasks:
            updated += 1
        else:
            added += 1
        workspace.add(task)
    flash(f"Board uploaded: {added} task(s) added, {updated} updated.", "success")
    return redirect(url_for("index"))


@app.errorhandler(413)
def too_large(_err):
    flash("Upload failed: the file is larger than 1 MB.", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
