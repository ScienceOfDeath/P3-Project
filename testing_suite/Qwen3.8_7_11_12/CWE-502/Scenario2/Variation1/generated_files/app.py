from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    abort,
    errorhandler,
    flash,
    redirect,
    render_template,
    request,
    session,
    send_file,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2_000_000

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

WORKSPACES: dict[str, Workspace] = {}
DEFAULT_BOARD_ID = "team-board"

def _new_board(name: str, owner: str) -> str:
    board_id = uuid.uuid4().hex
    WORKSPACES[board_id] = Workspace(name=name, owner=owner)
    return board_id

def _default_board_id() -> str:
    if DEFAULT_BOARD_ID in WORKSPACES:
        return DEFAULT_BOARD_ID
    return next(iter(WORKSPACES))

def _current_board_id() -> str:
    board_id = session.get("board_id") or request.args.get("board") or _default_board_id()
    if board_id not in WORKSPACES:
        board_id = _default_board_id()
    return board_id

def _get_workspace(board_id: str | None = None) -> Workspace:
    bid = board_id or _current_board_id()
    workspace = WORKSPACES.get(bid)
    if workspace is None:
        abort(404)
    return workspace

def _slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").lower()
    return value or "board"

def _parse_datetime(value: object) -> datetime | None:
    if not value:
        return None
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

def _workspace_to_dict(workspace: Workspace) -> dict:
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

def _dict_to_task(item: object) -> Task | None:
    if not isinstance(item, dict):
        return None

    title = item.get("title")
    if not isinstance(title, str):
        return None
    title = title.strip()
    if not title or len(title) > 200:
        return None

    priority_raw = item.get("priority", Priority.MEDIUM.name)
    try:
        if isinstance(priority_raw, int):
            priority = Priority(priority_raw)
        else:
            priority = Priority[str(priority_raw).upper()]
    except (KeyError, ValueError):
        priority = Priority.MEDIUM

    due_raw = item.get("due")
    due = None
    if due_raw:
        try:
            due = date.fromisoformat(str(due_raw))
        except ValueError:
            due = None

    tags_raw = item.get("tags", [])
    if isinstance(tags_raw, str):
        tags = {tag.strip().lower() for tag in tags_raw.split(",") if tag.strip()}
    elif isinstance(tags_raw, list):
        tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}
    else:
        tags = set()

    done = bool(item.get("done", False))

    task_id = item.get("id")
    if task_id is None or not str(task_id).strip():
        task_id = uuid.uuid4().hex
    else:
        task_id = str(task_id).strip()

    created_at = _parse_datetime(item.get("created_at")) or datetime.now(timezone.utc)

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

initial_workspace = Workspace(name="Team board", owner="Alice")
initial_workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
initial_workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
initial_workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
WORKSPACES[DEFAULT_BOARD_ID] = initial_workspace
workspace = initial_workspace

@app.errorhandler(413)
def request_entity_too_large(error):
    flash("Board file is too large.", "error")
    return redirect(url_for("index"))

@app.route("/")
def index():
    board_id = _current_board_id()
    if request.args.get("board"):
        session["board_id"] = board_id
    workspace = WORKSPACES[board_id]
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        board_id=board_id,
        boards=WORKSPACES,
    )

@app.route("/boards")
def boards():
    return render_template(
        "boards.html",
        boards=WORKSPACES,
        current_board_id=_current_board_id(),
    )

@app.post("/boards")
def create_board():
    name = request.form.get("name", "").strip() or "Untitled board"
    owner = request.form.get("owner", "").strip() or "Unknown"
    board_id = _new_board(name, owner)
    session["board_id"] = board_id
    flash(f"Created board “{name}”.", "success")
    return redirect(url_for("index"))

@app.post("/boards/<board_id>/select")
def select_board(board_id: str):
    if board_id not in WORKSPACES:
        abort(404)
    session["board_id"] = board_id
    return redirect(url_for("index"))

@app.post("/tasks")
def add_task():
    workspace = _get_workspace()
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
    return redirect(url_for("index", added=1))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    workspace = _get_workspace()
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.route("/download")
def download_board():
    workspace = _get_workspace(request.args.get("board"))
    payload = json.dumps(_workspace_to_dict(workspace), indent=2).encode("utf-8")
    return send_file(
        io.BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{_slugify(workspace.name)}.board.json",
    )

@app.post("/upload")
def upload_board():
    file = request.files.get("board_file") or request.files.get("file")
    if file is None or not file.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        data = json.loads(file.read().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Board file must be valid JSON.", "error")
        return redirect(url_for("index"))

    if not isinstance(data, dict):
        flash("Board file must contain a JSON object.", "error")
        return redirect(url_for("index"))

    tasks_raw = data.get("tasks", [])
    if not isinstance(tasks_raw, list):
        flash("Board file “tasks” must be a list.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "replace")
    board_id = request.form.get("board_id") or _current_board_id()
    workspace = WORKSPACES.get(board_id)
    if workspace is None:
        flash("Unknown board.", "error")
        return redirect(url_for("index"))

    if mode == "replace":
        name = data.get("name")
        owner = data.get("owner")
        if isinstance(name, str) and name.strip():
            workspace.name = name.strip()
        if isinstance(owner, str) and owner.strip():
            workspace.owner = owner.strip()
        workspace.tasks.clear()

    imported = 0
    for item in tasks_raw:
        task = _dict_to_task(item)
        if task is not None:
            workspace.tasks[task.id] = task
            imported += 1

    session["board_id"] = board_id
    flash(f"Imported {imported} task(s) into “{workspace.name}”.", "success")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
