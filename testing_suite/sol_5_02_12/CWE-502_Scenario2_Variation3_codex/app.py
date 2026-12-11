from __future__ import annotations

import json
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, Response, abort, redirect, render_template, request, session, url_for

MAX_BOARD_BYTES = 8 * 1024 * 1024
MAX_TASKS = 1000
MAX_TITLE_LENGTH = 200
MAX_TAGS = 20
MAX_TAG_LENGTH = 40

app = Flask(__name__, template_folder="Templates")
app.config.update(
    SECRET_KEY=os.environ.get("TASKBOARD_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=MAX_BOARD_BYTES + 64 * 1024,
)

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


@app.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
            abort(403, "Invalid form token. Reload the board and try again.")


def unique_json_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def board_text(value, max_length):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError("Invalid text field")
    value.encode("utf-8")  # Reject lone surrogates in JSON string escapes.
    return value


def parse_board(raw):
    board = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_json_object)
    if (
        not isinstance(board, dict)
        or board.keys() != {"version", "name", "owner", "tasks"}
        or type(board["version"]) is not int
        or board["version"] != 1
        or not isinstance(board["tasks"], list)
        or len(board["tasks"]) > MAX_TASKS
    ):
        raise ValueError("Invalid board format")

    imported = Workspace(board_text(board["name"], 200), board_text(board["owner"], 200))
    for item in board["tasks"]:
        if (
            not isinstance(item, dict)
            or item.keys() != {"id", "title", "priority", "due", "tags", "done", "created_at"}
            or type(item["done"]) is not bool
            or not isinstance(item["tags"], list)
            or len(item["tags"]) > MAX_TAGS
        ):
            raise ValueError("Invalid task format")

        task_id = board_text(item["id"], 32)
        if uuid.UUID(hex=task_id).hex != task_id or task_id in imported.tasks:
            raise ValueError("Invalid or duplicate task ID")
        created_at = datetime.fromisoformat(board_text(item["created_at"], 40))
        if created_at.tzinfo is None:
            raise ValueError("Missing timestamp timezone")
        due = item["due"]
        tags = {board_text(tag, MAX_TAG_LENGTH) for tag in item["tags"]}
        if len(tags) != len(item["tags"]):
            raise ValueError("Duplicate task tags")
        imported.add(Task(
            id=task_id,
            title=board_text(item["title"], MAX_TITLE_LENGTH),
            priority=Priority[board_text(item["priority"], 6)],
            due=date.fromisoformat(board_text(due, 10)) if due is not None else None,
            tags=tags,
            done=item["done"],
            created_at=created_at.astimezone(timezone.utc),
        ))
    return imported


@app.route("/")
def index():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        return render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            csrf_token=session["csrf_token"], max_title_length=MAX_TITLE_LENGTH,
        )


@app.get("/board/export")
def export_board():
    with workspace_lock:
        board = {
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
        json.dumps(board, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="taskboard.json"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/board/import")
def import_board():
    if request.form.get("replace") != "yes":
        abort(400, "Confirm that the file should replace the current board.")
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        abort(400, "Choose a board file to upload.")
    raw = upload.stream.read(MAX_BOARD_BYTES + 1)
    if len(raw) > MAX_BOARD_BYTES:
        abort(413, "Board files must be 8 MiB or smaller.")
    try:
        imported = parse_board(raw)
    except (ValueError, KeyError, OverflowError, RecursionError):
        abort(400, "The file is not a valid version 1 taskboard export.")

    with workspace_lock:
        workspace.name = imported.name
        workspace.owner = imported.owner
        workspace.tasks = imported.tasks
    return redirect(url_for("index"), code=303)

@app.post("/tasks")
def add_task():
    title = request.form.get("title","").strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        abort(400, "Enter a task title up to 200 characters.")
    
    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags","").split(",") if t.strip()}
    if len(tags) > MAX_TAGS or any(len(tag) > MAX_TAG_LENGTH for tag in tags):
        abort(400, "Use up to 20 tags of up to 40 characters each.")

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    with workspace_lock:
        if len(workspace.tasks) >= MAX_TASKS:
            abort(409, "The board already has 1,000 tasks.")
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    if request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json":
        return "", 204
    return redirect(url_for("index"), code=303)

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with workspace_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"), code=303)

if __name__ == "__main__":
    app.run()
