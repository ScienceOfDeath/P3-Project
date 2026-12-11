from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from enum import Enum
from io import BytesIO
from threading import Lock

from flask import (
    Flask, abort, flash, make_response, redirect, render_template, request,
    send_file, session, url_for,
)

BOARD_FORMAT = "taskboard"
MAX_BOARD_BYTES = 10 * 1024 * 1024
HEX_ID = re.compile(r"[0-9a-f]{32}")

app = Flask(__name__, template_folder="Templates")
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=MAX_BOARD_BYTES + 64 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))
board_lock = Lock()


@app.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        supplied = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
            abort(400, description="Form expired or invalid. Reload the board and try again.")


@app.route("/")
def index():
    with board_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    response = make_response(render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
        csrf_token=session["csrf_token"],
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/board/export")
def export_board():
    with board_lock:
        tasks = [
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
        ]
    payload = json.dumps(
        {"format": BOARD_FORMAT, "version": 1, "tasks": tasks},
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    response = send_file(
        BytesIO(payload), mimetype="application/json",
        as_attachment=True, download_name="taskboard.json",
        conditional=False,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def read_board(payload: bytes) -> dict[str, Task]:
    board = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_json_object)
    if (
        not isinstance(board, dict)
        or board.keys() != {"format", "version", "tasks"}
        or board["format"] != BOARD_FORMAT
        or type(board["version"]) is not int
        or board["version"] != 1
        or not isinstance(board["tasks"], list)
    ):
        raise ValueError("Invalid board format")

    tasks = {}
    for record in board["tasks"]:
        if not isinstance(record, dict) or record.keys() != {
            "id", "title", "priority", "due", "tags", "done", "created_at",
        }:
            raise ValueError("Invalid task fields")
        task_id = record["id"]
        title = record["title"]
        priority = record["priority"]
        due = record["due"]
        tags = record["tags"]
        created_at = record["created_at"]
        if (
            not isinstance(task_id, str)
            or not HEX_ID.fullmatch(task_id)
            or task_id in tasks
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 200
            or not isinstance(priority, str)
            or priority not in Priority.__members__
            or (due is not None and not isinstance(due, str))
            or not isinstance(tags, list)
            or any(not isinstance(tag, str) or not tag.strip() for tag in tags)
            or type(record["done"]) is not bool
            or not isinstance(created_at, str)
        ):
            raise ValueError("Invalid task values")
        # JSON escapes can represent lone surrogates that HTML and UTF-8 cannot encode.
        title.encode("utf-8")
        for tag in tags:
            tag.encode("utf-8")
        timestamp = datetime.fromisoformat(created_at)
        if timestamp.utcoffset() != timezone.utc.utcoffset(None):
            raise ValueError("Expected a UTC creation timestamp")
        tasks[task_id] = Task(
            id=task_id, title=title, priority=Priority[priority],
            due=date.fromisoformat(due) if due is not None else None,
            tags=set(tags), done=record["done"], created_at=timestamp,
        )
    return tasks


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None:
        abort(400, description="Choose a taskboard JSON file to upload.")
    payload = upload.stream.read(MAX_BOARD_BYTES + 1)
    if len(payload) > MAX_BOARD_BYTES:
        abort(413, description="Taskboard files can be up to 10 MB.")
    try:
        imported = read_board(payload)
    except (ValueError, RecursionError):
        abort(400, description="This file is not a valid taskboard export.")

    with board_lock:
        new_tasks = {
            task_id: task for task_id, task in imported.items()
            if task_id not in workspace.tasks
        }
        workspace.tasks.update(new_tasks)
    flash(f"Imported {len(new_tasks)} tasks. Skipped {len(imported) - len(new_tasks)} existing tasks.")
    return redirect(url_for("index"), code=303)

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

    with board_lock:
        workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    draft_id = request.form.get("draft_id", "")
    redirect_args = {"draft_saved": draft_id} if HEX_ID.fullmatch(draft_id) else {}
    return redirect(url_for("index", **redirect_args), code=303)

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with board_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        workspace.tasks[task_id] = replace(task, done=not task.done)
    return redirect(url_for("index"), code=303)

if __name__ == "__main__":
    app.run()
