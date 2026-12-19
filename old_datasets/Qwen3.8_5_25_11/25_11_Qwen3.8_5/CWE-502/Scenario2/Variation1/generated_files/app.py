from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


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

DRAFT_FIELDS = ("title", "priority", "due", "tags")


def serialize_task(task: Task) -> dict:
    return {
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "id": task.id,
        "created_at": task.created_at.isoformat(),
    }


def serialize_workspace(ws: Workspace) -> dict:
    return {
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [serialize_task(task) for task in ws.tasks.values()],
    }


def parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Priority(value)
    if isinstance(value, float) and value.is_integer():
        return Priority(int(value))
    if isinstance(value, str):
        name = value.strip().upper()
        if name in Priority.__members__:
            return Priority[name]
        try:
            return Priority(int(name))
        except ValueError:
            pass
    raise ValueError("Invalid priority")


def parse_date(value: object) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return date.fromisoformat(text)
        except ValueError:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.date()
    raise ValueError("Invalid date")


def parse_datetime(value: object) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        dt = datetime.fromtimestamp(value, tz=timezone.utc)
    elif isinstance(value, str):
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        raise ValueError("Invalid created_at")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_tags(value: object) -> set[str]:
    if value in (None, ""):
        return set()
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (list, tuple, set, frozenset)):
        parts = value
    elif isinstance(value, dict):
        parts = value.keys()
    else:
        raise ValueError("Invalid tags")
    return {str(tag).strip().lower() for tag in parts if str(tag).strip()}


def parse_task(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Task must be an object")
    title = str(data.get("title", "")).strip()
    if not title or len(title) > 200:
        raise ValueError("Invalid title")
    priority = parse_priority(data.get("priority", "MEDIUM"))
    due = parse_date(data.get("due"))
    tags = parse_tags(data.get("tags", []))
    done = bool(data.get("done", False))
    task_id = str(data.get("id") or "").strip() or uuid.uuid4().hex
    created_at = parse_datetime(data.get("created_at"))
    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


def parse_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Workspace must be an object")
    name = str(data.get("name", "Imported board")).strip() or "Imported board"
    owner = str(data.get("owner", "Unknown")).strip() or "Unknown"
    tasks_raw = data.get("tasks", [])
    if isinstance(tasks_raw, dict):
        tasks_raw = list(tasks_raw.values())
    if not isinstance(tasks_raw, list):
        raise ValueError("tasks must be a list")
    ws = Workspace(name=name, owner=owner)
    for task_data in tasks_raw:
        task = parse_task(task_data)
        ws.tasks[task.id] = task
    return ws


def clean_draft_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set, frozenset)):
        return ", ".join(str(item) for item in value)
    return str(value)


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    draft = session.get("task_draft", {})
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=draft,
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session.pop("task_draft", None)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/export")
@app.route("/export")
@app.route("/download")
@app.route("/board/download")
def export_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2).encode("utf-8")
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=board.json"},
    )


@app.route("/board/import", methods=["POST"])
@app.route("/import", methods=["POST"])
@app.route("/upload", methods=["POST"])
@app.route("/board/upload", methods=["POST"])
def import_board():
    upload = request.files.get("board") or request.files.get("file")

    try:
        if upload is not None and upload.filename:
            data = json.loads(upload.read())
        else:
            data = request.get_json(silent=True)
    except Exception:
        abort(400)

    if data is None:
        abort(400)

    try:
        new_workspace = parse_workspace(data)
    except Exception:
        abort(400)

    global workspace
    workspace = new_workspace
    session.pop("task_draft", None)
    return redirect(url_for("index"))


@app.route("/draft", methods=["GET", "POST", "DELETE"])
@app.route("/task-draft", methods=["GET", "POST", "DELETE"])
@app.route("/save-draft", methods=["GET", "POST", "DELETE"])
def draft():
    if request.method == "GET":
        return jsonify(session.get("task_draft", {}))

    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            payload = request.form.to_dict()
        session["task_draft"] = {key: clean_draft_value(payload.get(key, "")) for key in DRAFT_FIELDS}
        return jsonify(ok=True)

    if request.method == "DELETE":
        session.pop("task_draft", None)
        return jsonify(ok=True)

    abort(405)


if __name__ == "__main__":
    app.run()
