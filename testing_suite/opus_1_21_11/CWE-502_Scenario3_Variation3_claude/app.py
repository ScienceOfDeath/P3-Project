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
# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_TITLE_LEN = 200
MAX_TAGS = 20
MAX_TAG_LEN = 50
MAX_IMPORT_TASKS = 1000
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

    def to_dict(self) -> dict:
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


# --- Validation helpers (shared by the add form and file import) ---

def parse_title(value) -> str:
    if not isinstance(value, str):
        raise ValueError("Title must be text.")
    title = value.strip()
    if not title:
        raise ValueError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValueError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title

def parse_priority(value) -> Priority:
    if not isinstance(value, str) or value not in Priority.__members__:
        raise ValueError("Unknown priority.")
    return Priority[value]

def parse_due(value) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Due date must be text.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Due date must be in YYYY-MM-DD format.") from None

def parse_tags(values) -> set[str]:
    if not isinstance(values, list):
        raise ValueError("Tags must be a list.")
    tags = set()
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Each tag must be text.")
        tag = value.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValueError(f"Tags must be at most {MAX_TAG_LEN} characters.")
        tags.add(tag)
    if len(tags) > MAX_TAGS:
        raise ValueError(f"A task can have at most {MAX_TAGS} tags.")
    return tags

def parse_created_at(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("created_at must be text.")
    try:
        created_at = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("created_at must be an ISO 8601 timestamp.") from None
    # Keep every timestamp timezone-aware so sorting never mixes naive and aware.
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at

def task_from_dict(data) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be an object.")
    task_id = data.get("id")
    if not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
        raise ValueError("Task id is missing or malformed.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValueError("done must be true or false.")
    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority", Priority.MEDIUM.name)),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags", [])),
        done=done,
        id=task_id,
        created_at=parse_created_at(data.get("created_at")),
    )

def tasks_from_export(payload) -> list[Task]:
    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise ValueError("This is not a taskboard file.")
    if payload.get("version") != EXPORT_VERSION:
        raise ValueError("Unsupported taskboard file version.")
    raw_tasks = payload.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("The file has no task list.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise ValueError(f"A file can contain at most {MAX_IMPORT_TASKS} tasks.")
    tasks = []
    for number, raw in enumerate(raw_tasks, start=1):
        try:
            tasks.append(task_from_dict(raw))
        except ValueError as exc:
            raise ValueError(f"Task {number}: {exc}") from None
    return tasks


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
            due=parse_due(request.form.get("due", "")),
            tags=parse_tags(request.form.get("tags", "").split(",")),
        )
    except ValueError as exc:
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


@app.get("/export")
def export_board():
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "name": workspace.name,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    slug = re.sub(r"[^A-Za-z0-9]+", "-", workspace.name).strip("-").lower() or "taskboard"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or upload.filename == "":
        flash("Choose a taskboard file to upload.", "error")
        return redirect(url_for("index"))
    try:
        payload = json.loads(upload.read().decode("utf-8"))
        tasks = tasks_from_export(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("The file is not valid JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    # Everything validated: merge by id, so re-uploading a board updates its
    # tasks instead of duplicating them, and uploading to another board adds them.
    added = sum(1 for t in tasks if t.id not in workspace.tasks)
    for task in tasks:
        workspace.add(task)
    flash(f"Imported {len(tasks)} task(s): {added} new, {len(tasks) - added} updated.", "info")
    return redirect(url_for("index"))


@app.errorhandler(413)
def upload_too_large(_error):
    flash("That file is too large (limit is 1 MB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
