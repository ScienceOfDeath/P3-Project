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
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps every request body, including board uploads.
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

# Board file format. Bump EXPORT_VERSION if the shape of the file changes.
EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_IMPORT_TASKS = 1000
MAX_TITLE_LENGTH = 200
MAX_TAGS_PER_TASK = 50
MAX_TAG_LENGTH = 50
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


# --- Board export / import -------------------------------------------------

class BoardFileError(ValueError):
    """An uploaded board file is malformed. The message is shown to the user."""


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


def task_from_dict(raw: Any, position: int) -> Task:
    """Build a Task from untrusted data, applying the same rules as the add form."""
    where = f"Task {position}"
    if not isinstance(raw, dict):
        raise BoardFileError(f"{where} is not an object.")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise BoardFileError(f"{where} has no title.")
    title = title.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise BoardFileError(f"{where} has a title longer than {MAX_TITLE_LENGTH} characters.")

    priority_raw = raw.get("priority", "MEDIUM")
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardFileError(f"{where} has an unknown priority.")
    priority = Priority[priority_raw]

    due_raw = raw.get("due")
    if due_raw is None or due_raw == "":
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardFileError(f"{where} has an invalid due date.") from None
    else:
        raise BoardFileError(f"{where} has an invalid due date.")

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardFileError(f"{where} has invalid tags.")
    tags = {t.strip().lower() for t in tags_raw if t.strip()}
    if len(tags) > MAX_TAGS_PER_TASK or any(len(t) > MAX_TAG_LENGTH for t in tags):
        raise BoardFileError(f"{where} has too many tags or a tag that is too long.")

    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise BoardFileError(f"{where} has an invalid done flag.")

    # Keep the original id so re-importing the same file updates tasks instead
    # of duplicating them; anything that isn't a well-formed id gets a new one.
    task_id = raw.get("id")
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        task_id = uuid.uuid4().hex

    created_at = datetime.now(timezone.utc)
    created_raw = raw.get("created_at")
    if isinstance(created_raw, str):
        try:
            parsed = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
        except ValueError:
            raise BoardFileError(f"{where} has an invalid creation time.") from None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        created_at = parsed.astimezone(timezone.utc)
    elif created_raw is not None:
        raise BoardFileError(f"{where} has an invalid creation time.")

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


def tasks_from_board_file(data: Any) -> list[Task]:
    """Validate a whole board file. Raises before anything is changed."""
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise BoardFileError("This is not a task board file.")
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise BoardFileError("The board file has no valid version.")
    if version > EXPORT_VERSION:
        raise BoardFileError("This board file was made by a newer version of the app.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise BoardFileError("The board file has no task list.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise BoardFileError(f"A board file can hold at most {MAX_IMPORT_TASKS} tasks.")

    tasks = [task_from_dict(raw, i) for i, raw in enumerate(raw_tasks, start=1)]
    if len({t.id for t in tasks}) != len(tasks):
        raise BoardFileError("The board file contains duplicate task ids.")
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
    title = request.form.get("title","").strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        abort(400)

    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags","").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    # The "task-added" category tells the page the saved draft can be discarded.
    flash("Task added.", "task-added")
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
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    filename = f"{secure_filename(workspace.name) or 'board'}-{date.today().isoformat()}.json"
    return send_file(
        io.BytesIO(body),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )

@app.post("/import")
def import_board():
    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to import.", "error")
        return redirect(url_for("index"))

    try:
        tasks = tasks_from_board_file(json.loads(upload.read()))
    except BoardFileError as e:
        flash(f"Import failed: {e}", "error")
        return redirect(url_for("index"))
    except (ValueError, RecursionError):
        # Not UTF-8, not JSON, or absurdly nested.
        flash("Import failed: the file is not a valid board file.", "error")
        return redirect(url_for("index"))

    imported = {t.id: t for t in tasks}
    if mode == "replace":
        workspace.tasks = imported
    else:
        # Tasks with an id already on the board are overwritten, so importing
        # the same file twice doesn't create duplicates.
        workspace.tasks.update(imported)

    noun = "task" if len(tasks) == 1 else "tasks"
    flash(f"Imported {len(tasks)} {noun}.", "info")
    return redirect(url_for("index"))

@app.errorhandler(RequestEntityTooLarge)
def request_too_large(e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"That file is too large (limit {limit_mb} MB).", "error")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
