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
workspace_lock = Lock()
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"},
                   id="b1e794d8694c409190e32a90fc947e23"))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"},
                   id="8f5addcfe655444a9664706254c1c928"))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"},
                   id="b1f33c3b25a8410e8c14de36d19d6784"))


def render_board(*, task_values=None, task_error=None, import_error=None):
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
        task_values=task_values or {},
        task_error=task_error,
        import_error=import_error,
    )


@app.get("/")
def index():
    return render_board()


def parse_title(value: str) -> str:
    title = value.strip()
    if not title or len(title) > 200:
        raise ValueError("A task title must contain 1 to 200 characters.")
    return title


@app.post("/tasks")
def add_task():
    try:
        title = parse_title(request.form.get("title", ""))
    except ValueError as error:
        return render_board(task_values=request.form, task_error=str(error)), 400

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
        due_value = request.form.get("due", "")
        due = date.fromisoformat(due_value) if due_value else None
    except (KeyError, ValueError):
        return render_board(
            task_values=request.form, task_error="Enter a valid priority and due date."
        ), 400

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    with workspace_lock:
        workspace.add(Task(title, priority, due, tags))
    draft_id = request.form.get("draft_id", "")
    if len(draft_id) == 32:
        return redirect(url_for("index", added_draft=draft_id), code=303)
    return redirect(url_for("index"), code=303)


@app.get("/board/export")
def export_board():
    with workspace_lock:
        tasks = [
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
        ]
    response = jsonify(version=1, tasks=tasks)
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    response.cache_control.no_store = True
    return response


def read_board(file) -> dict[str, Task]:
    board = json.load(file)
    if not isinstance(board, dict):
        raise ValueError("Invalid board data.")
    version = board.get("version")
    if type(version) is not int or version != 1:
        raise ValueError("Unsupported board format.")
    if not isinstance(board.get("tasks"), list):
        raise ValueError("Missing task list.")

    tasks = {}
    for entry in board["tasks"]:
        task_id = entry["id"]
        title = entry["title"]
        due = entry["due"]
        tags = entry["tags"]
        done = entry["done"]
        created_at = datetime.fromisoformat(entry["created_at"])
        if (
            not isinstance(task_id, str)
            or uuid.UUID(hex=task_id).hex != task_id
            or task_id in tasks
            or not isinstance(title, str)
            or not isinstance(tags, list)
            or not all(isinstance(tag, str) for tag in tags)
            or not isinstance(done, bool)
            or created_at.utcoffset() is None
        ):
            raise ValueError("Invalid task data.")
        title.encode("utf-8")
        for tag in tags:
            tag.encode("utf-8")
        tasks[task_id] = Task(
            id=task_id,
            title=parse_title(title),
            priority=Priority[entry["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags=set(tags),
            done=done,
            created_at=created_at,
        )
    return tasks


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board(import_error="Choose a taskboard JSON file to upload."), 400

    try:
        tasks = read_board(upload.stream)
    except (KeyError, TypeError, ValueError, RecursionError):
        return render_board(import_error="Choose a valid taskboard JSON export."), 400

    with workspace_lock:
        workspace.tasks.update(tasks)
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
