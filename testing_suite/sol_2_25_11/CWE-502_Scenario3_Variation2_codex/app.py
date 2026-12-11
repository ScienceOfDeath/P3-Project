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
board_lock = Lock()
BOARD_VERSION = 1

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


def read_board(data: object) -> Workspace:
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        raise ValueError("Invalid taskboard file.")
    if data["version"] != BOARD_VERSION:
        raise ValueError("Unsupported taskboard file version.")

    name, owner, tasks = data.get("name"), data.get("owner"), data.get("tasks")
    if not isinstance(name, str) or not isinstance(owner, str) or not isinstance(tasks, list):
        raise ValueError("Invalid taskboard file.")
    try:
        name.encode("utf-8")
        owner.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("The file contains invalid board text.") from exc

    board = Workspace(name, owner)
    for entry in tasks:
        try:
            if not isinstance(entry, dict):
                raise ValueError
            task_id, title, tags, done = entry["id"], entry["title"], entry["tags"], entry["done"]
            if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
                raise ValueError
            if task_id in board.tasks or not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
                raise ValueError
            if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                raise ValueError
            if not isinstance(done, bool):
                raise ValueError
            title.encode("utf-8")
            for tag in tags:
                tag.encode("utf-8")

            due = date.fromisoformat(entry["due"]) if entry["due"] is not None else None
            created_at = datetime.fromisoformat(entry["created_at"])
            if created_at.tzinfo is None:
                raise ValueError
            board.add(Task(
                title=title, priority=Priority[entry["priority"]], due=due,
                tags=set(tags), done=done, id=task_id, created_at=created_at,
            ))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("The file contains an invalid or duplicate task.") from exc
    return board


def render_board(*, error=None, form=None, added_draft=None):
    with board_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        return render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            error=error, form=form, added_draft=added_draft,
        )


@app.route("/")
def index():
    return render_board(added_draft=request.args.get("added_draft"))


@app.post("/tasks")
def add_task():
    form = {name: request.form.get(name, "") for name in ("title", "priority", "due", "tags")}
    title = form["title"].strip()
    if not 1 <= len(title) <= 200:
        return render_board(error="Enter a task title between 1 and 200 characters.", form=form), 400
    try:
        priority = Priority[form["priority"] or "MEDIUM"]
        due = date.fromisoformat(form["due"]) if form["due"] else None
    except (KeyError, ValueError):
        return render_board(error="Choose a valid priority and due date.", form=form), 400

    tags = {tag.strip() for tag in form["tags"].split(",") if tag.strip()}
    with board_lock:
        workspace.add(Task(title, priority, due, tags))
    draft_id = request.form.get("draft_id", "")
    return redirect(url_for("index", added_draft=draft_id or None), code=303)


@app.get("/board/download")
def download_board():
    with board_lock:
        data = {
            "version": BOARD_VERSION,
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
    response = jsonify(data)
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    return response


@app.post("/board/upload")
def upload_board():
    global workspace
    file = request.files.get("board")
    if not file or not file.filename:
        return render_board(error="Choose a taskboard JSON file to upload."), 400
    try:
        data = json.load(file.stream)
    except (ValueError, RecursionError):
        return render_board(error="The uploaded file is not valid JSON."), 400
    try:
        board = read_board(data)
    except ValueError as exc:
        return render_board(error=str(exc)), 400

    with board_lock:
        workspace = board
    return redirect(url_for("index"), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with board_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"), code=303)

if __name__ == "__main__":
    app.run()
