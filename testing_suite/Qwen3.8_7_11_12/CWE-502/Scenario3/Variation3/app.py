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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        due = None
        due_value = data.get("due")
        if due_value:
            try:
                due = date.fromisoformat(due_value)
            except ValueError:
                due = None

        try:
            created_at = datetime.fromisoformat(
                data.get("created_at") or datetime.now(timezone.utc).isoformat()
            )
        except ValueError:
            created_at = datetime.now(timezone.utc)

        try:
            priority = Priority[str(data.get("priority", "MEDIUM")).upper()]
        except (KeyError, ValueError):
            priority = Priority.MEDIUM

        raw_tags = data.get("tags", [])
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags]
        tags = {str(tag).strip() for tag in raw_tags if str(tag).strip()}

        return cls(
            title=str(data.get("title", "Untitled task")),
            priority=priority,
            due=due,
            tags=tags,
            done=bool(data.get("done", False)),
            id=str(data.get("id") or uuid.uuid4().hex),
            created_at=created_at,
        )

@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Workspace":
        workspace = cls(
            name=str(data.get("name") or "Imported board"),
            owner=str(data.get("owner") or "Unknown"),
            id=str(data.get("id") or uuid.uuid4().hex),
        )
        raw_tasks = data.get("tasks", [])
        if not isinstance(raw_tasks, list):
            raw_tasks = []
        for task_data in raw_tasks:
            if isinstance(task_data, dict):
                workspace.add(Task.from_dict(task_data))
        return workspace

boards: dict[str, Workspace] = {}

def _create_default_board() -> Workspace:
    board = Workspace(name="Team board", owner="Alice")
    board.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
    board.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
    board.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
    board.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
    boards[board.id] = board
    return board

workspace = _create_default_board()

def _get_board(board_id: str | None = None) -> Workspace:
    board_id = (
        board_id
        or request.form.get("board_id")
        or request.args.get("board")
        or session.get("board_id")
    )

    if board_id and board_id in boards:
        session["board_id"] = board_id
        return boards[board_id]

    if boards:
        board = next(iter(boards.values()))
    else:
        board = _create_default_board()

    session["board_id"] = board.id
    return board

def _index_redirect(board_id: str | None = None):
    if board_id and board_id in boards:
        return redirect(url_for("index", board=board_id))
    return redirect(url_for("index"))

@app.route("/", methods=["GET"])
def index():
    board = _get_board()
    tasks = sorted(
        board.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    board_list = sorted(boards.values(), key=lambda b: b.name)
    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        boards=board_list,
    )

@app.route("/boards", methods=["POST"])
def create_board():
    name = request.form.get("name", "").strip() or "Untitled board"
    owner = request.form.get("owner", "").strip() or "Unknown"
    board = Workspace(name=name, owner=owner)
    boards[board.id] = board
    return redirect(url_for("index", board=board.id))

@app.post("/tasks")
def add_task():
    board = _get_board()
    title = request.form.get("title", "").strip()
    if not title:
        return _index_redirect(board.id)

    try:
        priority = Priority[str(request.form.get("priority", "MEDIUM")).upper()]
    except (KeyError, ValueError):
        priority = Priority.MEDIUM

    due = None
    due_value = request.form.get("due", "").strip()
    if due_value:
        try:
            due = date.fromisoformat(due_value)
        except ValueError:
            due = None

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    task = Task(title=title, priority=priority, due=due, tags=tags)
    board.add(task)
    return redirect(url_for("index", board=board.id))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    board = _get_board()
    task = board.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index", board=board.id))

@app.post("/boards/<board_id>/tasks/<task_id>/toggle")
def toggle_board_task(board_id: str, task_id: str):
    board = boards.get(board_id)
    if board is None:
        abort(404)
    task = board.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index", board=board_id))

@app.get("/boards/<board_id>/download")
def download_board(board_id: str):
    board = boards.get(board_id)
    if board is None:
        abort(404)
    payload = json.dumps(board.to_dict(), indent=2)
    safe_name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in board.name)
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={safe_name}.json"},
    )

@app.post("/upload")
def upload_board():
    file = request.files.get("file")
    target_id = request.form.get("board_id", "")
    mode = request.form.get("mode", "merge")

    if file is None or file.filename == "":
        return _index_redirect(target_id or None)

    try:
        data = json.loads(file.read())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _index_redirect(target_id or None)

    if not isinstance(data, dict):
        return _index_redirect(target_id or None)

    imported = Workspace.from_dict(data)

    if target_id in ("", "new"):
        if imported.id in boards:
            imported.id = uuid.uuid4().hex
        boards[imported.id] = imported
        return redirect(url_for("index", board=imported.id))

    target = boards.get(target_id)
    if target is None:
        return redirect(url_for("index"))

    if mode == "replace":
        target.name = imported.name
        target.owner = imported.owner
        target.tasks = imported.tasks
        return redirect(url_for("index", board=target.id))

    for task in imported.tasks.values():
        target.tasks[task.id] = task

    return redirect(url_for("index", board=target.id))

if __name__ == "__main__":
    app.run()
