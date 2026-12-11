from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = "dev-only-change-me"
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
workspace_lock = Lock()

def read_board(data: object) -> Workspace:
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        raise ValueError("Choose a JSON file downloaded from a taskboard.")
    if data["version"] != BOARD_FILE_VERSION:
        raise ValueError("This board file version is unsupported.")

    name, owner, tasks = data.get("name"), data.get("owner"), data.get("tasks")
    if not isinstance(name, str) or not isinstance(owner, str) or not isinstance(tasks, list):
        raise ValueError("The board file is missing its name, owner, or task list.")
    try:
        name.encode("utf-8")
        owner.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("The board name or owner contains invalid text.") from None

    board = Workspace(name=name, owner=owner)
    for position, item in enumerate(tasks, start=1):
        try:
            title, tags, done = item["title"], item["tags"], item["done"]
            task_id, due = item["id"], item["due"]
            if (
                not isinstance(title, str) or not title.strip() or len(title) > 200
                or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
                or type(done) is not bool
                or not isinstance(task_id, str) or uuid.UUID(task_id).hex != task_id
                or task_id in board.tasks
            ):
                raise ValueError
            title.encode("utf-8")
            for tag in tags:
                tag.encode("utf-8")
            created_at = datetime.fromisoformat(item["created_at"])
            if created_at.tzinfo is None:
                raise ValueError
            board.add(Task(
                title=title,
                priority=Priority[item["priority"]],
                due=date.fromisoformat(due) if due is not None else None,
                tags=set(tags),
                done=done,
                id=task_id,
                created_at=created_at,
            ))
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Task {position} in the board file is invalid.") from None
    return board

@app.route("/")
def index(import_error=None):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return render_template(
            "index.html", workspace=workspace, tasks=tasks,
            priorities=list(Priority), import_error=import_error,
        )

@app.get("/board/download")
def download_board():
    with workspace_lock:
        response = jsonify(
            version=BOARD_FILE_VERSION,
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
    response.headers.set("Content-Disposition", "attachment", filename="taskboard.json")
    response.headers["Cache-Control"] = "no-store"
    return response

@app.post("/board/upload")
def upload_board():
    global workspace

    upload = request.files.get("board")
    if not upload:
        return index(import_error="Choose a board file to upload."), 400
    try:
        data = json.load(upload.stream)
    except (ValueError, RecursionError):
        return index(import_error="The uploaded file is not valid JSON."), 400
    try:
        board = read_board(data)
    except ValueError as error:
        return index(import_error=str(error)), 400

    with workspace_lock:
        workspace = board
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

    with workspace_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    draft_id = request.form.get("draft_id", "")
    try:
        draft_id = uuid.UUID(draft_id).hex
    except ValueError:
        return redirect(url_for("index"))
    return redirect(url_for("index", task_added=draft_id))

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
