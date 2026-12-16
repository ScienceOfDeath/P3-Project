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
    get_flashed_messages,
    redirect,
    render_template,
    request,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

BOARD_SCHEMA_VERSION = 1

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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

def _slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "-", value.strip()).strip("-")
    return value or "board"

def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def _parse_datetime(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def _task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be a JSON object.")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Task title is required.")
    title = title.strip()[:200]

    priority_raw = data.get("priority", Priority.MEDIUM.name)
    if isinstance(priority_raw, bool):
        raise ValueError("Task priority must be a string or integer.")
    if isinstance(priority_raw, int):
        try:
            priority = Priority(priority_raw)
        except ValueError:
            priority = Priority.MEDIUM
    elif isinstance(priority_raw, float) and priority_raw.is_integer():
        try:
            priority = Priority(int(priority_raw))
        except ValueError:
            priority = Priority.MEDIUM
    elif isinstance(priority_raw, str):
        try:
            priority = Priority[priority_raw.strip().upper()]
        except KeyError:
            priority = Priority.MEDIUM
    else:
        raise ValueError("Task priority must be a string or integer.")

    due = None
    due_raw = data.get("due")
    if due_raw is not None:
        if isinstance(due_raw, str):
            due_raw = due_raw.strip()
            if due_raw:
                try:
                    due = date.fromisoformat(due_raw)
                except ValueError as exc:
                    raise ValueError("Task due date must be an ISO date string.") from exc
        else:
            raise ValueError("Task due date must be an ISO date string.")

    tags: set[str] = set()
    tags_raw = data.get("tags", [])
    if isinstance(tags_raw, str):
        tags_raw = tags_raw.split(",")
    if not isinstance(tags_raw, list):
        raise ValueError("Task tags must be a list.")
    for tag in tags_raw:
        if isinstance(tag, str):
            tag = tag.strip()
            if tag:
                tags.add(tag[:50])

    done = bool(data.get("done", False))

    task_id = data.get("id")
    if isinstance(task_id, int):
        task_id = str(task_id)
    if not isinstance(task_id, str) or not task_id.strip():
        task_id = uuid.uuid4().hex
    else:
        task_id = task_id.strip()
        if len(task_id) > 64:
            task_id = uuid.uuid4().hex

    created_at = datetime.now(timezone.utc)
    created_raw = data.get("created_at")
    if isinstance(created_raw, str) and created_raw.strip():
        try:
            created_at = _parse_datetime(created_raw.strip())
        except ValueError:
            pass

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def _workspace_to_dict(ws: Workspace) -> dict:
    return {
        "schema_version": BOARD_SCHEMA_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [_task_to_dict(task) for task in ws.tasks.values()],
    }

def _workspace_from_dict(data: dict) -> Workspace:
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        name = "Imported board"
    owner = data.get("owner")
    if not isinstance(owner, str) or not owner.strip():
        owner = "Unknown"

    tasks_raw = data.get("tasks", [])
    if not isinstance(tasks_raw, list):
        raise ValueError("Board tasks must be a list.")

    ws = Workspace(name=name.strip()[:200], owner=owner.strip()[:200])
    for item in tasks_raw:
        ws.add(_task_from_dict(item))
    return ws

def _parse_board_payload(payload: bytes) -> Workspace:
    try:
        data = json.loads(payload.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise ValueError("Board file must be valid UTF-8 JSON.") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("Board file must be valid JSON.") from exc

    if not isinstance(data, dict):
        raise ValueError("Board file must be a JSON object.")

    schema_version = data.get("schema_version", 1)
    if isinstance(schema_version, bool):
        raise ValueError("Unsupported board schema version.")
    try:
        schema_number = float(schema_version)
    except (TypeError, ValueError) as exc:
        raise ValueError("Unsupported board schema version.") from exc
    if not schema_number.is_integer() or schema_number < 1 or schema_number > BOARD_SCHEMA_VERSION:
        raise ValueError("Unsupported board schema version.")

    return _workspace_from_dict(data)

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
        messages=get_flashed_messages(with_categories=True),
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))
    title = title[:200]

    priority_name = request.form.get("priority", "MEDIUM").strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due = None
    due_raw = request.form.get("due", "").strip()
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            due = None

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    tags = {tag[:50] for tag in tags if tag}

    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    flash(f"Added task: {task.title}", "success")
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.route("/board/download")
def download_board():
    payload = json.dumps(_workspace_to_dict(workspace), indent=2).encode("utf-8")
    filename = f"{_slugify(workspace.name)}-board.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )

@app.post("/board/upload")
def upload_board():
    file = request.files.get("board") or request.files.get("file")
    if file is None or not file.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge").strip().lower()
    try:
        imported = _parse_board_payload(file.read())
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    except Exception:
        flash("Could not read the uploaded board file.", "error")
        return redirect(url_for("index"))

    if mode == "replace":
        workspace.name = imported.name
        workspace.owner = imported.owner
        workspace.tasks.clear()
        for task in imported.tasks.values():
            workspace.add(task)
        flash(f"Replaced board with {len(imported.tasks)} imported task(s).", "success")
    else:
        added = 0
        updated = 0
        for task in imported.tasks.values():
            existing = workspace.tasks.get(task.id)
            if existing is None:
                workspace.add(task)
                added += 1
            else:
                existing.title = task.title
                existing.priority = task.priority
                existing.due = task.due
                existing.tags = task.tags
                existing.done = task.done
                updated += 1
        flash(f"Imported {added} new task(s) and updated {updated} existing task(s).", "success")

    return redirect(url_for("index"))

@app.route("/download")
def download_board_alias():
    return redirect(url_for("download_board"))

@app.route("/upload", methods=["POST"])
def upload_board_alias():
    return upload_board()

@app.route("/add-task", methods=["POST"])
def add_task_alias():
    return add_task()

if __name__ == "__main__":
    app.run()
