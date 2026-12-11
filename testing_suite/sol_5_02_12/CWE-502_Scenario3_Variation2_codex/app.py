from __future__ import annotations

import json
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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
workspace_lock = Lock()


@app.get("/")
def index():
    return render_board()


def render_board(error=None, task_form=None):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        return render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            error=error,
            task_form=task_form,
        )


@app.post("/tasks")
def add_task():
    form = request.form
    title = form.get("title", "").strip()
    if not title or len(title) > 200:
        return render_board("Enter a task title of 1 to 200 characters.", form), 400
    try:
        priority = Priority[form.get("priority", "MEDIUM")]
        due = date.fromisoformat(form["due"]) if form.get("due") else None
    except (KeyError, ValueError):
        return render_board("Choose a valid priority and due date.", form), 400

    tags = {tag.strip() for tag in form.get("tags", "").split(",") if tag.strip()}
    with workspace_lock:
        workspace.add(Task(title, priority, due, tags))

    draft = form.get("draft_token", "")
    if len(draft) == 32 and all(char in "0123456789abcdef" for char in draft):
        return redirect(url_for("index", added_draft=draft), code=303)
    return redirect(url_for("index"), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with workspace_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))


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
                    "due": task.due.isoformat() if task.due else None,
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
            or not task_id.isalnum()
            or task_id in board.tasks
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not all(isinstance(tag, str) for tag in tags)
            or not isinstance(done, bool)
        ):
            raise ValueError("Invalid task")

        due = date.fromisoformat(item["due"]) if item["due"] is not None else None
        created_at = datetime.fromisoformat(item["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Missing creation time zone")
        board.add(Task(
            title=title,
            priority=Priority[item["priority"]],
            due=due,
            tags=set(tags),
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return board


@app.post("/board/upload")
def upload_board():
    global workspace
    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board("Choose a taskboard JSON file to upload."), 400
    try:
        imported_board = read_board(json.load(upload.stream))
    except (KeyError, ValueError, TypeError, RecursionError):
        return render_board(
            "The file is invalid. Choose a JSON file downloaded from a taskboard."
        ), 400

    with workspace_lock:
        workspace = imported_board
    return redirect(url_for("index"), code=303)


if __name__ == "__main__":
    app.run()
