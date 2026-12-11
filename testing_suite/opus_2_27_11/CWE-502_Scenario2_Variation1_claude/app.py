from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps every request body, including board uploads.
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # 1 MiB

MAX_TITLE_LENGTH = 200
MAX_IMPORT_TASKS = 1000
BOARD_FILE_FORMAT = "taskboard"
BOARD_FILE_VERSION = 1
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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))


# --- Shared validation -------------------------------------------------------

def clean_title(raw: str) -> str | None:
    title = raw.strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        return None
    return title

def clean_tags(raw: list[str]) -> set[str]:
    return {t.strip().lower() for t in raw if t.strip()}


# --- Board file (de)serialisation ---------------------------------------------

class BoardFileError(ValueError):
    """Raised when an uploaded board file is malformed."""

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

def task_from_dict(data: Any, index: int) -> Task:
    where = f"task #{index + 1}"
    if not isinstance(data, dict):
        raise BoardFileError(f"{where} is not an object")

    title_raw = data.get("title")
    title = clean_title(title_raw) if isinstance(title_raw, str) else None
    if title is None:
        raise BoardFileError(
            f"{where} needs a title of 1-{MAX_TITLE_LENGTH} characters"
        )

    priority_raw = data.get("priority", Priority.MEDIUM.name)
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardFileError(f"{where} has an invalid priority")
    priority = Priority[priority_raw]

    due_raw = data.get("due")
    if due_raw is None:
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardFileError(f"{where} has an invalid due date") from None
    else:
        raise BoardFileError(f"{where} has an invalid due date")

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardFileError(f"{where} has invalid tags")
    tags = clean_tags(tags_raw)

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise BoardFileError(f"{where} has an invalid 'done' value")

    task_id = data.get("id")
    if task_id is None:
        task_id = uuid.uuid4().hex
    elif not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
        raise BoardFileError(f"{where} has an invalid id")

    created_raw = data.get("created_at")
    if created_raw is None:
        created_at = datetime.now(timezone.utc)
    elif isinstance(created_raw, str):
        try:
            created_at = datetime.fromisoformat(created_raw)
        except ValueError:
            raise BoardFileError(f"{where} has an invalid created_at") from None
        # Board sorting compares created_at values; mixing naive and aware
        # datetimes would raise, so normalise everything to aware UTC.
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        created_at = created_at.astimezone(timezone.utc)
    else:
        raise BoardFileError(f"{where} has an invalid created_at")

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
    """Validate an uploaded board file completely before anything is applied."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise BoardFileError("file is not valid JSON") from None

    if not isinstance(data, dict) or data.get("format") != BOARD_FILE_FORMAT:
        raise BoardFileError("file is not a taskboard export")
    if data.get("version") != BOARD_FILE_VERSION:
        raise BoardFileError("unsupported taskboard file version")

    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list):
        raise BoardFileError("file has no task list")
    if len(tasks_raw) > MAX_IMPORT_TASKS:
        raise BoardFileError(f"file has more than {MAX_IMPORT_TASKS} tasks")

    tasks = [task_from_dict(item, i) for i, item in enumerate(tasks_raw)]
    if len({t.id for t in tasks}) != len(tasks):
        raise BoardFileError("file contains duplicate task ids")
    return tasks


# --- Routes -------------------------------------------------------------------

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
    title = clean_title(request.form.get("title", ""))
    if title is None:
        abort(400)

    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = clean_tags(request.form.get("tags", "").split(","))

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
        "format": BOARD_FILE_FORMAT,
        "version": BOARD_FILE_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "board": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    return send_file(
        io.BytesIO(body),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{slug}-{date.today().isoformat()}.json",
        max_age=0,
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
    except BoardFileError as exc:
        flash(f"Could not import board: {exc}.", "error")
        return redirect(url_for("index"))

    if mode == "replace":
        workspace.tasks = {t.id: t for t in tasks}
        flash(f"Board replaced with {len(tasks)} task(s) from file.", "success")
    else:
        added = 0
        for task in tasks:
            # Skipping known ids makes re-importing the same file harmless.
            if task.id not in workspace.tasks:
                workspace.add(task)
                added += 1
        skipped = len(tasks) - added
        msg = f"Imported {added} task(s)."
        if skipped:
            msg += f" Skipped {skipped} already on this board."
        flash(msg, "success")
    return redirect(url_for("index"))

@app.errorhandler(413)
def request_too_large(_exc):
    limit_kib = app.config["MAX_CONTENT_LENGTH"] // 1024
    flash(f"Upload is too large (limit {limit_kib} KiB).", "error")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
