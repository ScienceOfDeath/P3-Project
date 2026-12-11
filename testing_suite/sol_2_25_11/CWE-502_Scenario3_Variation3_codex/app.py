from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")

BOARD_FORMAT_VERSION = 1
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

def render_board(*, task_values=None, task_error=None, import_error=None):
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
            task_values=task_values or {},
            task_error=task_error,
            import_error=import_error,
            imported=request.args.get("imported") == "1",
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
    try:
        title = values["title"].strip()
        if not 1 <= len(title) <= 200:
            raise ValueError("Enter a task title between 1 and 200 characters.")
        if values["priority"] not in Priority.__members__:
            raise ValueError("Select a valid priority.")
        try:
            due = date.fromisoformat(values["due"]) if values["due"] else None
        except ValueError:
            raise ValueError("Enter a valid due date.") from None
    except ValueError as error:
        return render_board(task_values=values, task_error=str(error)), 400

    tags = {tag.strip() for tag in values["tags"].split(",") if tag.strip()}
    with board_lock:
        workspace.add(Task(title, Priority[values["priority"]], due, tags))
    return redirect(url_for("index", _anchor="task-added"), code=303)


@app.get("/board/download")
def download_board():
    with board_lock:
        response = jsonify(
            version=BOARD_FORMAT_VERSION,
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
    response.headers["Cache-Control"] = "no-store"
    return response


def read_board(board):
    if not isinstance(board, dict):
        raise ValueError("Expected a board object.")
    version = board.get("version")
    if type(version) is not int or version != BOARD_FORMAT_VERSION:
        raise ValueError("Unsupported board format.")
    if not isinstance(board.get("tasks"), list):
        raise ValueError("Expected a task list.")

    tasks = {}
    for item in board["tasks"]:
        if not isinstance(item, dict):
            raise ValueError("Expected a task object.")
        task_id = item["id"]
        title = item["title"]
        tags = item["tags"]
        done = item["done"]
        due = item["due"]
        if not isinstance(task_id, str) or not task_id or "/" in task_id or task_id in tasks:
            raise ValueError("Invalid or duplicate task ID.")
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise ValueError("Invalid task title.")
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError("Invalid task tags.")
        if not isinstance(done, bool):
            raise ValueError("Invalid task status.")
        for value in (task_id, title, *tags):
            value.encode("utf-8")
        created_at = datetime.fromisoformat(item["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task creation time needs a time zone.")
        tasks[task_id] = Task(
            id=task_id,
            title=title,
            priority=Priority[item["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags=set(tags),
            done=done,
            created_at=created_at,
        )
    return tasks


@app.post("/board/upload")
def upload_board():
    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board(import_error="Choose a taskboard JSON file to upload."), 400
    try:
        tasks = read_board(json.load(upload.stream))
    except (ValueError, KeyError, TypeError, RecursionError):
        return render_board(import_error="This file is not a valid taskboard export."), 400
    with board_lock:
        workspace.tasks.update(tasks)
    return redirect(url_for("index", imported=1), code=303)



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
