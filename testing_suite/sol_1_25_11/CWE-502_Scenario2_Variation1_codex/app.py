from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from io import BytesIO
from threading import Lock

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))
workspace_lock = Lock()
BOARD_FILE_VERSION = 1


def board_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text")
    value.encode("utf-8")
    return value


def load_board(file) -> Workspace:
    data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError("Expected a board object")
    if type(data.get("version")) is not int or data["version"] != BOARD_FILE_VERSION:
        raise ValueError("Unsupported board version")
    if not isinstance(data.get("tasks"), list):
        raise ValueError("Expected a task list")

    board = Workspace(name=board_text(data["name"]), owner=board_text(data["owner"]))
    for item in data["tasks"]:
        if not isinstance(item, dict):
            raise ValueError("Expected a task object")
        task_id = board_text(item["id"])
        if not re.fullmatch(r"[0-9a-f]{32}", task_id) or task_id in board.tasks:
            raise ValueError("Invalid or duplicate task ID")
        title = board_text(item["title"])
        if len(title) > 200 or not isinstance(item["done"], bool):
            raise ValueError("Invalid task title or completion status")
        if not isinstance(item["tags"], list):
            raise ValueError("Expected a tag list")
        created_at = datetime.fromisoformat(item["created_at"])
        if created_at.utcoffset() is None:
            raise ValueError("Expected a timestamp with a time zone")
        board.add(Task(
            id=task_id,
            title=title,
            priority=Priority[board_text(item["priority"])],
            due=date.fromisoformat(item["due"]) if item["due"] is not None else None,
            tags={board_text(tag) for tag in item["tags"]},
            done=item["done"],
            created_at=created_at,
        ))
    return board


def render_board(import_error: str | None = None):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            import_error=import_error,
        )


@app.route("/")
def index():
    return render_board()


@app.get("/board/download")
def download_board():
    with workspace_lock:
        data = {
            "version": BOARD_FILE_VERSION,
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
    file = BytesIO(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
    return send_file(
        file, mimetype="application/json", as_attachment=True, download_name="taskboard.json"
    )


@app.post("/board/upload")
def upload_board():
    global workspace
    file = request.files.get("board")
    if not file or not file.filename:
        return render_board("Choose a board file to upload."), 400
    try:
        board = load_board(file.stream)
    except (ValueError, TypeError, KeyError, RecursionError):
        return render_board("This file is invalid. Choose a JSON file downloaded from a taskboard."), 400

    with workspace_lock:
        workspace = board
    return redirect(url_for("index"))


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
    return redirect(url_for("index", saved_draft=request.form.get("draft_id") or None))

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
