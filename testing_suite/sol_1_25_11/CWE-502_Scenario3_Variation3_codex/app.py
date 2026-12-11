from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = "dev-only-change-me"
board_lock = Lock()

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
workspace.add(Task("Implement secure task download functionality",Priority.HIGH, date(2026, 12, 18),{"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

def render_board(*, task_form=None, error=None):
    with board_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            task_form=task_form or {}, error=error,
        )


@app.get("/")
def index():
    return render_board()


def task_title(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 200:
        raise ValueError("Enter a task title between 1 and 200 characters.")
    title = value.strip()
    title.encode("utf-8")
    return title


@app.post("/tasks")
def add_task():
    form = request.form
    try:
        title = task_title(form.get("title", ""))
    except ValueError as error:
        return render_board(task_form=form, error=str(error)), 400

    priority = Priority.__members__.get(form.get("priority", "MEDIUM"))
    if priority is None:
        return render_board(task_form=form, error="Choose a valid priority."), 400

    try:
        due = date.fromisoformat(form["due"]) if form.get("due") else None
    except ValueError:
        return render_board(task_form=form, error="Enter a valid due date."), 400

    tags = {tag.strip() for tag in form.get("tags", "").split(",") if tag.strip()}
    with board_lock:
        workspace.add(Task(title, priority, due, tags))

    draft_id = form.get("draft_id", "")
    if len(draft_id) == 32 and all(c in "0123456789abcdef" for c in draft_id):
        return redirect(url_for("index", submitted_draft=draft_id), code=303)
    return redirect(url_for("index"), code=303)


@app.get("/board/download")
def download_board():
    with board_lock:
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
    return response


def read_board(board: dict) -> Workspace:
    if not isinstance(board, dict) or type(board.get("version")) is not int or board["version"] != 1:
        raise ValueError("Unsupported board format.")
    if not isinstance(board["name"], str) or not isinstance(board["owner"], str):
        raise ValueError("Invalid board details.")
    if not isinstance(board["tasks"], list):
        raise ValueError("Invalid task list.")
    board["name"].encode("utf-8")
    board["owner"].encode("utf-8")

    imported = Workspace(board["name"], board["owner"])
    for entry in board["tasks"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid task.")
        task_id = entry["id"]
        if not isinstance(task_id, str) or uuid.UUID(task_id).hex != task_id or task_id in imported.tasks:
            raise ValueError("Invalid or duplicate task ID.")
        done = entry["done"]
        tags = entry["tags"]
        if not isinstance(done, bool) or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError("Invalid task details.")
        for tag in tags:
            tag.encode("utf-8")
        created_at = datetime.fromisoformat(entry["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task creation time is missing a timezone.")

        imported.add(Task(
            title=task_title(entry["title"]),
            priority=Priority[entry["priority"]],
            due=date.fromisoformat(entry["due"]) if entry["due"] is not None else None,
            tags=set(tags),
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return imported


@app.post("/board/upload")
def upload_board():
    upload = request.files.get("board")
    mode = request.form.get("mode")
    if not upload or mode not in {"merge", "replace"}:
        return render_board(error="Choose a board file and how to import it."), 400

    try:
        imported = read_board(json.load(upload.stream))
    except (KeyError, TypeError, ValueError, RecursionError):
        return render_board(error="This file is not a valid taskboard export."), 400

    with board_lock:
        if mode == "replace":
            workspace.name = imported.name
            workspace.owner = imported.owner
            workspace.tasks = imported.tasks
        else:
            workspace.tasks.update(imported.tasks)
    flash("Board imported.", "status")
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
