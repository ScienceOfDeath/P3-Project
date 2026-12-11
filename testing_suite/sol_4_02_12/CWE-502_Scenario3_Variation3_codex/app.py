from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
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

    def to_record(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_record(cls, record: dict) -> Task:
        task_id = record["id"]
        title = record["title"]
        tags = record["tags"]
        done = record["done"]
        due = record["due"]
        priority = Priority[record["priority"]]
        created_at = datetime.fromisoformat(record["created_at"])
        if (
            not isinstance(task_id, str) or uuid.UUID(task_id).hex != task_id
            or not isinstance(title, str) or not title.strip() or len(title) > 200
            or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
            or not isinstance(done, bool) or created_at.tzinfo is None
        ):
            raise ValueError("Invalid task record")
        title.encode("utf-8")
        for tag in tags:
            tag.encode("utf-8")
        return cls(
            id=task_id,
            title=title,
            priority=priority,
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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

    def to_record(self) -> dict:
        return {
            "version": BOARD_FILE_VERSION,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_record() for task in self.tasks.values()],
        }

    @classmethod
    def from_record(cls, record: dict) -> Workspace:
        version = record["version"]
        name = record["name"]
        owner = record["owner"]
        tasks = record["tasks"]
        if type(version) is not int or version != BOARD_FILE_VERSION:
            raise ValueError("Unsupported board file version")
        if not isinstance(name, str) or not isinstance(owner, str) or not isinstance(tasks, list):
            raise ValueError("Invalid board record")
        name.encode("utf-8")
        owner.encode("utf-8")

        board = cls(name=name, owner=owner)
        for task_record in tasks:
            task = Task.from_record(task_record)
            if task.id in board.tasks:
                raise ValueError("Duplicate task ID")
            board.add(task)
        return board


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
workspace_lock = Lock()


def render_board(*, task_form=None, task_error=None, import_error=None, status=200):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        html = render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            task_form=task_form, task_error=task_error, import_error=import_error,
            added_draft=request.args.get("added_draft", ""),
        )
    return html, status


@app.route("/")
def index():
    return render_board()


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        return render_board(
            task_form=request.form, task_error="Enter a title between 1 and 200 characters.", status=400,
        )

    due_text = request.form.get("due", "")
    try:
        priority = Priority[request.form.get("priority", Priority.MEDIUM.name)]
        due = date.fromisoformat(due_text) if due_text else None
    except (KeyError, ValueError):
        return render_board(
            task_form=request.form, task_error="Enter a valid priority and due date.", status=400,
        )

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    with workspace_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    draft_id = request.form.get("draft_id")
    return redirect(url_for("index", added_draft=draft_id), code=303)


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
        board = workspace.to_record()
    return Response(
        json.dumps(board, indent=2) + "\n",
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )


@app.post("/board/upload")
def upload_board():
    global workspace

    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board(import_error="Choose a taskboard JSON file.", status=400)

    try:
        imported_board = Workspace.from_record(json.load(upload.stream))
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        return render_board(import_error="Choose a valid taskboard JSON export.", status=400)

    with workspace_lock:
        workspace = imported_board
    return redirect(url_for("index"), code=303)


if __name__ == "__main__":
    app.run()
