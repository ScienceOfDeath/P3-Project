from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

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
# Hard cap on request bodies (protects the board-upload endpoint).
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

MAX_TITLE_LEN = 200
MAX_TAGS = 20
MAX_TAG_LEN = 40
MAX_IMPORT_TASKS = 1000
EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
_ID_RE = re.compile(r"^[0-9a-f]{32}$")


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


# ---------------------------------------------------------------------------
# Validation helpers (shared by the add form and the board import)
# ---------------------------------------------------------------------------

class TaskValidationError(ValueError):
    pass


def parse_title(raw) -> str:
    if not isinstance(raw, str):
        raise TaskValidationError("Title must be text.")
    title = " ".join(raw.split())  # trim and collapse whitespace
    if not title:
        raise TaskValidationError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise TaskValidationError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def parse_priority(raw) -> Priority:
    if raw in (None, ""):
        return Priority.MEDIUM
    if not isinstance(raw, str) or raw.upper() not in Priority.__members__:
        raise TaskValidationError(f"Unknown priority: {raw!r}.")
    return Priority[raw.upper()]


def parse_due(raw) -> date | None:
    if raw in (None, ""):
        return None
    if not isinstance(raw, str):
        raise TaskValidationError("Due date must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise TaskValidationError(f"Invalid due date: {raw!r}.") from None


def parse_tags(raw) -> set[str]:
    if raw in (None, ""):
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list) and all(isinstance(t, str) for t in raw):
        items = raw
    else:
        raise TaskValidationError("Tags must be a list of strings.")
    tags = set()
    for item in items:
        tag = item.strip().lstrip("#").strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise TaskValidationError(f"Tag too long (max {MAX_TAG_LEN} characters): {tag[:20]!r}…")
        tags.add(tag)
    if len(tags) > MAX_TAGS:
        raise TaskValidationError(f"At most {MAX_TAGS} tags per task.")
    return tags


def parse_created_at(raw) -> datetime:
    if raw in (None, ""):
        return datetime.now(timezone.utc)
    if not isinstance(raw, str):
        raise TaskValidationError("created_at must be an ISO 8601 string.")
    value = raw.strip()
    if value.endswith("Z"):  # Python 3.10 fromisoformat doesn't accept 'Z'
        value = value[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise TaskValidationError(f"Invalid created_at: {raw!r}.") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def task_from_dict(data) -> Task:
    if not isinstance(data, dict):
        raise TaskValidationError("Each task must be an object.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise TaskValidationError("'done' must be true or false.")
    task_id = data.get("id")
    if not (isinstance(task_id, str) and _ID_RE.match(task_id)):
        task_id = uuid.uuid4().hex
    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority")),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        id=task_id,
        created_at=parse_created_at(data.get("created_at")),
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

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
            priority=parse_priority(request.form.get("priority")),
            due=parse_due(request.form.get("due")),
            tags=parse_tags(request.form.get("tags")),
        )
    except TaskValidationError as exc:
        # Draft stays in the browser's storage, so the user's input is restored.
        flash(str(exc), "error")
        return redirect(url_for("index"))
    workspace.add(task)
    # Tells the page the submission succeeded, so it can discard the saved draft.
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
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    data = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", workspace.name).strip("-") or "board"
    filename = f"{safe_name}-{date.today().isoformat()}.json"
    return send_file(
        io.BytesIO(data),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        payload = json.loads(upload.read().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("That file isn't a valid board export (could not read JSON).", "error")
        return redirect(url_for("index"))

    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        flash("That file isn't a taskboard export.", "error")
        return redirect(url_for("index"))
    if payload.get("version") != EXPORT_VERSION:
        flash(f"Unsupported board file version: {payload.get('version')!r}.", "error")
        return redirect(url_for("index"))

    raw_tasks = payload.get("tasks")
    if not isinstance(raw_tasks, list):
        flash("Board file has no task list.", "error")
        return redirect(url_for("index"))
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        flash(f"Board file has too many tasks (max {MAX_IMPORT_TASKS}).", "error")
        return redirect(url_for("index"))

    # Validate everything before touching the board, so a bad file changes nothing.
    imported: list[Task] = []
    for i, raw in enumerate(raw_tasks, start=1):
        try:
            imported.append(task_from_dict(raw))
        except TaskValidationError as exc:
            flash(f"Task #{i} in the file is invalid: {exc} Nothing was imported.", "error")
            return redirect(url_for("index"))

    replace = request.form.get("mode") == "replace"
    if replace:
        workspace.tasks.clear()
    for task in imported:
        workspace.add(task)  # same id => imported version wins

    verb = "Replaced board with" if replace else "Imported"
    flash(f"{verb} {len(imported)} task(s).", "info")
    return redirect(url_for("index"))


@app.errorhandler(413)
def too_large(_err):
    flash("Upload too large (max 1 MiB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
