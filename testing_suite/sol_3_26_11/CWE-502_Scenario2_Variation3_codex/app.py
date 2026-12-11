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

from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for

MAX_BOARD_BYTES = 2 * 1024 * 1024
BOARD_FORMAT = "taskboard"
BOARD_VERSION = 1
TASK_ID = re.compile(r"[0-9a-f]{32}")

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


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.before_request
def check_csrf_token():
    if request.method == "POST":
        expected = session.get("csrf_token")
        if not expected:
            abort(403)
        supplied = request.form.get("csrf_token", "")
        if not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(403)


def encode_board(tasks):
    records = [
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
    ]
    return json.dumps(
        {"format": BOARD_FORMAT, "version": BOARD_VERSION, "tasks": records},
        separators=(",", ":"),
    ).encode("ascii")


def require_board_capacity(tasks):
    # Reserve one byte for each completed task so toggles always fit (false is longer).
    if len(encode_board(tasks)) + sum(task.done for task in tasks) > MAX_BOARD_BYTES:
        abort(413, "The board would exceed the 2 MiB file limit.")


def parse_board(raw):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    board = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    if (
        not isinstance(board, dict)
        or board.keys() != {"format", "version", "tasks"}
        or board["format"] != BOARD_FORMAT
        or type(board["version"]) is not int
        or board["version"] != BOARD_VERSION
        or not isinstance(board["tasks"], list)
    ):
        raise ValueError("Invalid board format")

    tasks = {}
    for record in board["tasks"]:
        if not isinstance(record, dict) or record.keys() != {
            "id", "title", "priority", "due", "tags", "done", "created_at"
        }:
            raise ValueError("Invalid task fields")

        task_id = record["id"]
        title = record["title"]
        tags = record["tags"]
        if (
            not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id) or task_id in tasks
            or not isinstance(title, str) or not 0 < len(title) <= 200 or title != title.strip()
            or type(record["done"]) is not bool
            or not isinstance(tags, list)
            or any(not isinstance(tag, str) or not tag.strip() for tag in tags)
        ):
            raise ValueError("Invalid task values")

        # Reject escaped lone surrogates, which cannot be rendered as UTF-8.
        title.encode("utf-8")
        for tag in tags:
            tag.encode("utf-8")

        due = date.fromisoformat(record["due"]) if record["due"] is not None else None
        created_at = datetime.fromisoformat(record["created_at"])
        if created_at.utcoffset() is None:
            raise ValueError("Missing creation time offset")
        tasks[task_id] = Task(
            id=task_id,
            title=title,
            priority=Priority[record["priority"]],
            due=due,
            tags=set(tags),
            done=record["done"],
            created_at=created_at.astimezone(timezone.utc),
        )
    return tasks


@app.get("/board/export")
def export_board():
    with workspace_lock:
        payload = encode_board(workspace.tasks.values())
    return Response(payload, mimetype="application/json", headers={
        "Content-Disposition": 'attachment; filename="taskboard.json"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or not upload.filename:
        abort(400, "Choose a taskboard JSON file.")
    payload = upload.stream.read(MAX_BOARD_BYTES + 1)
    if len(payload) > MAX_BOARD_BYTES:
        abort(413, "Board files must be 2 MiB or smaller.")
    try:
        imported = parse_board(payload)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        abort(400, "The file is not a valid taskboard export.")

    with workspace_lock:
        additions = {task_id: task for task_id, task in imported.items() if task_id not in workspace.tasks}
        if additions:
            require_board_capacity([*workspace.tasks.values(), *additions.values()])
            workspace.tasks.update(additions)
    flash(f"Imported {len(additions)} tasks. Already on this board: {len(imported) - len(additions)}.")
    return redirect(url_for("index"), code=303)

@app.route("/")
def index():
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda t: (t.done, -t.priority.value, t.created_at),
        )
    return Response(
        render_template(
            "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority),
            csrf_token=csrf_token(),
        ),
        headers={"Cache-Control": "no-store"},
    )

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
        require_board_capacity([*workspace.tasks.values(), task])
        workspace.add(task)
    draft_id = request.form.get("draft_id", "")
    query = {"saved_draft": draft_id} if TASK_ID.fullmatch(draft_id) else {}
    return redirect(url_for("index", **query), code=303)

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
