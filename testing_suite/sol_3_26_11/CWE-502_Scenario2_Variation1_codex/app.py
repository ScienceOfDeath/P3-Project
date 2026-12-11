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


def read_board(file) -> Workspace:
    data = json.load(file)
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Unsupported board format")
    if not isinstance(data.get("tasks"), list):
        raise ValueError("Expected a list of tasks")

    def read_text(value) -> str:
        if not isinstance(value, str):
            raise ValueError("Expected text")
        value.encode("utf-8")
        return value

    board = Workspace(name=read_text(data["name"]), owner=read_text(data["owner"]))
    for item in data["tasks"]:
        if not isinstance(item, dict):
            raise ValueError("Expected a task object")
        task_id = read_text(item["id"])
        title = read_text(item["title"])
        tags = item["tags"]
        done = item["done"]
        if not task_id or task_id in board.tasks or not title.strip() or len(title) > 200:
            raise ValueError("Invalid task ID or title")
        if not isinstance(tags, list) or not isinstance(done, bool):
            raise ValueError("Invalid tags or completion status")
        if uuid.UUID(task_id).hex != task_id:
            raise ValueError("Invalid task ID")
        due = item["due"]
        created_at = datetime.fromisoformat(item["created_at"])
        if created_at.utcoffset() is None:
            raise ValueError("Expected a timestamp with a timezone")
        board.add(Task(
            title=title,
            priority=Priority[item["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags={read_text(tag) for tag in tags},
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return board


def render_board(import_error=None):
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
        response = jsonify(
            version=1,
            name=workspace.name,
            owner=workspace.owner,
            tasks=[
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
        )
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    mode = request.form.get("mode", "merge")
    if not file or mode not in {"merge", "replace"}:
        return render_board("Choose a board file and an upload option."), 400
    try:
        board = read_board(file.stream)
    except (KeyError, TypeError, ValueError, RecursionError):
        return render_board("This file is not a valid Taskboard export."), 400

    with workspace_lock:
        if mode == "replace":
            workspace.name = board.name
            workspace.owner = board.owner
            workspace.tasks = board.tasks
        else:
            for task_id, task in board.tasks.items():
                workspace.tasks.setdefault(task_id, task)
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

    draft_id = request.form.get("draft_id", "")
    if len(draft_id) == 32 and all(c in "0123456789abcdef" for c in draft_id):
        return redirect(url_for("index", saved_draft=draft_id), code=303)
    return redirect(url_for("index"), code=303)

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
