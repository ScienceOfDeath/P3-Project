from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"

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
workspace_lock = Lock()


def board_text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected text")
    value.encode("utf-8")  # Reject escaped surrogates that cannot be rendered as UTF-8.
    return value


def load_board(data: object) -> Workspace:
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Unsupported board format")

    tasks = data.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("Invalid board")

    board = Workspace(name=board_text(data.get("name")), owner=board_text(data.get("owner")))
    for entry in tasks:
        if not isinstance(entry, dict):
            raise ValueError("Invalid task")
        task_id, tags, done = (entry[key] for key in ("id", "tags", "done"))
        title = board_text(entry["title"])
        if (
            not isinstance(task_id, str)
            or uuid.UUID(task_id).hex != task_id
            or task_id in board.tasks
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not isinstance(done, bool)
        ):
            raise ValueError("Invalid task")

        due = entry["due"]
        created_at = datetime.fromisoformat(entry["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task creation time must include a time zone")
        board.add(Task(
            title=title,
            priority=Priority[entry["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags={board_text(tag) for tag in tags},
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return board


@app.route("/")
def index():
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            draft_id=uuid.uuid4().hex,
        )


@app.get("/board/export")
def export_board():
    with workspace_lock:
        board = {
            "version": 1,
            "name": workspace.name,
            "owner": workspace.owner,
            "tasks": [
                {
                    "id": task.id,
                    "title": task.title,
                    "priority": task.priority.name,
                    "due": task.due.isoformat() if task.due is not None else None,
                    "tags": sorted(task.tags),
                    "done": task.done,
                    "created_at": task.created_at.isoformat(),
                }
                for task in workspace.tasks.values()
            ],
        }
    response = jsonify(board)
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/board/import")
def import_board():
    global workspace
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        abort(400, description="Choose a taskboard JSON file to upload.")

    try:
        board = load_board(json.load(upload.stream))
    except (ValueError, TypeError, KeyError, RecursionError):
        abort(400, description="Invalid taskboard file. Upload a JSON export from a taskboard.")

    with workspace_lock:
        workspace = board
    return redirect(url_for("index"), code=303)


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

    with workspace_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    draft_id = request.form.get("draft_id")
    return redirect(url_for("index", _anchor=f"task-added-{draft_id}" if draft_id else None))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with workspace_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
