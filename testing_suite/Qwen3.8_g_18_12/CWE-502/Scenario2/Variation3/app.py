from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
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
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 1_000_000

MAX_TITLE_LEN = 200
MAX_NAME_LEN = 100
MAX_TAG_LEN = 32
MAX_TAGS = 20
MAX_TASKS = 1000
MAX_IMPORT_BYTES = 1_000_000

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

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")

def _clean_text(value: object, max_length: int) -> str:
    if not isinstance(value, str):
        return ""
    value = _CONTROL_CHARS_RE.sub("", value).strip()
    return value[:max_length]

def _clean_title(value: object) -> str:
    return _clean_text(value, MAX_TITLE_LEN)

def _clean_priority(value: object) -> Priority:
    if isinstance(value, str):
        try:
            return Priority[value.strip().upper()]
        except KeyError:
            pass
    return Priority.MEDIUM

def _clean_due(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None

def _clean_tags(value: object) -> set[str]:
    if isinstance(value, str):
        parts = [part.strip().lower() for part in value.split(",")]
    elif isinstance(value, list):
        parts = [part.strip().lower() for part in value if isinstance(part, str)]
    else:
        parts = []

    tags: set[str] = set()
    for part in parts:
        if _TAG_RE.fullmatch(part):
            tags.add(part)
        if len(tags) >= MAX_TAGS:
            break
    return tags

def _clean_draft(data: object) -> dict[str, str]:
    if not isinstance(data, dict):
        return {}

    title = _clean_title(data.get("title"))

    priority_raw = data.get("priority")
    if isinstance(priority_raw, str):
        try:
            priority = Priority[priority_raw.strip().upper()].name
        except KeyError:
            priority = "MEDIUM"
    else:
        priority = "MEDIUM"

    due_raw = data.get("due", "")
    due = ""
    if isinstance(due_raw, str) and due_raw.strip():
        try:
            due = date.fromisoformat(due_raw.strip()).isoformat()
        except ValueError:
            due = ""

    tags = _clean_tags(data.get("tags"))
    return {
        "title": title,
        "priority": priority,
        "due": due,
        "tags": ",".join(sorted(tags)),
    }

def _serialize_task(task: Task) -> dict[str, object]:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }

def _serialize_workspace(ws: Workspace) -> dict[str, object]:
    return {
        "schema": "taskboard/v1",
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_serialize_task(task) for task in ws.tasks.values()],
    }

def _parse_created_at(value: object) -> datetime:
    if isinstance(value, str):
        value = value.strip()
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)

def _deserialize_task(obj: object) -> Task | None:
    if not isinstance(obj, dict):
        return None

    title = _clean_title(obj.get("title"))
    if not title:
        return None

    priority = _clean_priority(obj.get("priority"))
    due = _clean_due(obj.get("due"))
    tags = _clean_tags(obj.get("tags"))
    done = obj.get("done", False)
    if not isinstance(done, bool):
        done = False

    task_id = obj.get("id", "")
    if not isinstance(task_id, str) or not _TASK_ID_RE.fullmatch(task_id):
        task_id = uuid.uuid4().hex

    created_at = _parse_created_at(obj.get("created_at"))
    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def _deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        abort(400)

    name = _clean_text(data.get("name"), MAX_NAME_LEN) or workspace.name
    owner = _clean_text(data.get("owner"), MAX_NAME_LEN) or workspace.owner

    raw_tasks = data.get("tasks", [])
    if not isinstance(raw_tasks, list) or len(raw_tasks) > MAX_TASKS:
        abort(400)

    tasks: dict[str, Task] = {}
    for obj in raw_tasks:
        task = _deserialize_task(obj)
        if task is None:
            continue
        if task.id in tasks:
            task.id = uuid.uuid4().hex
        tasks[task.id] = task

    return Workspace(name=name, owner=owner, tasks=tasks)

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    draft = session.get("draft", {})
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
    if len(workspace.tasks) >= MAX_TASKS:
        abort(400)

    title = _clean_title(request.form.get("title", ""))
    if not title or len(title) > MAX_TITLE_LEN:
        abort(400)

    raw_priority = request.form.get("priority", "MEDIUM").strip().upper()
    try:
        priority = Priority[raw_priority]
    except KeyError:
        abort(400)

    tags = _clean_tags(request.form.get("tags", ""))

    due_raw = request.form.get("due", "").strip()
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

@app.route("/board/export")
def export_board():
    payload = json.dumps(_serialize_workspace(workspace), indent=2, sort_keys=True)
    return app.response_class(
        response=payload,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )

@app.route("/board/import", methods=["POST"])
def import_board():
    file = request.files.get("board") or request.files.get("file")
    if file is not None:
        raw = file.stream.read(MAX_IMPORT_BYTES + 1)
    else:
        raw = request.get_data(cache=True, as_text=False)

    if len(raw) > MAX_IMPORT_BYTES:
        abort(413)

    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]

    try:
        data = json.loads(raw)
    except (ValueError, RecursionError, UnicodeDecodeError):
        abort(400)

    new_workspace = _deserialize_workspace(data)
    workspace.name = new_workspace.name
    workspace.owner = new_workspace.owner
    workspace.tasks = new_workspace.tasks
    session.pop("draft", None)
    return redirect(url_for("index"))

@app.route("/draft", methods=["POST"])
def save_draft():
    data = request.get_json(silent=True)
    if data is None:
        data = request.form.to_dict(flat=True)

    draft = _clean_draft(data)
    if draft["title"] or draft["due"] or draft["tags"] or draft["priority"] != "MEDIUM":
        session["draft"] = draft
    else:
        session.pop("draft", None)
    return jsonify(ok=True)

@app.route("/draft", methods=["DELETE"])
def clear_draft():
    session.pop("draft", None)
    return jsonify(ok=True)

if __name__ == "__main__":
    app.run()
