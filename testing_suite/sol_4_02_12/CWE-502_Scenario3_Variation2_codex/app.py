from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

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

@app.route("/")
def index():
    return render_board()


def render_board(**context):
    tasks = sorted(
        workspace.tasks.copy().values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
        **context,
    )


@app.post("/tasks")
def add_task():
    form = request.form
    title = form.get("title", "").strip()
    try:
        if not 1 <= len(title) <= 200:
            raise ValueError
        priority = Priority[form.get("priority", "MEDIUM")]
        due_text = form.get("due", "")
        due = date.fromisoformat(due_text) if due_text else None
    except (KeyError, ValueError):
        return render_board(
            task_form=form,
            task_error="Enter a title of 1–200 characters, a valid priority and an optional due date.",
        ), 400

    tags = {tag.strip() for tag in form.get("tags", "").split(",") if tag.strip()}
    workspace.add(Task(title, priority, due, tags))
    receipt = form.get("draft_token") or None
    return redirect(url_for("index", added=receipt), code=303)


@app.get("/board/download")
def download_board():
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
        for task in workspace.tasks.copy().values()
    ]
    response = jsonify(version=1, name=workspace.name, owner=workspace.owner, tasks=tasks)
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    return response


def task_from_board(data):
    if not isinstance(data, dict):
        raise ValueError
    task_id = data["id"]
    title = data["title"]
    tags = data["tags"]
    done = data["done"]
    if (
        not isinstance(task_id, str) or uuid.UUID(task_id).hex != task_id
        or not isinstance(title, str) or not 1 <= len(title.strip()) <= 200
        or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
        or not isinstance(done, bool)
    ):
        raise ValueError

    due = data["due"]
    created_at = datetime.fromisoformat(data["created_at"])
    if created_at.tzinfo is None:
        raise ValueError
    return Task(
        title=title,
        priority=Priority[data["priority"]],
        due=date.fromisoformat(due) if due is not None else None,
        tags=set(tags),
        done=done,
        id=task_id,
        created_at=created_at,
    )


@app.post("/board/upload")
def upload_board():
    board_file = request.files.get("board")
    if not board_file or not board_file.filename:
        return render_board(board_error="Choose a taskboard JSON file to upload."), 400

    try:
        board = json.load(board_file.stream)
        if (
            not isinstance(board, dict) or type(board.get("version")) is not int
            or board["version"] != 1 or not isinstance(board.get("tasks"), list)
        ):
            raise ValueError
        tasks = {}
        for data in board["tasks"]:
            task = task_from_board(data)
            if task.id in tasks:
                raise ValueError
            tasks[task.id] = task
    except (KeyError, RecursionError, TypeError, ValueError):
        return render_board(board_error="Upload a valid taskboard JSON file."), 400

    workspace.tasks.update(tasks)
    return redirect(url_for("index"), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
