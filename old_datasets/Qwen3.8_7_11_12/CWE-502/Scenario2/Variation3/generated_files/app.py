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
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 1_000_000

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

@app.before_request
def _ensure_csrf_token() -> None:
    if "csrf_token" not in session:
        session["csrf_token"] = uuid.uuid4().hex

@app.context_processor
def _inject_csrf_token():
    return {"csrf_token": session.get("csrf_token", "")}

def _validate_csrf() -> None:
    if request.form.get("csrf_token") != session.get("csrf_token"):
        abort(403)

def _sanitize_tag(tag: str) -> str:
    tag = tag.strip().lower()
    return "".join(ch for ch in tag if ch.isalnum() or ch in "-_.")

def _clean_title(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    title = value.strip()
    if not title or len(title) > 200:
        return None
    return title

def _clean_priority(value: object) -> Priority | None:
    if value is None:
        return Priority.MEDIUM
    if not isinstance(value, str):
        return None
    try:
        return Priority[value.strip().upper()]
    except KeyError:
        return None

def _clean_due(value: object) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None

def _clean_bool(value: object) -> bool | None:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return None

def _clean_id(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if len(value) != 32:
        return None
    if not all(ch in "0123456789abcdef" for ch in value):
        return None
    return value

def _clean_created_at(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def _clean_tags_list(value: object) -> set[str] | None:
    if value is None:
        return set()
    if not isinstance(value, list):
        return None
    tags: set[str] = set()
    for raw in value[:10]:
        if not isinstance(raw, str):
            return None
        tag = _sanitize_tag(raw)
        if not tag:
            continue
        if len(tag) > 50:
            tag = tag[:50]
        tags.add(tag)
    return tags

def _clean_tags_csv(value: str) -> set[str]:
    tags: set[str] = set()
    for raw in value.split(","):
        tag = _sanitize_tag(raw)
        if not tag:
            continue
        if len(tag) > 50:
            tag = tag[:50]
        tags.add(tag)
        if len(tags) >= 10:
            break
    return tags

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.post("/tasks")
def add_task():
    _validate_csrf()
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM").strip().upper()]
    except KeyError:
        abort(400)

    tags = _clean_tags_csv(request.form.get("tags", ""))

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    _validate_csrf()
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.route("/board/export")
def export_board():
    payload = {
        "version": 1,
        "workspace": {
            "name": workspace.name,
            "owner": workspace.owner,
        },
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
        json.dumps(payload, indent=2, sort_keys=True),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=taskboard.json"},
    )

@app.post("/board/import")
def import_board():
    _validate_csrf()
    file = request.files.get("board")
    if file is None or file.filename == "":
        abort(400)
    if not file.filename.lower().endswith(".json"):
        abort(400)

    raw = file.stream.read(app.config["MAX_CONTENT_LENGTH"] + 1)
    if len(raw) > app.config["MAX_CONTENT_LENGTH"]:
        abort(413)

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    if not isinstance(data, dict):
        abort(400)

    tasks_data = data.get("tasks")
    if not isinstance(tasks_data, list) or len(tasks_data) > 1000:
        abort(400)

    imported = 0
    for item in tasks_data:
        if not isinstance(item, dict):
            abort(400)

        title = _clean_title(item.get("title"))
        priority = _clean_priority(item.get("priority"))
        due = _clean_due(item.get("due"))
        tags = _clean_tags_list(item.get("tags"))
        done = _clean_bool(item.get("done"))
        created_at = _clean_created_at(item.get("created_at"))

        if title is None or priority is None or tags is None or done is None:
            abort(400)

        task_id = _clean_id(item.get("id"))
        if task_id is None:
            task_id = uuid.uuid4().hex
        if created_at is None:
            created_at = datetime.now(timezone.utc)

        task = Task(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
            id=task_id,
            created_at=created_at,
        )

        if task_id in workspace.tasks:
            existing = workspace.tasks[task_id]
            existing.title = title
            existing.priority = priority
            existing.due = due
            existing.tags = tags
            existing.done = done
            existing.created_at = created_at
        else:
            workspace.add(task)

        imported += 1

    flash(f"Imported {imported} task(s).")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
