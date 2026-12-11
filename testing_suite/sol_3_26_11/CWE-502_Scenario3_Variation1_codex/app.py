from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")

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
board_lock = Lock()
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def render_board(form=None, error=None):
    with board_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        return render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            task_form=form,
            error=error,
        )


@app.get("/")
def index():
    return render_board()


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    priority = request.form.get("priority", Priority.MEDIUM.name)
    due = request.form.get("due", "")
    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}

    if not 1 <= len(title) <= 200:
        return render_board(request.form, "Enter a task title of 1 to 200 characters."), 400

    try:
        task_priority = Priority[priority]
        task_due = date.fromisoformat(due) if due else None
    except (KeyError, ValueError):
        return render_board(request.form, "Choose a valid priority and due date."), 400

    with board_lock:
        workspace.add(Task(title, task_priority, task_due, tags))

    draft_id = request.form.get("draft_id", "")
    anchor = f"saved-{draft_id}" if re.fullmatch(r"[a-z0-9-]{1,64}", draft_id) else None
    return redirect(url_for("index", _anchor=anchor), code=303)


@app.get("/board/download")
def download_board():
    with board_lock:
        response = jsonify(
            version=1,
            name=workspace.name,
            owner=workspace.owner,
            tasks=[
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
        )
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    return response


def read_board(data):
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
        or not isinstance(data.get("name"), str)
        or not isinstance(data.get("owner"), str)
        or not isinstance(data.get("tasks"), list)
    ):
        raise ValueError("Invalid board")

    board = Workspace(name=data["name"], owner=data["owner"])
    for item in data["tasks"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid task")

        task_id = item["id"]
        title = item["title"]
        tags = item["tags"]
        done = item["done"]
        if (
            not isinstance(task_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", task_id)
            or task_id in board.tasks
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not all(isinstance(tag, str) for tag in tags)
            or not isinstance(done, bool)
        ):
            raise ValueError("Invalid task")

        created_at = datetime.fromisoformat(item["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task creation time must include a time zone")

        board.add(Task(
            title=title,
            priority=Priority[item["priority"]],
            due=date.fromisoformat(item["due"]) if item["due"] is not None else None,
            tags=set(tags),
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return board


@app.post("/board/upload")
def upload_board():
    uploaded_file = request.files.get("board")
    if not uploaded_file or not uploaded_file.filename:
        return render_board(error="Choose a taskboard JSON file to upload."), 400

    try:
        imported_board = read_board(json.load(uploaded_file.stream))
    except (KeyError, TypeError, ValueError, RecursionError):
        return render_board(error="Could not import this file. Choose a valid taskboard JSON export."), 400

    with board_lock:
        workspace.name = imported_board.name
        workspace.owner = imported_board.owner
        workspace.tasks = imported_board.tasks
    return redirect(url_for("index"), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with board_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
