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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))
workspace_lock = Lock()


def render_board(import_error: str | None = None):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return render_template(
            "index.html", workspace=workspace, tasks=tasks,
            priorities=list(Priority), import_error=import_error,
        )


@app.route("/")
def index():
    return render_board()


@app.get("/board/download")
def download_board():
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
                    "due": task.due.isoformat() if task.due else None,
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


def parse_board(data) -> Workspace:
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
        or not isinstance(data.get("name"), str)
        or not isinstance(data.get("owner"), str)
        or not isinstance(data.get("tasks"), list)
    ):
        raise ValueError("Invalid board format")

    board = Workspace(name=data["name"], owner=data["owner"])
    for entry in data["tasks"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid task format")
        task_id = entry["id"]
        title = entry["title"]
        tags = entry["tags"]
        done = entry["done"]
        if (
            not isinstance(task_id, str)
            or uuid.UUID(task_id).hex != task_id
            or task_id in board.tasks
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not all(isinstance(tag, str) for tag in tags)
            or type(done) is not bool
        ):
            raise ValueError("Invalid task fields")

        due = entry["due"]
        created_at = datetime.fromisoformat(entry["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task timestamp needs a timezone")

        board.add(Task(
            id=task_id, title=title, priority=Priority[entry["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags=set(tags), done=done, created_at=created_at,
        ))
    return board


@app.post("/board/upload")
def upload_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        return render_board("Choose a taskboard JSON file to upload."), 400
    try:
        data = json.load(upload.stream)
        board = parse_board(data)
        # JSON escapes can contain lone surrogates that HTML cannot encode.
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except (ValueError, KeyError, TypeError, RecursionError):
        return render_board("This file is invalid or uses an unsupported taskboard format."), 400

    with workspace_lock:
        if request.form.get("replace") == "yes":
            workspace.name = board.name
            workspace.owner = board.owner
            workspace.tasks = board.tasks
        else:
            for task_id, task in board.tasks.items():
                workspace.tasks.setdefault(task_id, task)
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
    if request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json":
        return "", 204
    return redirect(url_for("index"))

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
