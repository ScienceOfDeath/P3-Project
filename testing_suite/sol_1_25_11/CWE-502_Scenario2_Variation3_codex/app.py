from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, Response, abort, redirect, render_template, request, session, url_for

MAX_BOARD_BYTES = 2 * 1024 * 1024
BOARD_VERSION = 1
HEX_ID = re.compile(r"[0-9a-f]{32}")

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
workspace_lock = Lock()
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

@app.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(403)


def render_board(*, import_error=None, submitted_draft="", imported=False, status=200):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        page = render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            csrf_token=session["csrf_token"], import_error=import_error,
            submitted_draft=submitted_draft, imported=imported,
        )
    return Response(
        page, status=status, mimetype="text/html",
        headers={"Cache-Control": "private, no-store", "X-Frame-Options": "DENY"},
    )


@app.get("/")
def index():
    draft_id = request.args.get("submitted_draft", "")
    return render_board(
        submitted_draft=draft_id if HEX_ID.fullmatch(draft_id) else "",
        imported=request.args.get("imported") == "1",
    )


def encode_board(tasks):
    board = {
        "version": BOARD_VERSION,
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
            for task in tasks
        ],
    }
    return json.dumps(board, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def board_fits(tasks):
    # Reserve one byte for each completed task so it can be toggled back to false.
    return len(encode_board(tasks)) + sum(task.done for task in tasks) <= MAX_BOARD_BYTES


def unique_json_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def decode_board(data):
    board = json.loads(data.decode("utf-8"), object_pairs_hook=unique_json_object)
    if (
        not isinstance(board, dict) or board.keys() != {"version", "tasks"}
        or type(board["version"]) is not int or board["version"] != BOARD_VERSION
        or not isinstance(board["tasks"], list)
    ):
        raise ValueError("Invalid board format")

    tasks = {}
    for row in board["tasks"]:
        if not isinstance(row, dict) or row.keys() != {
            "id", "title", "priority", "due", "tags", "done", "created_at",
        }:
            raise ValueError("Invalid task format")
        task_id, title, tags = row["id"], row["title"], row["tags"]
        if (
            not isinstance(task_id, str) or not HEX_ID.fullmatch(task_id) or task_id in tasks
            or not isinstance(title, str) or not title.strip() or len(title) > 200
            or not isinstance(row["priority"], str) or row["priority"] not in Priority.__members__
            or not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)
            or not isinstance(row["done"], bool)
            or not isinstance(row["created_at"], str)
            or (row["due"] is not None and not isinstance(row["due"], str))
        ):
            raise ValueError("Invalid task fields")
        due = date.fromisoformat(row["due"]) if row["due"] is not None else None
        created_at = datetime.fromisoformat(row["created_at"])
        if created_at.tzinfo != timezone.utc:
            raise ValueError("Task timestamps must use UTC")
        tasks[task_id] = Task(
            id=task_id, title=title, priority=Priority[row["priority"]], due=due,
            tags=set(tags), done=row["done"], created_at=created_at,
        )
    # Re-encoding also rejects escaped lone surrogates before they reach the template.
    if not board_fits(tasks.values()):
        raise ValueError("Board exceeds the size limit")
    return tasks


@app.get("/board/export")
def export_board():
    with workspace_lock:
        data = encode_board(workspace.tasks.values())
    return Response(data, mimetype="application/json", headers={
        "Content-Disposition": 'attachment; filename="taskboard.json"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename or request.form.get("replace") != "yes":
        return render_board(import_error="Choose a board file and confirm replacement.", status=400)

    data = upload.stream.read(MAX_BOARD_BYTES + 1)
    if len(data) > MAX_BOARD_BYTES:
        return render_board(import_error="Choose a board file of 2 MiB or less.", status=413)
    try:
        tasks = decode_board(data)
    except (ValueError, RecursionError):
        return render_board(import_error="Choose a valid Taskboard JSON export.", status=400)

    with workspace_lock:
        workspace.tasks = tasks
    return redirect(url_for("index", imported=1), code=303)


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

    task = Task(title=title, priority=priority, due=due, tags=tags)
    with workspace_lock:
        if not board_fits([*workspace.tasks.values(), task]):
            abort(413, description="The board has reached its 2 MiB size limit.")
        workspace.add(task)
    draft_id = request.form.get("draft_id", "")
    return redirect(
        url_for("index", submitted_draft=draft_id if HEX_ID.fullmatch(draft_id) else None),
        code=303,
    )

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
