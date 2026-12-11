from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, Response, abort, redirect, render_template, request, url_for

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


def parse_due(value: str) -> date:
    due = date.fromisoformat(value)
    if due.isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return due


def is_board_text(value: object) -> bool:
    return isinstance(value, str) and not re.search(r"[\ud800-\udfff]", value)


def read_board(data: object) -> Workspace:
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
        or not is_board_text(data.get("name"))
        or not is_board_text(data.get("owner"))
        or not isinstance(data.get("tasks"), list)
    ):
        raise ValueError("Invalid board")

    board = Workspace(name=data["name"], owner=data["owner"])
    for record in data["tasks"]:
        if not isinstance(record, dict):
            raise ValueError("Invalid task")
        task_id = record["id"]
        title = record["title"]
        tags = record["tags"]
        done = record["done"]
        due = record["due"]
        if (
            not isinstance(task_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", task_id)
            or task_id in board.tasks
            or not is_board_text(title)
            or not title.strip()
            or len(title) > 200
            or not isinstance(tags, list)
            or not all(is_board_text(tag) for tag in tags)
            or not isinstance(done, bool)
        ):
            raise ValueError("Invalid task")
        created_at = datetime.fromisoformat(record["created_at"])
        if created_at.utcoffset() is None:
            raise ValueError("Task creation time needs a time zone")
        board.add(Task(
            title=title,
            priority=Priority[record["priority"]],
            due=parse_due(due) if due is not None else None,
            tags=set(tags),
            done=done,
            id=task_id,
            created_at=created_at,
        ))
    return board


def render_board(error=None, form_values=None, status=200):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        page = render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            error=error,
            form_values=form_values or {},
        )
    return page, status


@app.route("/")
def index():
    return render_board()


@app.post("/tasks")
def add_task():
    form = request.form
    title = form.get("title", "").strip()
    if not title or len(title) > 200:
        return render_board("Enter a task title of 1 to 200 characters.", form, 400)

    try:
        priority = Priority[form.get("priority", "MEDIUM")]
    except KeyError:
        return render_board("Select a valid priority.", form, 400)

    due_text = form.get("due", "").strip()
    try:
        due = parse_due(due_text) if due_text else None
    except ValueError:
        return render_board("Enter a valid due date in YYYY-MM-DD format.", form, 400)

    tags = {tag.strip() for tag in form.get("tags", "").split(",") if tag.strip()}
    with workspace_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))

    draft_id = form.get("draft_id", "")
    if re.fullmatch(r"[0-9a-f]{32}", draft_id):
        return redirect(url_for("index", saved_draft=draft_id), code=303)
    return redirect(url_for("index"), code=303)


@app.get("/board/download")
def download_board():
    with workspace_lock:
        data = {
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
    return Response(
        json.dumps(data, indent=2) + "\n",
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )


@app.post("/board/upload")
def upload_board():
    global workspace
    uploaded_file = request.files.get("board_file")
    if not uploaded_file:
        return render_board("Choose a board JSON file to upload.", status=400)

    try:
        board = read_board(json.load(uploaded_file))
    except (KeyError, ValueError, TypeError, RecursionError):
        return render_board("This file is not a valid taskboard export.", status=400)

    with workspace_lock:
        workspace = board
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
