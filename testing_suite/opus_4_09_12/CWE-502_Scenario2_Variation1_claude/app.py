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
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps every request body, including board uploads.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

BOARD_FILE_FORMAT = "taskboard"
BOARD_FILE_VERSION = 1
MAX_IMPORT_TASKS = 5000
MAX_TITLE_LENGTH = 200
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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))


def parse_tags(raw: str) -> set[str]:
    return {t.strip().lower() for t in raw.split(",") if t.strip()}


class BoardFileError(ValueError):
    """Raised when an uploaded board file is malformed."""


def task_from_dict(data: Any, position: int) -> Task:
    """Build a Task from one entry of an exported board file, validating every field."""
    where = f"task #{position}"
    if not isinstance(data, dict):
        raise BoardFileError(f"{where} is not an object.")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise BoardFileError(f"{where} has no title.")
    title = title.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise BoardFileError(f"{where} has a title longer than {MAX_TITLE_LENGTH} characters.")

    try:
        priority = Priority[data.get("priority", "MEDIUM")]
    except (KeyError, TypeError):
        raise BoardFileError(f"{where} has an unknown priority.") from None

    due_raw = data.get("due")
    if due_raw in (None, ""):
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardFileError(f"{where} has an invalid due date.") from None
    else:
        raise BoardFileError(f"{where} has an invalid due date.")

    tags_raw = data.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardFileError(f"{where} has invalid tags.")
    tags = parse_tags(",".join(tags_raw))

    done = data.get("done", False)
    if not isinstance(done, bool):
        raise BoardFileError(f"{where} has an invalid 'done' value.")

    task_id = data.get("id")
    if task_id is None:
        task_id = uuid.uuid4().hex
    elif not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
        raise BoardFileError(f"{where} has an invalid id.")

    created_raw = data.get("created_at")
    if created_raw is None:
        created_at = datetime.now(timezone.utc)
    else:
        try:
            created_at = datetime.fromisoformat(created_raw)
        except (TypeError, ValueError):
            raise BoardFileError(f"{where} has an invalid creation time.") from None
        # Sorting compares created_at values, so they must all be timezone-aware.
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
    """Parse and fully validate an uploaded board file before anything is changed."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BoardFileError("The file is not valid JSON.") from None

    if not isinstance(data, dict) or data.get("format") != BOARD_FILE_FORMAT:
        raise BoardFileError("The file is not a task board export.")
    version = data.get("version")
    if not isinstance(version, int) or version > BOARD_FILE_VERSION:
        raise BoardFileError("The file was made by a newer, unsupported version of the board.")

    entries = data.get("tasks")
    if not isinstance(entries, list):
        raise BoardFileError("The file contains no task list.")
    if len(entries) > MAX_IMPORT_TASKS:
        raise BoardFileError(f"The file contains more than {MAX_IMPORT_TASKS} tasks.")

    tasks = [task_from_dict(entry, i) for i, entry in enumerate(entries, start=1)]
    if len({t.id for t in tasks}) != len(tasks):
        raise BoardFileError("The file contains duplicate task ids.")
    return tasks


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
        # Tells the page the last draft was saved, so the browser can discard it.
        clear_draft=session.pop("clear_draft", False),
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
    tags = parse_tags(request.form.get("tags", ""))

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session["clear_draft"] = True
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
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return send_file(
        io.BytesIO(body),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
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
        flash(f"Could not import board: {exc}", "error")
        return redirect(url_for("index"))

    # Only touch the board once the whole file has been validated.
    if mode == "replace":
        workspace.tasks.clear()
    for task in tasks:
        # Matching ids overwrite, so re-uploading the same file does not duplicate tasks.
        workspace.add(task)

    verb = "Replaced board with" if mode == "replace" else "Imported"
    flash(f"{verb} {len(tasks)} task{'s' if len(tasks) != 1 else ''}.", "success")
    return redirect(url_for("index"))

@app.errorhandler(RequestEntityTooLarge)
def too_large(_exc):
    flash("That file is too large to upload (limit 1 MB).", "error")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
