from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
workspace_lock = Lock()
BOARD_VERSION = 1


def render_board(*, task_values=None, task_error=None, board_error=None):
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
            task_values=task_values or {"priority": Priority.MEDIUM.name},
            task_error=task_error,
            board_error=board_error,
            task_added=request.args.get("task_added") == "1",
        )


@app.get("/")
def index():
    return render_board()


@app.post("/tasks")
def add_task():
    values = {
        "title": request.form.get("title", ""),
        "priority": request.form.get("priority", Priority.MEDIUM.name),
        "due": request.form.get("due", ""),
        "tags": request.form.get("tags", ""),
    }
    title = values["title"].strip()
    if not 1 <= len(title) <= 200:
        return render_board(task_values=values, task_error="Enter a title of 1 to 200 characters."), 400
    if values["priority"] not in Priority.__members__:
        return render_board(task_values=values, task_error="Choose a valid priority."), 400
    try:
        due = date.fromisoformat(values["due"]) if values["due"] else None
    except ValueError:
        return render_board(task_values=values, task_error="Enter a valid due date."), 400

    tags = {tag.strip() for tag in values["tags"].split(",") if tag.strip()}
    with workspace_lock:
        workspace.add(Task(title, Priority[values["priority"]], due, tags))
    return redirect(url_for("index", task_added=1), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with workspace_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/download")
def download_board():
    with workspace_lock:
        payload = {
            "version": BOARD_VERSION,
            "name": workspace.name,
            "owner": workspace.owner,
            "tasks": [
                {
                    "id": task.id,
                    "title": task.title,
                    "priority": task.priority.name,
                    "due": task.due.isoformat() if task.due else None,
                    "tags": sorted(task.tags),
                    "done": task.done,
                    "created_at": task.created_at.isoformat(),
                }
                for task in workspace.tasks.values()
            ],
        }
    response = jsonify(payload)
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    response.headers["Cache-Control"] = "no-store"
    return response


def load_board(payload) -> Workspace:
    if not isinstance(payload, dict) or type(payload.get("version")) is not int:
        raise ValueError("Invalid board format")
    if payload["version"] != BOARD_VERSION:
        raise ValueError("Unsupported board version")

    name, owner, tasks = payload["name"], payload["owner"], payload["tasks"]
    if not isinstance(name, str) or not isinstance(owner, str) or not isinstance(tasks, list):
        raise ValueError("Invalid board fields")

    board = Workspace(name, owner)
    for entry in tasks:
        if not isinstance(entry, dict):
            raise ValueError("Invalid task")
        task_id, title = entry["id"], entry["title"]
        tags, done = entry["tags"], entry["done"]
        if (
            not isinstance(task_id, str) or not task_id or "/" in task_id or task_id in board.tasks
            or not isinstance(title, str) or not title.strip() or len(title) > 200
            or not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)
            or not isinstance(done, bool)
        ):
            raise ValueError("Invalid task fields")
        created_at = datetime.fromisoformat(entry["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task timestamp needs a time zone")
        board.add(Task(
            title=title,
            priority=Priority[entry["priority"]],
            due=date.fromisoformat(entry["due"]) if entry["due"] is not None else None,
            tags=set(tags),
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return board


@app.post("/board/upload")
def upload_board():
    global workspace
    upload = request.files.get("board")
    if not upload:
        return render_board(board_error="Choose a taskboard JSON file."), 400
    try:
        payload = json.load(upload)
        # Reject unpaired Unicode surrogates before storing data rendered as UTF-8.
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
        board = load_board(payload)
    except (ValueError, KeyError, TypeError, RecursionError):
        return render_board(board_error="Upload a valid taskboard JSON file."), 400

    with workspace_lock:
        workspace = board
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
