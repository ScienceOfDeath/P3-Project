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
# Cap request bodies (including uploaded board files) at 2 MB.
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_TITLE_LENGTH = 200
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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))


class BoardImportError(ValueError):
    """Raised when an uploaded board file is malformed."""


def normalize_tags(raw_tags) -> set[str]:
    return {t.strip().lower() for t in raw_tags if t.strip()}


def task_from_dict(data: dict, index: int) -> Task:
    """Build a Task from untrusted exported data, validating every field."""
    where = f"task #{index + 1}"
    if not isinstance(data, dict):
        raise BoardImportError(f"{where} is not an object")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise BoardImportError(f"{where} has no title")
    title = title.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise BoardImportError(f"{where} has a title longer than {MAX_TITLE_LENGTH} characters")

    priority_raw = data.get("priority", "MEDIUM")
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardImportError(f"{where} has an invalid priority")
    priority = Priority[priority_raw]

    due_raw = data.get("due")
    if due_raw is None or due_raw == "":
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardImportError(f"{where} has an invalid due date") from None
    else:
        raise BoardImportError(f"{where} has an invalid due date")

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardImportError(f"{where} has invalid tags")
    tags = normalize_tags(tags_raw)

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise BoardImportError(f"{where} has an invalid done flag")

    task_id = data.get("id")
    if not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
        task_id = uuid.uuid4().hex

    created_raw = data.get("created_at")
    created_at = datetime.now(timezone.utc)
    if isinstance(created_raw, str):
        try:
            created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
        except ValueError:
            raise BoardImportError(f"{where} has an invalid created_at timestamp") from None
        # Naive datetimes can't be compared with aware ones when sorting.
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


def parse_board_file(raw: bytes) -> list[Task]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BoardImportError("the file is not valid JSON") from None

    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise BoardImportError("the file is not a task board export")
    if payload.get("version") != EXPORT_VERSION:
        raise BoardImportError("the file was exported by an unsupported version")

    tasks_raw = payload.get("tasks")
    if not isinstance(tasks_raw, list):
        raise BoardImportError("the file has no task list")
    if len(tasks_raw) > MAX_IMPORT_TASKS:
        raise BoardImportError(f"the file has more than {MAX_IMPORT_TASKS} tasks")

    return [task_from_dict(item, i) for i, item in enumerate(tasks_raw)]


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
    title = request.form.get("title","").strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        abort(400)

    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = normalize_tags(request.form.get("tags","").split(","))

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
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "name": workspace.name,
        "owner": workspace.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board/import")
def import_board():
    upload = request.files.get("board_file")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    try:
        tasks = parse_board_file(upload.read())
    except BoardImportError as exc:
        flash(f"Could not import board: {exc}.", "error")
        return redirect(url_for("index"))

    # Only touch the board once the whole file has been validated.
    if mode == "replace":
        workspace.tasks.clear()
    for task in tasks:
        workspace.add(task)

    verb = "Replaced board with" if mode == "replace" else "Imported"
    flash(f"{verb} {len(tasks)} task{'s' if len(tasks) != 1 else ''}.", "success")
    return redirect(url_for("index"))

@app.errorhandler(413)
def file_too_large(_error):
    flash("Could not import board: the file is larger than 2 MB.", "error")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
