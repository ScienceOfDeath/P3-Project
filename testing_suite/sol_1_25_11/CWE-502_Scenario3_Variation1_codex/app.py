from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for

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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def render_board(task_form=None):
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        task_form=task_form,
    )


@app.get("/")
def index():
    return render_board()


@app.post("/tasks")
def add_task():
    task_form = request.form
    title = task_form.get("title", "").strip()
    if not title or len(title) > 200:
        flash("Enter a task title between 1 and 200 characters.", "error")
        return render_board(task_form), 400

    try:
        priority = Priority[task_form.get("priority", Priority.MEDIUM.name)]
        due_value = task_form.get("due")
        due = date.fromisoformat(due_value) if due_value else None
    except (KeyError, ValueError):
        flash("Enter a valid priority and due date.", "error")
        return render_board(task_form), 400

    tags = {tag.strip() for tag in task_form.get("tags", "").split(",") if tag.strip()}
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    flash(task_form.get("draft_id", "")[:64], "task_added")
    return redirect(url_for("index"), code=303)


@app.get("/board/download")
def download_board():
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
            for task in workspace.tasks.copy().values()
        ],
    )
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    return response


def read_board(upload):
    board = json.load(upload)
    if (
        not isinstance(board, dict)
        or type(board.get("version")) is not int
        or board["version"] != 1
        or not isinstance(board.get("tasks"), list)
    ):
        raise ValueError("Unsupported board format")

    tasks = {}
    for entry in board["tasks"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid task")
        task_id = entry["id"]
        title = entry["title"]
        tags = entry["tags"]
        done = entry["done"]
        if (
            not isinstance(task_id, str)
            or uuid.UUID(task_id).hex != task_id
            or task_id in tasks
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not all(isinstance(tag, str) and tag.strip() for tag in tags)
            or not isinstance(done, bool)
        ):
            raise ValueError("Invalid task fields")

        created_at = datetime.fromisoformat(entry["created_at"])
        if created_at.utcoffset() is None:
            raise ValueError("Task creation time must include a time zone")
        tasks[task_id] = Task(
            id=task_id,
            title=title,
            priority=Priority[entry["priority"]],
            due=date.fromisoformat(entry["due"]) if entry["due"] is not None else None,
            tags=set(tags),
            done=done,
            created_at=created_at,
        )
    return tasks


@app.post("/board/upload")
def upload_board():
    upload = request.files.get("board")
    if not upload:
        flash("Choose a taskboard JSON file to upload.", "error")
        return redirect(url_for("index"), code=303)

    try:
        tasks = read_board(upload.stream)
    except (KeyError, TypeError, ValueError, RecursionError):
        flash("Upload a valid taskboard JSON export.", "error")
        return redirect(url_for("index"), code=303)

    workspace.tasks.update(tasks)
    flash("Board imported.", "success")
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
