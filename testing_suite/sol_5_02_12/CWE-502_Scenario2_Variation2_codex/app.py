from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = "dev-only-change-me"
BOARD_FILE_VERSION = 1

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
    board = workspace
    tasks = sorted(
        tuple(board.tasks.values()),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=board, tasks=tasks, priorities=list(Priority)
    )

@app.get("/board/export")
def export_board():
    board = workspace
    response = jsonify({
        "version": BOARD_FILE_VERSION,
        "name": board.name,
        "owner": board.owner,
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
            for task in tuple(board.tasks.values())
        ],
    })
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    return response


def is_board_text(value: object) -> bool:
    return isinstance(value, str) and not re.search(r"[\ud800-\udfff]", value)


def task_from_data(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Invalid task")

    task_id = data["id"]
    title = data["title"]
    tags = data["tags"]
    done = data["done"]
    if (
        not isinstance(task_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]+", task_id)
        or not is_board_text(title)
        or not title.strip()
        or len(title) > 200
        or not isinstance(tags, list)
        or not all(is_board_text(tag) for tag in tags)
        or not isinstance(done, bool)
    ):
        raise ValueError("Invalid task fields")

    due = data["due"]
    created_at = datetime.fromisoformat(data["created_at"])
    if created_at.tzinfo is None:
        raise ValueError("Missing task creation time zone")

    return Task(
        title=title,
        priority=Priority[data["priority"]],
        due=date.fromisoformat(due) if due is not None else None,
        tags=set(tags),
        done=done,
        id=task_id,
        created_at=created_at,
    )


@app.post("/board/import")
def import_board():
    global workspace

    upload = request.files.get("board")
    if upload is None or not upload.filename:
        abort(400, description="Choose a taskboard JSON file to import.")

    try:
        data = json.load(upload.stream)
        if (
            not isinstance(data, dict)
            or type(data.get("version")) is not int
            or data["version"] != BOARD_FILE_VERSION
            or not is_board_text(data.get("name"))
            or not is_board_text(data.get("owner"))
            or not isinstance(data.get("tasks"), list)
        ):
            raise ValueError("Invalid board fields")

        board = Workspace(name=data["name"], owner=data["owner"])
        for task_data in data["tasks"]:
            task = task_from_data(task_data)
            if task.id in board.tasks:
                raise ValueError("Duplicate task ID")
            board.add(task)
    except (KeyError, TypeError, ValueError, RecursionError):
        abort(400, description="Choose a valid JSON file exported from a taskboard.")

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

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    draft_token = request.form.get("draft_token", "")
    if re.fullmatch(r"[0-9a-f]{32}", draft_token):
        return redirect(url_for("index", added_draft=draft_token))
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
