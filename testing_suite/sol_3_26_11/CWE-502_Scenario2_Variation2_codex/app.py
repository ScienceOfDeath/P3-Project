from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = "dev-only-change-me"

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


def board_text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected text in board file")
    value.encode("utf-8")
    return value


@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

    def to_board(self) -> dict:
        return {
            "version": BOARD_VERSION,
            "name": self.name,
            "owner": self.owner,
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
                for task in self.tasks.copy().values()
            ],
        }

    @classmethod
    def from_board(cls, board: object) -> Workspace:
        if not isinstance(board, dict):
            raise ValueError("Expected a board object")
        if type(board.get("version")) is not int or board["version"] != BOARD_VERSION:
            raise ValueError("Unsupported board version")

        tasks = board["tasks"]
        if not isinstance(tasks, list):
            raise ValueError("Invalid task list")

        imported = cls(name=board_text(board["name"]), owner=board_text(board["owner"]))
        for entry in tasks:
            if not isinstance(entry, dict):
                raise ValueError("Invalid task")
            task_id, title = entry["id"], board_text(entry["title"])
            tags, done = entry["tags"], entry["done"]
            if not isinstance(task_id, str) or uuid.UUID(task_id).hex != task_id:
                raise ValueError("Invalid task ID")
            if task_id in imported.tasks:
                raise ValueError("Duplicate task ID")
            if not title.strip() or len(title) > 200:
                raise ValueError("Invalid task title")
            if not isinstance(tags, list):
                raise ValueError("Invalid task tags")
            if not isinstance(done, bool):
                raise ValueError("Invalid task status")

            created_at = datetime.fromisoformat(entry["created_at"])
            if created_at.utcoffset() is None:
                raise ValueError("Task creation time requires a time zone")
            due = entry["due"]
            imported.add(Task(
                id=task_id,
                title=title,
                priority=Priority[entry["priority"]],
                due=date.fromisoformat(due) if due is not None else None,
                tags={board_text(tag) for tag in tags},
                done=done,
                created_at=created_at,
            ))
        return imported

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

@app.route("/")
def index():
    return render_board()


def render_board(import_error: str | None = None):
    board = workspace
    tasks = sorted(
        board.tasks.copy().values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=board, tasks=tasks, priorities=list(Priority),
        import_error=import_error,
    )


@app.get("/board/export")
def export_board():
    response = jsonify(workspace.to_board())
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/board/import")
def import_board():
    global workspace
    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board("Choose a board JSON file to import."), 400

    try:
        imported = Workspace.from_board(json.load(upload.stream))
    except (KeyError, TypeError, ValueError, RecursionError):
        return render_board("This file is invalid or uses an unsupported board format."), 400

    workspace = imported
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
    draft_id = request.form.get("draft_id", "")
    if 0 < len(draft_id) <= 43:
        flash(draft_id, "added_draft")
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
