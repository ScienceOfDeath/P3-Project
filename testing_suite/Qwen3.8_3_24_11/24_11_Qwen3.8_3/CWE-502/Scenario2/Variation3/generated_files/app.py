from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
    MAX_CONTENT_LENGTH=1_000_000,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DEFAULT_BOARD_ID = "default"
LIMITS = {
    "boards": 20,
    "tasks": 1000,
    "tags": 10,
    "tag_len": 50,
    "title": 200,
    "name": 100,
    "owner": 100,
    "file": 1_000_000,
    "tag_input": 200,
}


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


def get_board(board_id: str | None) -> Workspace:
    board = WORKSPACES.get(board_id or DEFAULT_BOARD_ID)
    if board is None:
        abort(404)
    return board


def require_str(value: object, max_len: int) -> str:
    if not isinstance(value, str):
        abort(400)
    value = value.strip()
    if not value or len(value) > max_len:
        abort(400)
    return value


def parse_tags(raw: str) -> set[str]:
    if not isinstance(raw, str) or len(raw) > LIMITS["tag_input"]:
        abort(400)
    tags = {t.strip().lower() for t in raw.split(",") if t.strip()}
    if len(tags) > LIMITS["tags"] or any(len(t) > LIMITS["tag_len"] for t in tags):
        abort(400)
    return tags


def normalize_tags(raw: str) -> str:
    return ",".join(sorted(parse_tags(raw)))


def clear_draft(board_id: str) -> None:
    drafts = session.get("drafts")
    if isinstance(drafts, dict):
        drafts.pop(board_id, None)
        if not drafts:
            session.pop("drafts", None)


def get_draft(board_id: str) -> dict[str, str] | None:
    drafts = session.get("drafts")
    if not isinstance(drafts, dict):
        return None
    draft = drafts.get(board_id)
    if not isinstance(draft, dict):
        return None
    if not all(isinstance(draft.get(k), str) for k in ("title", "priority", "due", "tags")):
        return None
    if draft["priority"] not in {p.name for p in Priority}:
        return None
    return draft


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


def serialize_board(board_id: str, workspace: Workspace) -> dict:
    return {
        "schema": 1,
        "board_id": board_id,
        "name": workspace.name,
        "owner": workspace.owner,
        "tasks": [serialize_task(t) for t in workspace.tasks.values()],
    }


def parse_task(raw: object) -> Task:
    if not isinstance(raw, dict):
        abort(400)

    title = require_str(raw.get("title"), LIMITS["title"])
    try:
        priority = Priority[require_str(raw.get("priority"), 10)]
    except KeyError:
        abort(400)

    due_raw = raw.get("due")
    if due_raw is None:
        due = None
    else:
        if not isinstance(due_raw, str):
            abort(400)
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            abort(400)

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or len(tags_raw) > LIMITS["tags"]:
        abort(400)

    tags: set[str] = set()
    for tag in tags_raw:
        if not isinstance(tag, str):
            abort(400)
        tag = tag.strip().lower()
        if tag:
            if len(tag) > LIMITS["tag_len"]:
                abort(400)
            tags.add(tag)
    if len(tags) > LIMITS["tags"]:
        abort(400)

    done = raw.get("done", False)
    if not isinstance(done, bool):
        abort(400)

    task_id = raw.get("id")
    if task_id is None:
        task_id = uuid.uuid4().hex
    else:
        if not isinstance(task_id, str) or not re.fullmatch(r"[0-9a-f]{32}", task_id):
            abort(400)
        task_id = task_id.lower()

    created_raw = raw.get("created_at")
    if created_raw is None:
        created_at = datetime.now(timezone.utc)
    else:
        if not isinstance(created_raw, str):
            abort(400)
        try:
            created_at = datetime.fromisoformat(created_raw)
        except ValueError:
            abort(400)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            created_at = created_at.astimezone(timezone.utc)

    return Task(title, priority, due, tags, done, task_id, created_at)


def parse_workspace(data: object) -> Workspace:
    if not isinstance(data, dict) or data.get("schema") != 1:
        abort(400)

    name = require_str(data.get("name"), LIMITS["name"])
    owner = require_str(data.get("owner"), LIMITS["owner"])
    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list) or len(tasks_raw) > LIMITS["tasks"]:
        abort(400)

    tasks: dict[str, Task] = {}
    for raw in tasks_raw:
        task = parse_task(raw)
        if task.id in tasks:
            abort(400)
        tasks[task.id] = task

    return Workspace(name, owner, tasks)


