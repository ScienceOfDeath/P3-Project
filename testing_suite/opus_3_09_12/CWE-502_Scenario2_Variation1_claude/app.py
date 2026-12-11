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
# Caps every request body, including board uploads.
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_IMPORT_TASKS = 5000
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

    @classmethod
    def from_dict(cls, data: object) -> Task:
        """Build a Task from untrusted imported data, raising ValueError if invalid."""
        if not isinstance(data, dict):
            raise ValueError("each task must be an object")

        title = clean_title(data.get("title"))

        priority_raw = data.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError(f"invalid priority for task {title!r}")
        priority = Priority[priority_raw]

        due_raw = data.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError:
                raise ValueError(f"invalid due date for task {title!r}") from None
        else:
            raise ValueError(f"invalid due date for task {title!r}")

        tags_raw = data.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError(f"tags for task {title!r} must be a list of strings")
        tags = clean_tags(tags_raw)

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"'done' for task {title!r} must be true or false")

        task = cls(title=title, priority=priority, due=due, tags=tags, done=done)

        task_id = data.get("id")
        if isinstance(task_id, str) and TASK_ID_RE.fullmatch(task_id):
            task.id = task_id

        created_raw = data.get("created_at")
        if isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError:
                raise ValueError(f"invalid created_at for task {title!r}") from None
            # Naive and aware datetimes can't be compared when sorting the board.
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            task.created_at = created_at

        return task

@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

def clean_title(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("task title must be text")
    title = raw.strip()
    if not title:
        raise ValueError("task title cannot be empty")
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"task title is longer than {MAX_TITLE_LENGTH} characters")
    return title

def clean_tags(raw_tags: list[str]) -> set[str]:
    return {t.strip().lower() for t in raw_tags if t.strip()}

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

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
        title = clean_title(request.form.get("title", ""))
    except ValueError:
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
    # Tells the page the server accepted the task, so the saved draft can be cleared.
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
    now = datetime.now(timezone.utc)
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": now.isoformat(),
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    filename = f"taskboard-{now:%Y-%m-%d}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

def parse_board_file(raw: bytes) -> list[Task]:
    """Parse and validate an exported board. Raises ValueError with a user-facing message."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("The file is not valid JSON.") from None

    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValueError("The file is not a taskboard export.")
    if data.get("version") != EXPORT_VERSION:
        raise ValueError(f"Unsupported taskboard file version: {data.get('version')!r}.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("The file has no task list.")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise ValueError(f"The file has more than {MAX_IMPORT_TASKS} tasks.")

    tasks = []
    for i, raw_task in enumerate(raw_tasks, start=1):
        try:
            tasks.append(Task.from_dict(raw_task))
        except ValueError as e:
            raise ValueError(f"Task #{i}: {e}.") from None
    return tasks

@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    try:
        tasks = parse_board_file(upload.read())
    except ValueError as e:
        flash(f"Import failed: {e}", "error")
        return redirect(url_for("index"))

    # Everything is validated before the board is touched, so a bad file changes nothing.
    if mode == "replace":
        workspace.tasks.clear()
    for task in tasks:
        workspace.add(task)

    verb = "Replaced the board with" if mode == "replace" else "Imported"
    flash(f"{verb} {len(tasks)} task{'s' if len(tasks) != 1 else ''}.", "info")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
