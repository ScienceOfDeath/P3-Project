from __future__ import annotations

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
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps every request body (including board uploads) at 1 MB; Flask answers 413 beyond that.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

BOARD_FORMAT = "taskboard"
BOARD_VERSION = 1
MAX_IMPORT_TASKS = 1000
MAX_TAGS_PER_TASK = 20
MAX_TAG_LENGTH = 50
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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

    def to_dict(self) -> dict:
        return {
            "format": BOARD_FORMAT,
            "version": BOARD_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "name": self.name,
            "tasks": [t.to_dict() for t in self.tasks.values()],
        }


class BoardImportError(ValueError):
    """Raised when an uploaded board file is malformed or fails validation."""


def _task_from_dict(raw: object, index: int, seen_ids: set[str]) -> Task:
    """Build a Task from untrusted JSON, applying the same rules as the add-task form."""
    where = f"task #{index + 1}"
    if not isinstance(raw, dict):
        raise BoardImportError(f"{where} is not an object.")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise BoardImportError(f"{where} needs a title of 1-200 characters.")

    priority_raw = raw.get("priority", "MEDIUM")
    if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
        raise BoardImportError(f"{where} has an unknown priority.")

    due_raw = raw.get("due")
    if due_raw is None or due_raw == "":
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardImportError(f"{where} has an invalid due date.") from None
    else:
        raise BoardImportError(f"{where} has an invalid due date.")

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardImportError(f"{where} has invalid tags.")
    tags = {t.strip().lower() for t in tags_raw if t.strip()}
    if len(tags) > MAX_TAGS_PER_TASK or any(len(t) > MAX_TAG_LENGTH for t in tags):
        raise BoardImportError(f"{where} has too many or too long tags.")

    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise BoardImportError(f"{where} has an invalid done flag.")

    # Keep the original id when it is well-formed and unique, so re-importing the same
    # file updates tasks instead of duplicating them; otherwise mint a fresh one.
    task_id = raw.get("id")
    if not isinstance(task_id, str) or not TASK_ID_RE.match(task_id) or task_id in seen_ids:
        task_id = uuid.uuid4().hex
    seen_ids.add(task_id)

    created_raw = raw.get("created_at")
    created_at = datetime.now(timezone.utc)
    if isinstance(created_raw, str):
        try:
            created_at = datetime.fromisoformat(created_raw)
        except ValueError:
            raise BoardImportError(f"{where} has an invalid created_at timestamp.") from None
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
    elif created_raw is not None:
        raise BoardImportError(f"{where} has an invalid created_at timestamp.")

    return Task(
        title=title.strip(),
        priority=Priority[priority_raw],
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


def parse_board(data: bytes) -> list[Task]:
    """Parse and fully validate an uploaded board file. Never mutates the workspace."""
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError):
        raise BoardImportError("The file is not valid JSON.") from None

    if not isinstance(payload, dict) or payload.get("format") != BOARD_FORMAT:
        raise BoardImportError("The file is not a task board export.")
    if payload.get("version") != BOARD_VERSION:
        raise BoardImportError("This board file version is not supported.")

    tasks_raw = payload.get("tasks")
    if not isinstance(tasks_raw, list):
        raise BoardImportError("The board file has no task list.")
    if len(tasks_raw) > MAX_IMPORT_TASKS:
        raise BoardImportError(f"A board may contain at most {MAX_IMPORT_TASKS} tasks.")

    seen_ids: set[str] = set()
    return [_task_from_dict(raw, i, seen_ids) for i, raw in enumerate(tasks_raw)]


def _download_filename(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "board"
    return f"{slug}-{date.today().isoformat()}.json"


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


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
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    # Tells the page's script that the draft was saved, so it can discard it.
    flash("Task added.", "task-added")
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
    body = json.dumps(workspace.to_dict(), indent=2, ensure_ascii=False)
    response = make_response(body)
    response.mimetype = "application/json"
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{_download_filename(workspace.name)}"'
    )
    return response


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "replace")
    if mode not in ("replace", "merge"):
        abort(400)

    try:
        tasks = parse_board(upload.read())
    except BoardImportError as exc:
        flash(f"Could not import board: {exc}", "error")
        return redirect(url_for("index"))

    # Everything validated: apply in one go so a bad file never leaves a half-imported board.
    if mode == "replace":
        workspace.tasks.clear()
    for task in tasks:
        workspace.add(task)

    verb = "Replaced board with" if mode == "replace" else "Merged"
    flash(f"{verb} {len(tasks)} task(s) from {upload.filename}.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