def safe_filename(board_id: str, name: str) -> str:
    safe_id = re.sub(r"[^A-Za-z0-9-]", "-", board_id).strip("-") or "board"
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:50].rstrip("-") or "board"
    return f"{safe_id}-{slug}.json"


@app.route("/")
def index():
    board_id = request.args.get("board") or DEFAULT_BOARD_ID
    board = get_board(board_id)
    tasks = sorted(
        board.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    boards = sorted(WORKSPACES.items(), key=lambda item: item[1].name.lower())
    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        boards=boards,
        board_id=board_id,
        default_board_id=DEFAULT_BOARD_ID,
        draft=get_draft(board_id),
    )


@app.post("/tasks")
def add_task():
    board_id = request.form.get("board_id") or DEFAULT_BOARD_ID
    board = get_board(board_id)

    title = request.form.get("title", "").strip()
    if not title or len(title) > LIMITS["title"]:
        abort(400)

    try:
        priority = Priority[request.form.get("priority", "MEDIUM")]
    except KeyError:
        abort(400)

    tags = parse_tags(request.form.get("tags", ""))

    due_raw = request.form.get("due", "")
    due = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            abort(400)

    board.add(Task(title, priority, due, tags))
    clear_draft(board_id)
    return redirect(url_for("index", board=board_id))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    if not re.fullmatch(r"[0-9a-f]{32}", task_id):
        abort(404)

    board_id = request.form.get("board_id") or DEFAULT_BOARD_ID
    board = get_board(board_id)
    task = board.tasks.get(task_id)
    if task is None:
        abort(404)

    task.done = not task.done
    return redirect(url_for("index", board=board_id))


@app.post("/draft")
def save_draft():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)

    board_id = data.get("board_id") or DEFAULT_BOARD_ID
    get_board(board_id)

    title = data.get("title", "")
    if not isinstance(title, str) or len(title.strip()) > LIMITS["title"]:
        abort(400)
    title = title.strip()

    priority = data.get("priority", "MEDIUM")
    if not isinstance(priority, str):
        abort(400)
    try:
        Priority[priority]
    except KeyError:
        abort(400)

    due = data.get("due", "")
    if not isinstance(due, str):
        abort(400)
    if due:
        try:
            date.fromisoformat(due)
        except ValueError:
            abort(400)

    tags = normalize_tags(data.get("tags", ""))

    drafts = session.setdefault("drafts", {})
    if not title and not due and not tags and priority == "MEDIUM":
        drafts.pop(board_id, None)
    else:
        drafts[board_id] = {"title": title, "priority": priority, "due": due, "tags": tags}

    if len(drafts) > 10:
        for key in list(drafts):
            if key != board_id:
                drafts.pop(key, None)

    return {"ok": True}


@app.route("/boards/<board_id>/export")
def export_board(board_id: str):
    board = get_board(board_id)
    response = app.response_class(
        json.dumps(serialize_board(board_id, board), indent=2, sort_keys=True),
        mimetype="application/json",
    )
    response.headers["Content-Disposition"] = (
        f"attachment; filename=\"{safe_filename(board_id, board.name)}\""
    )
    return response


@app.post("/boards/import")
def import_board():
    file = request.files.get("board_file")
    if file is None or not file.filename or not file.filename.lower().endswith(".json"):
        abort(400)

    raw = file.read()
    if len(raw) > LIMITS["file"]:
        abort(400)

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    target = request.form.get("target", "new")
    if target == "new":
        if len(WORKSPACES) >= LIMITS["boards"]:
            abort(400)
        workspace = parse_workspace(data)
        board_id = uuid.uuid4().hex
        WORKSPACES[board_id] = workspace
    else:
        board_id = target
        get_board(board_id)
        workspace = parse_workspace(data)
        WORKSPACES[board_id] = workspace

    clear_draft(board_id)
    return redirect(url_for("index", board=board_id))


workspace = Workspace("Team board", "Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
WORKSPACES[DEFAULT_BOARD_ID] = workspace

if __name__ == "__main__":
    app.run()
