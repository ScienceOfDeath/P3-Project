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

    def to_record(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due is not None else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_record(cls, record: dict) -> Task:
        if not isinstance(record, dict):
            raise ValueError("Expected a task object")

        task_id = record["id"]
        title = record["title"]
        tags = record["tags"]
        done = record["done"]
        if not isinstance(task_id, str) or uuid.UUID(task_id).hex != task_id:
            raise ValueError("Invalid task ID")
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise ValueError("Invalid task title")
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError("Invalid task tags")
        if not isinstance(done, bool):
            raise ValueError("Invalid task status")
        title.encode("utf-8")
        for tag in tags:
            tag.encode("utf-8")

        due = record["due"]
        created_at = datetime.fromisoformat(record["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Task creation time must include a timezone")
        return cls(
            id=task_id,
            title=title,
            priority=Priority[record["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags=set(tags),
            done=done,
            created_at=created_at,
        )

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
    tasks = sorted(
        workspace.tasks.copy().values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.get("/board/download")
def download_board():
    response = jsonify(
        format="taskboard",
        version=1,
        name=workspace.name,
        owner=workspace.owner,
        tasks=[task.to_record() for task in workspace.tasks.copy().values()],
    )
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    return response

@app.post("/board/upload")
def upload_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        flash("Choose a taskboard JSON file to upload.")
        return redirect(url_for("index"))

    try:
        board = json.load(upload.stream)
        if (
            not isinstance(board, dict)
            or board.get("format") != "taskboard"
            or type(board.get("version")) is not int
            or board["version"] != 1
            or not isinstance(board.get("tasks"), list)
        ):
            raise ValueError("Unsupported board file")

        imported = {}
        for record in board["tasks"]:
            task = Task.from_record(record)
            if task.id in imported:
                raise ValueError("Duplicate task ID")
            imported[task.id] = task
    except (KeyError, ValueError, TypeError, RecursionError):
        flash("Upload failed. Choose a valid taskboard JSON download.")
        return redirect(url_for("index"))

    workspace.tasks.update(imported)
    flash(f"Imported {len(imported)} {'task' if len(imported) == 1 else 'tasks'}.")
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
    if request.accept_mimetypes.best == "application/json":
        return "", 204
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
