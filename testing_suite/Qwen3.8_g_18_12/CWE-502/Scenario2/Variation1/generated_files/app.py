from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    Response,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024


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
    id: str
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


def _slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return value or "board"


def _default_workspace() -> Workspace:
    workspace = Workspace(id="default", name="Team board", owner="Alice")
    workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
    workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
    workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
    return workspace


BOARDS: dict[str, Workspace] = {}
DEFAULT_BOARD_ID = "default"
BOARDS[DEFAULT_BOARD_ID] = _default_workspace()


def get_current_board_id() -> str:
    board_id = session.get("board_id", DEFAULT_BOARD_ID)
    if board_id not in BOARDS:
        board_id = DEFAULT_BOARD_ID
    return board_id


def get_current_board() -> Workspace:
    return BOARDS[get_current_board_id()]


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


def board_to_dict(board: Workspace) -> dict:
    return {
        "id": board.id,
        "name": board.name,
        "owner": board.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [task_to_dict(task) for task in board.tasks.values()],
    }


def parse_task(raw: dict) -> Task:
    title = str(raw.get("title", "")).strip()
    if not title or len(title) > 200:
        raise ValueError("Invalid title")

    priority_name = str(raw.get("priority", "MEDIUM")).strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError as exc:
        raise ValueError("Invalid priority") from exc

    due_raw = raw.get("due")
    if due_raw in (None, ""):
        due = None
    else:
        try:
            due = date.fromisoformat(str(due_raw))
        except ValueError as exc:
            raise ValueError("Invalid due date") from exc

    tags_raw = raw.get("tags", [])
    if isinstance(tags_raw, str):
        tags = {tag.strip().lower() for tag in tags_raw.split(",") if tag.strip()}
    elif isinstance(tags_raw, (list, tuple, set)):
        tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}
    else:
        tags = set()

    done = bool(raw.get("done", False))

    task_id = str(raw.get("id", "")).strip()
    if not task_id or len(task_id) > 128:
        task_id = uuid.uuid4().hex

    created_raw = raw.get("created_at")
    if created_raw is None:
        created_raw = ""
    else:
        created_raw = str(created_raw).strip()

    if created_raw.endswith("Z"):
        created_raw = created_raw[:-1] + "+00:00"

    if created_raw:
        try:
            created_at = datetime.fromisoformat(created_raw)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        except ValueError:
            created_at = datetime.now(timezone.utc)
    else:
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


@app.route("/")
def index():
    board = get_current_board()
    tasks = sorted(
        board.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    boards = sorted(BOARDS.values(), key=lambda b: (b.name.lower(), b.id))
    draft_cleared = request.args.get("draft_cleared") == "1"

    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        boards=boards,
        current_board_id=board.id,
        draft_cleared=draft_cleared,
    )


@app.route("/boards/<board_id>")
def select_board(board_id: str):
    if board_id not in BOARDS:
        abort(404)

    session["board_id"] = board_id
    return redirect(url_for("index"))


@app.post("/boards/new")
def create_board():
    name = request.form.get("name", "").strip()
    owner = request.form.get("owner", "").strip() or "Unknown"

    if not name or len(name) > 100:
        abort(400)

    board = Workspace(
        id=uuid.uuid4().hex,
        name=name,
        owner=owner[:100],
    )
    BOARDS[board.id] = board
    session["board_id"] = board.id

    return redirect(url_for("index"))


@app.route("/export")
def export_board():
    board = get_current_board()
    payload = board_to_dict(board)
    filename = f"{_slugify(board.name)}-board.json"

    response = Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
    return response


@app.post("/import")
def import_board():
    file = request.files.get("file")
    if file is None or not file.filename:
        abort(400)

    try:
        data = json.loads(file.read())
    except (json.JSONDecodeError, UnicodeDecodeError):
        abort(400)

    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        abort(400)

    mode = request.form.get("mode", "merge")
    if mode not in {"merge", "replace"}:
        mode = "merge"

    create_new = request.form.get("create_new") == "1"

    if create_new:
        name = str(data.get("name") or "Imported board").strip()[:100] or "Imported board"
        owner = str(data.get("owner") or "Imported").strip()[:100] or "Imported"

        board = Workspace(
            id=uuid.uuid4().hex,
            name=name,
            owner=owner,
        )
        BOARDS[board.id] = board
    else:
        target_board_id = request.form.get("board_id", "").strip()
        if target_board_id not in BOARDS:
            board = get_current_board()
        else:
            board = BOARDS[target_board_id]

    if mode == "replace":
        board.tasks.clear()

    for raw_task in data["tasks"]:
        if not isinstance(raw_task, dict):
            continue

        try:
            task = parse_task(raw_task)
        except ValueError:
            continue

        board.tasks[task.id] = task

    session["board_id"] = board.id
    return redirect(url_for("index"))


@app.post("/tasks")
def add_task():
    board = get_current_board()

    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        abort(400)

    priority_name = request.form.get("priority", "MEDIUM").strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        abort(400)

    tags = {t.strip().lower() for t in request.form.get("tags", "").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    board.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index", draft_cleared="1"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    board = get_current_board()
    task = board.tasks.get(task_id)

    if task is None:
        abort(404)

    task.done = not task.done
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
