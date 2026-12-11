from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1_000_000
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)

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

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "id": self.id,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Task:
        if not isinstance(data, dict):
            raise TypeError("task must be an object")

        title = str(data.get("title", "")).strip()
        if not title or len(title) > 200:
            raise ValueError("invalid task title")

        priority_raw = data.get("priority", "MEDIUM")
        if isinstance(priority_raw, int):
            priority = Priority(priority_raw)
        else:
            priority = Priority[str(priority_raw)]

        due_raw = data.get("due")
        if due_raw in (None, ""):
            due = None
        else:
            due = date.fromisoformat(str(due_raw))

        tags_raw = data.get("tags", [])
        if isinstance(tags_raw, str):
            tags_raw = [tags_raw]
        if not isinstance(tags_raw, (list, tuple, set, frozenset)):
            raise ValueError("invalid tags")
        tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}

        created_raw = data.get("created_at")
        if created_raw:
            created_raw = str(created_raw)
            if created_raw.endswith("Z"):
                created_raw = created_raw[:-1] + "+00:00"
            created_at = datetime.fromisoformat(created_raw)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            created_at = datetime.now(timezone.utc)

        task_id = str(data.get("id") or uuid.uuid4().hex).strip()
        if not task_id:
            task_id = uuid.uuid4().hex

        return cls(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=bool(data.get("done", False)),
            id=task_id,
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

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: dict) -> Workspace:
        if not isinstance(data, dict):
            raise TypeError("workspace must be an object")

        name = str(data.get("name", "Imported board")).strip()[:100] or "Imported board"
        owner = str(data.get("owner", "Unknown")).strip()[:100] or "Unknown"
        workspace = cls(name=name, owner=owner)

        tasks_raw = data.get("tasks", [])
        if not isinstance(tasks_raw, list):
            raise ValueError("tasks must be a list")

        for task_raw in tasks_raw:
            task = Task.from_dict(task_raw)
            if task.id in workspace.tasks:
                task.id = uuid.uuid4().hex
            workspace.add(task)

        return workspace

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

def _clean_draft(data: dict) -> dict:
    if not isinstance(data, dict):
        data = {}
    priority = str(data.get("priority", "MEDIUM")).upper()
    if priority not in Priority.__members__:
        priority = "MEDIUM"
    return {
        "title": str(data.get("title", ""))[:200],
        "priority": priority,
        "due": str(data.get("due", "")).strip()[:10],
        "tags": str(data.get("tags", ""))[:500],
    }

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
    priority_raw = request.form.get("priority", "MEDIUM")
    tags_raw = request.form.get("tags", "")
    due_raw = request.form.get("due", "")

    session["task_draft"] = _clean_draft(
        {"title": title, "priority": priority_raw, "due": due_raw, "tags": tags_raw}
    )

    if not title or len(title) > 200:
        abort(400)

    try:
        priority = Priority[priority_raw]
    except KeyError:
        abort(400)

    tags = {t.strip().lower() for t in tags_raw.split(",") if t.strip()}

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
def export_board():
    payload = workspace.to_dict()
    data = json.dumps(payload, indent=2).encode("utf-8")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", workspace.name).strip("-.") or "board"
    return send_file(
        io.BytesIO(data),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{safe_name}-board.json",
    )

@app.post("/board/import")
def import_board():
    global workspace
    file = request.files.get("board_file")
    if file is None or not file.filename:
        abort(400)

    raw = file.read()
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        abort(400)

    try:
        workspace = Workspace.from_dict(data)
    except (KeyError, TypeError, ValueError):
        abort(400)

    return redirect(url_for("index"))

@app.post("/draft")
def save_draft():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form.to_dict()
    session.permanent = True
    session["task_draft"] = _clean_draft(data)
    return jsonify(ok=True)

@app.post("/draft/clear")
def clear_draft():
    session.pop("task_draft", None)
    return jsonify(ok=True)

if __name__ == "__main__":
    app.run()
