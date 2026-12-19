from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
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

def _parse_datetime(value):
    if not value:
        return datetime.now(timezone.utc)

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        if "T" not in text and " " not in text:
            text = f"{text}T00:00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return datetime.now(timezone.utc)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def _task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be a JSON object.")

    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required.")

    priority_raw = data.get("priority", "MEDIUM")
    try:
        if isinstance(priority_raw, int):
            priority = Priority(priority_raw)
        else:
            priority = Priority[str(priority_raw).strip().upper()]
    except (KeyError, ValueError):
        raise ValueError(f"Invalid priority: {priority_raw}")

    due_raw = data.get("due")
    if due_raw:
        try:
            due = date.fromisoformat(str(due_raw).strip())
        except ValueError as exc:
            raise ValueError(f"Invalid due date: {due_raw}") from exc
    else:
        due = None

    raw_tags = data.get("tags") or []
    if isinstance(raw_tags, str):
        raw_tags = [tag.strip() for tag in raw_tags.split(",")]
    elif not isinstance(raw_tags, (list, tuple, set)):
        raw_tags = [raw_tags]

    tags = {str(tag).strip().lower() for tag in raw_tags if str(tag).strip()}

    task_id = str(data.get("id") or uuid.uuid4().hex).strip() or uuid.uuid4().hex

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=bool(data.get("done", False)),
        id=task_id,
        created_at=_parse_datetime(data.get("created_at")),
    )

def _workspace_to_dict(ws: Workspace) -> dict:
    return {
        "format": "taskboard-json",
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_task_to_dict(task) for task in ws.tasks.values()],
    }

def _workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must be a JSON object.")

    name = str(data.get("name", "Imported board")).strip() or "Imported board"
    owner = str(data.get("owner", "Unknown")).strip() or "Unknown"

    raw_tasks = data.get("tasks") or []
    if isinstance(raw_tasks, dict):
        raw_tasks = list(raw_tasks.values())
    if not isinstance(raw_tasks, list):
        raise ValueError("Board tasks must be a list.")

    tasks: dict[str, Task] = {}
    for item in raw_tasks:
        task = _task_from_dict(item)
        if task.id in tasks:
            task.id = uuid.uuid4().hex
        tasks[task.id] = task

    return Workspace(name=name, owner=owner, tasks=tasks)

def _draft_from_form() -> dict:
    return {
        "title": request.form.get("title", ""),
        "priority": request.form.get("priority", "MEDIUM"),
        "due": request.form.get("due", ""),
        "tags": request.form.get("tags", ""),
    }

def _draft_is_meaningful(draft: dict) -> bool:
    return bool(
        draft.get("title", "").strip()
        or draft.get("due", "").strip()
        or draft.get("tags", "").strip()
        or draft.get("priority", "MEDIUM") != "MEDIUM"
    )

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    draft = session.get("draft") or {}
    message = session.pop("message", None)
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=draft,
        message=message,
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        session["draft"] = _draft_from_form()
        session["message"] = "Task title is required and must be 200 characters or fewer."
        return redirect(url_for("index"))

    priority_raw = request.form.get("priority", "MEDIUM")
    try:
        priority = Priority[str(priority_raw).strip().upper()]
    except KeyError:
        session["draft"] = _draft_from_form()
        session["message"] = "Invalid priority."
        return redirect(url_for("index"))

    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        session["draft"] = _draft_from_form()
        session["message"] = "Invalid due date."
        return redirect(url_for("index"))

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session.pop("draft", None)
    session["message"] = "Task added."
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.post("/draft")
def save_draft():
    draft = _draft_from_form()
    if _draft_is_meaningful(draft):
        session["draft"] = draft
    else:
        session.pop("draft", None)
    return {"ok": True}

@app.route("/board/download")
def download_board():
    payload = _workspace_to_dict(workspace)
    filename = secure_filename(f"{workspace.name}.json") or "board.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )

@app.post("/board/upload")
def upload_board():
    global workspace

    file = request.files.get("board_file")
    if file is None or file.filename == "":
        session["message"] = "Choose a board file to upload."
        return redirect(url_for("index"))

    try:
        payload = json.loads(file.read().decode("utf-8"))
        imported = _workspace_from_dict(payload)
    except Exception as exc:
        session["message"] = f"Upload failed: {exc}"
        return redirect(url_for("index"))

    mode = request.form.get("mode", "replace")
    if mode == "merge":
        imported_count = 0
        for task in imported.tasks.values():
            if task.id in workspace.tasks:
                task.id = uuid.uuid4().hex
            workspace.add(task)
            imported_count += 1
        session["message"] = f"Imported {imported_count} tasks into {workspace.name}."
    else:
        workspace = imported
        session["message"] = f"Board replaced with {workspace.name}."

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
