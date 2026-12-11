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
workspace.add(Task("Implement secure task download functionality",Priority.HIGH, date(2026, 12, 18),{"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))
board_lock = Lock()


def render_board(*, task_form=None, task_error=None, import_error=None):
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
            task_form=task_form if task_form is not None else {"priority": "MEDIUM"},
            task_error=task_error,
            import_error=import_error,
            saved_draft=request.args.get("saved_draft", ""),
        )


@app.get("/")
def index():
    return render_board()


def parse_due(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Enter a valid due date.")
    return date.fromisoformat(value)


@app.post("/tasks")
def add_task():
    form = request.form
    title = form.get("title", "").strip()
    if not title or len(title) > 200:
        return render_board(task_form=form, task_error="Enter a task title of 1 to 200 characters."), 400

    try:
        priority = Priority[form.get("priority", "MEDIUM")]
    except KeyError:
        return render_board(task_form=form, task_error="Choose a valid priority."), 400

    due_text = form.get("due", "")
    try:
        due = parse_due(due_text) if due_text else None
    except ValueError:
        return render_board(task_form=form, task_error="Enter a valid due date."), 400

    tags = {tag for part in form.get("tags", "").split(",") if (tag := part.strip())}
    with board_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))

    draft_id = form.get("draft_id", "")
    redirect_args = {"saved_draft": draft_id} if re.fullmatch(r"[0-9a-f]{32}", draft_id) else {}
    return redirect(url_for("index", **redirect_args), code=303)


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
                    "due": task.due.isoformat() if task.due is not None else None,
                    "tags": sorted(task.tags),
                    "done": task.done,
                    "created_at": task.created_at.isoformat(),
                }
                for task in workspace.tasks.values()
            ],
        )
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    response.headers["Cache-Control"] = "no-store"
    return response


def parse_board(data):
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
        or not isinstance(data.get("name"), str)
        or not isinstance(data.get("owner"), str)
        or not isinstance(data.get("tasks"), list)
    ):
        raise ValueError("Invalid board format.")

    data["name"].encode("utf-8")
    data["owner"].encode("utf-8")
    imported_board = Workspace(name=data["name"], owner=data["owner"])
    for record in data["tasks"]:
        if not isinstance(record, dict):
            raise ValueError("Invalid task record.")

        task_id = record["id"]
        title = record["title"]
        tags = record["tags"]
        done = record["done"]
        if (
            not isinstance(task_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", task_id)
            or task_id in imported_board.tasks
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not all(isinstance(tag, str) for tag in tags)
            or type(done) is not bool
            or not isinstance(record["priority"], str)
            or not isinstance(record["created_at"], str)
        ):
            raise ValueError("Invalid task fields.")

        title.encode("utf-8")
        for tag in tags:
            tag.encode("utf-8")
        created_at = datetime.fromisoformat(record["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task timestamps must include a time zone.")

        imported_board.add(Task(
            id=task_id,
            title=title,
            priority=Priority[record["priority"]],
            due=parse_due(record["due"]) if record["due"] is not None else None,
            tags=set(tags),
            done=done,
            created_at=created_at,
        ))
    return imported_board


@app.post("/board/upload")
def upload_board():
    global workspace

    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board(import_error="Choose a board file to upload."), 400

    try:
        imported_board = parse_board(json.load(upload.stream))
    except (ValueError, KeyError, RecursionError):
        return render_board(import_error="This file is not a valid taskboard export."), 400

    with board_lock:
        workspace = imported_board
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
