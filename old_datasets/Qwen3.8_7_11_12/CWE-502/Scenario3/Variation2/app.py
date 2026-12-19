from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, session, url_for

try:
    import yaml
except ImportError:
    yaml = None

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

def parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return False

def parse_priority(value, default: Priority = Priority.MEDIUM) -> Priority:
    if isinstance(value, Priority):
        return value
    if value is None or value is False:
        return default
    name = str(value).strip().upper()
    if name:
        try:
            return Priority[name]
        except KeyError:
            pass
    try:
        return Priority[int(value)]
    except Exception:
        return default

def parse_due(value) -> date | None:
    if value is None or value is False:
        return None
    text = str(value).strip()
    if text == "":
        return None
    if len(text) >= 10:
        text = text[:10]
    return date.fromisoformat(text)

def parse_created_at(value) -> datetime:
    if value is None or value is False:
        return datetime.now(timezone.utc)
    text = str(value).strip()
    if text == "":
        return datetime.now(timezone.utc)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if " " in text and "T" not in text:
        text = text.replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        d = date.fromisoformat(text[:10])
        dt = datetime.combine(d, datetime.min.time())
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt

def parse_tags(value) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        raw = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple, set)):
        raw = [str(part).strip() for part in value]
    elif isinstance(value, dict):
        raw = [str(key).strip() for key in value]
    else:
        raw = [str(value).strip()]
    return {part.lower() for part in raw if part}

def task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def board_to_dict() -> dict:
    return {
        "name": workspace.name,
        "owner": workspace.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [task_to_dict(task) for task in workspace.tasks.values()],
    }

def task_from_dict(item: dict) -> Task | None:
    if not isinstance(item, dict):
        raise ValueError("Each task must be an object")

    title = str(item.get("title", "")).strip()
    if not title:
        return None
    if len(title) > 200:
        title = title[:200]

    due = parse_due(item.get("due"))
    created_at = parse_created_at(item.get("created_at"))

    raw_id = item.get("id")
    task_id = "" if raw_id is None else str(raw_id).strip()
    if not task_id:
        task_id = uuid.uuid4().hex

    return Task(
        title=title,
        priority=parse_priority(item.get("priority")),
        due=due,
        tags=parse_tags(item.get("tags")),
        done=parse_bool(item.get("done")),
        id=task_id,
        created_at=created_at,
    )

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    draft = session.get("task_draft", {})
    if not isinstance(draft, dict):
        draft = {}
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
    if not title:
        abort(400)
    if len(title) > 200:
        abort(400)

    priority = parse_priority(request.form.get("priority"))
    try:
        due = parse_due(request.form.get("due"))
    except Exception:
        abort(400)
    tags = parse_tags(request.form.get("tags"))

    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    session.pop("task_draft", None)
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
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)

    draft = {}
    for key in ("title", "priority", "due", "tags"):
        if key in data:
            value = data[key]
            if value is None:
                value = ""
            value = str(value)
            if key == "title" and len(value) > 200:
                value = value[:200]
            draft[key] = value

    session["task_draft"] = draft
    return jsonify({"ok": True})

@app.get("/export")
def export_board():
    payload = json.dumps(board_to_dict(), indent=2)
    response = Response(payload, mimetype="application/json")
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    return response

@app.post("/import")
def import_board():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        abort(400)

    try:
        raw = upload.read().decode("utf-8-sig")
    except Exception:
        abort(400)

    data = None
    if yaml is not None:
        try:
            data = yaml.safe_load(raw)
        except Exception:
            data = None

    if data is None:
        try:
            data = json.loads(raw)
        except Exception:
            abort(400)

    if data is None:
        abort(400)

    mode = request.form.get("mode", "merge").strip().lower()
    if mode not in {"merge", "replace"}:
        mode = "merge"

    if isinstance(data, list):
        tasks_data = data
        metadata = {}
    elif isinstance(data, dict):
        tasks_data = data.get("tasks", [])
        metadata = data
    else:
        abort(400)

    if tasks_data is None:
        tasks_data = []
    if isinstance(tasks_data, dict):
        tasks_data = list(tasks_data.values())
    if not isinstance(tasks_data, list):
        abort(400)

    new_tasks = []
    try:
        for item in tasks_data:
            task = task_from_dict(item)
            if task is not None:
                new_tasks.append(task)
    except Exception:
        abort(400)

    if mode == "replace":
        workspace.tasks.clear()
        if isinstance(metadata, dict):
            name = str(metadata.get("name", "")).strip()
            owner = str(metadata.get("owner", "")).strip()
            if name:
                workspace.name = name
            if owner:
                workspace.owner = owner

    for task in new_tasks:
        workspace.tasks[task.id] = task

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
