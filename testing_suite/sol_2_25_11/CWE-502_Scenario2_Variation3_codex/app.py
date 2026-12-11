from __future__ import annotations

import json
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for

app = Flask(__name__, template_folder="Templates")
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
)

BOARD_FILE_LIMIT = 5 * 1024 * 1024
BOARD_FORMAT_VERSION = 1
workspace_lock = Lock()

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


@app.before_request
def protect_board_changes():
    if request.method != "POST":
        return
    if request.endpoint == "import_board":
        request.max_content_length = BOARD_FILE_LIMIT + 64 * 1024
        request.max_form_parts = 2
    expected = session.get("csrf_token")
    if not expected or not secrets.compare_digest(
        expected.encode(), request.form.get("csrf_token", "").encode()
    ):
        abort(403, "Refresh the board and try again.")


@app.route("/")
def index():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
        csrf_token=session["csrf_token"],
    )


@app.get("/board/download")
def download_board():
    with workspace_lock:
        board = {
            "version": BOARD_FORMAT_VERSION,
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
        json.dumps(board, ensure_ascii=False, separators=(",", ":")),
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="taskboard.json"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def parse_board_task(item: object) -> Task:
    if not isinstance(item, dict) or item.keys() != {
        "id", "title", "priority", "due", "tags", "done", "created_at"
    }:
        raise ValueError

    task_id = item["id"]
    title = item["title"]
    tags = item["tags"]
    done = item["done"]
    if not isinstance(task_id, str) or len(task_id) != 32 or uuid.UUID(hex=task_id).hex != task_id:
        raise ValueError
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        raise ValueError
    if type(done) is not bool:
        raise ValueError
    title.encode("utf-8")
    for tag in tags:
        tag.encode("utf-8")

    priority = Priority[item["priority"]]
    due = None if item["due"] is None else date.fromisoformat(item["due"])
    created_at = datetime.fromisoformat(item["created_at"])
    if created_at.tzinfo is None:
        raise ValueError
    return Task(
        id=task_id, title=title, priority=priority, due=due, tags=set(tags),
        done=done, created_at=created_at.astimezone(timezone.utc),
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if not upload or request.mimetype != "multipart/form-data":
        abort(400, "Choose a taskboard JSON file to upload.")
    data = upload.stream.read(BOARD_FILE_LIMIT + 1)
    if len(data) > BOARD_FILE_LIMIT:
        abort(413, "The board file exceeds the 5 MiB upload limit.")

    imported = {}
    try:
        board = json.loads(data.decode("utf-8"))
        if (
            not isinstance(board, dict)
            or board.keys() != {"version", "name", "owner", "tasks"}
            or type(board["version"]) is not int
            or board["version"] != BOARD_FORMAT_VERSION
            or not isinstance(board["name"], str)
            or not isinstance(board["owner"], str)
            or not isinstance(board["tasks"], list)
        ):
            raise ValueError
        for item in board["tasks"]:
            task = parse_board_task(item)
            if task.id in imported:
                raise ValueError
            imported[task.id] = task
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        abort(400, "The file is invalid or uses an unsupported taskboard format.")

    with workspace_lock:
        new_tasks = {
            task_id: task for task_id, task in imported.items() if task_id not in workspace.tasks
        }
        workspace.tasks.update(new_tasks)
    flash(f"Imported {len(new_tasks)} tasks. Skipped {len(imported) - len(new_tasks)} existing tasks.")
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
    if request.accept_mimetypes.best == "application/json":
        return "", 204
    return redirect(url_for("index"))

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
