from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Caps the size of uploaded board files (and any other request body).
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
MAX_IMPORT_TASKS = 5000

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
    if not title or len(title) > 200:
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
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

# ---------------------------------------------------------------------------
# Board export / import
#
# Boards are exchanged as plain JSON. Never use pickle here: unpickling an
# uploaded file runs whatever code the file contains.
# ---------------------------------------------------------------------------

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


def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [task_to_dict(t) for t in ws.tasks.values()],
    }


class BoardFileError(ValueError):
    """The uploaded board file is not valid."""


def task_from_dict(raw: object, n: int) -> Task:
    where = f"task #{n}"
    if not isinstance(raw, dict):
        raise BoardFileError(f"{where} is not an object")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise BoardFileError(f"{where} needs a title of 1-200 characters")

    try:
        priority = Priority[raw.get("priority", "MEDIUM")]
    except (KeyError, TypeError):
        raise BoardFileError(f"{where} has an unknown priority")

    due_raw = raw.get("due")
    if due_raw in (None, ""):
        due = None
    elif isinstance(due_raw, str):
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            raise BoardFileError(f"{where} has an invalid due date")
    else:
        raise BoardFileError(f"{where} has an invalid due date")

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
        raise BoardFileError(f"{where} has invalid tags")
    tags = {t.strip().lower() for t in tags_raw if t.strip()}

    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise BoardFileError(f"{where} has an invalid done flag")

    task_id = raw.get("id")
    if not isinstance(task_id, str) or not re.fullmatch(r"[0-9a-f]{32}", task_id):
        task_id = uuid.uuid4().hex

    created_raw = raw.get("created_at")
    try:
        created_at = datetime.fromisoformat(created_raw) if isinstance(created_raw, str) else None
    except ValueError:
        created_at = None
    if created_at is None:
        created_at = datetime.now(timezone.utc)
    elif created_at.tzinfo is None:
        # Keep everything timezone-aware so sorting never mixes naive/aware values.
        created_at = created_at.replace(tzinfo=timezone.utc)

    return Task(title=title.strip(), priority=priority, due=due, tags=tags,
                done=done, id=task_id, created_at=created_at)


def tasks_from_export(data: object) -> dict[str, Task]:
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise BoardFileError("this is not a task board file")
    if data.get("version") != EXPORT_VERSION:
        raise BoardFileError(f"unsupported board file version: {data.get('version')!r}")
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise BoardFileError("board file has no task list")
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise BoardFileError(f"board file has more than {MAX_IMPORT_TASKS} tasks")

    tasks: dict[str, Task] = {}
    for n, raw in enumerate(raw_tasks, start=1):
        task = task_from_dict(raw, n)
        tasks[task.id] = task
    return tasks


@app.get("/export")
def export_board():
    payload = json.dumps(workspace_to_dict(workspace), indent=2, ensure_ascii=False)
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return send_file(
        io.BytesIO(payload.encode("utf-8")),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        abort(400, description="Choose a board file to upload.")

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    try:
        data = json.loads(upload.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400, description="That file is not valid JSON.")

    # Validate every task before touching the board, so a bad file changes nothing.
    try:
        imported = tasks_from_export(data)
    except BoardFileError as exc:
        abort(400, description=f"Could not import board: {exc}.")

    if mode == "replace":
        workspace.tasks = imported
    else:
        # Same id means same task: the uploaded version wins.
        workspace.tasks = {**workspace.tasks, **imported}
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()