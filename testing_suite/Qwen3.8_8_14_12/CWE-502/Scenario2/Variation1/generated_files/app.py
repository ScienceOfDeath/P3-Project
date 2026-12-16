from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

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

def _default_workspace() -> Workspace:
    ws = Workspace(name="Team board", owner="Alice")
    ws.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
    ws.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
    ws.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
    return ws

workspace = _default_workspace()

def _serialize_board() -> dict:
    return {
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

def _parse_task(item: dict) -> Task:
    title = str(item.get("title", "")).strip()
    if not title or len(title) > 200:
        abort(400)

    priority_name = str(item.get("priority", "MEDIUM")).strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        abort(400)

    due_raw = item.get("due")
    try:
        due = date.fromisoformat(str(due_raw)) if due_raw not in (None, "") else None
    except (TypeError, ValueError):
        abort(400)

    tags_raw = item.get("tags", [])
    if isinstance(tags_raw, str):
        tags_raw = [tags_raw]
    if not isinstance(tags_raw, list):
        abort(400)
    tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

    done = bool(item.get("done", False))

    task_id = str(item.get("id", "")).strip() or uuid.uuid4().hex
    if len(task_id) > 128:
        task_id = uuid.uuid4().hex

    created_raw = item.get("created_at")
    try:
        if created_raw in (None, ""):
            created_at = datetime.now(timezone.utc)
        else:
            created_at = datetime.fromisoformat(str(created_raw))
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        created_at = datetime.now(timezone.utc)

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def _parse_board(data: dict) -> tuple[str, str, dict[str, Task]]:
    if not isinstance(data, dict):
        abort(400)

    name = str(data.get("name", "")).strip() or workspace.name
    owner = str(data.get("owner", "")).strip() or workspace.owner
    tasks_raw = data.get("tasks", [])
    if not isinstance(tasks_raw, list):
        abort(400)

    tasks: dict[str, Task] = {}
    for item in tasks_raw:
        if not isinstance(item, dict):
            abort(400)
        task = _parse_task(item)
        while task.id in tasks:
            task.id = uuid.uuid4().hex
        tasks[task.id] = task

    return name, owner, tasks

def _get_draft() -> dict:
    draft = session.get("draft", {})
    if not isinstance(draft, dict):
        draft = {}

    title = str(draft.get("title", ""))[:200]

    priority = str(draft.get("priority", "MEDIUM")).strip().upper()
    if priority not in {p.name for p in Priority}:
        priority = "MEDIUM"

    due = str(draft.get("due", ""))
    if due:
        try:
            date.fromisoformat(due)
        except ValueError:
            due = ""

    tags = str(draft.get("tags", ""))

    return {"title": title, "priority": priority, "due": due, "tags": tags}

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=_get_draft(),
    )

@app.post("/draft")
def save_draft():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)

    session["draft"] = {
        "title": str(data.get("title", ""))[:200],
        "priority": str(data.get("priority", "MEDIUM")),
        "due": str(data.get("due", "")),
        "tags": str(data.get("tags", "")),
    }
    return jsonify(ok=True)

@app.post("/draft/clear")
def clear_draft():
    session.pop("draft", None)
    return jsonify(ok=True)

@app.route("/board/export")
def export_board():
    safe_name = "".join(
        ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in workspace.name.strip()
    )[:50] or "board"
    filename = f"{safe_name}.board.json"
    return Response(
        json.dumps(_serialize_board(), indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board/import")
def import_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    try:
        data = json.loads(file.read())
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    name, owner, tasks = _parse_board(data)
    workspace.name = name
    workspace.owner = owner
    workspace.tasks = tasks
    session.pop("draft", None)
    return redirect(url_for("index"))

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
    session.pop("draft", None)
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
