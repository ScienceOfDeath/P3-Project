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


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


def parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    try:
        return Priority[str(value).strip().upper()]
    except (KeyError, ValueError, TypeError):
        return Priority.MEDIUM


def parse_date(value: object) -> date | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        parts = [str(item) for item in value]
    else:
        parts = str(value).split(",")
    tags: set[str] = set()
    for part in parts:
        tag = part.strip().lstrip("#").strip()
        if tag:
            tags.add(tag.lower())
    return tags


def parse_datetime(value: object) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return cleaned or "board"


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
        return cls(
            title=str(data.get("title") or "Untitled task"),
            priority=parse_priority(data.get("priority", "MEDIUM")),
            due=parse_date(data.get("due")),
            tags=parse_tags(data.get("tags")),
            done=bool(data.get("done", False)),
            id=str(data.get("id") or uuid.uuid4().hex),
            created_at=parse_datetime(data.get("created_at")),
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
    def from_dict(cls, data: dict) -> Workspace:
        workspace = cls(
            name=str(data.get("name") or "Imported board"),
            owner=str(data.get("owner") or "unknown"),
        )
        if data.get("id"):
            workspace.id = str(data["id"])
        for item in data.get("tasks") or []:
            if isinstance(item, dict):
                workspace.add(Task.from_dict(item))
        return workspace


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

boards: dict[str, Workspace] = {workspace.id: workspace}
DEFAULT_BOARD_ID = workspace.id


def current_board_id() -> str:
    board_id = session.get("board_id")
    if board_id in boards:
        return board_id
    session["board_id"] = DEFAULT_BOARD_ID
    return DEFAULT_BOARD_ID


def get_current_board() -> Workspace:
    board_id = current_board_id()
    board = boards.get(board_id)
    if board is None:
        abort(404)
    return board


def board_list() -> list[tuple[str, str, str]]:
    return [(board.id, board.name, board.owner) for board in boards.values()]


def unique_board_name(name: str) -> str:
    existing = {board.name for board in boards.values()}
    if name not in existing:
        return name
    base = name
    suffix = 2
    while f"{base} {suffix}" in existing:
        suffix += 1
    return f"{base} {suffix}"


@app.route("/")
def index():
    board = get_current_board()
    tasks = sorted(
        board.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        board_list=board_list(),
    )


@app.post("/tasks")
def add_task():
    board = get_current_board()
    title = (request.form.get("title") or "").strip()
    if not title:
        return redirect(url_for("index"))
    task = Task(
        title=title,
        priority=parse_priority(request.form.get("priority", "MEDIUM")),
        due=parse_date(request.form.get("due")),
        tags=parse_tags(request.form.get("tags")),
    )
    board.add(task)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    board = get_current_board()
    task = board.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.post("/boards/switch")
def switch_board():
    board_id = request.form.get("board_id")
    if board_id not in boards:
        for board in boards.values():
            if board.name == board_id:
                board_id = board.id
                break
    if board_id not in boards:
        abort(404)
    session["board_id"] = board_id
    return redirect(url_for("index"))


@app.post("/boards")
def create_board():
    name = (request.form.get("name") or "").strip()
    if not name:
        abort(400)
    owner = (request.form.get("owner") or "").strip() or "Alice"
    board = Workspace(name=unique_board_name(name), owner=owner)
    boards[board.id] = board
    session["board_id"] = board.id
    return redirect(url_for("index"))


@app.route("/export")
def export_board():
    board = get_current_board()
    payload = board.to_dict()
    filename = f"{safe_filename(board.name)}.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    file = request.files.get("file")
    raw = (
        file.read()
        if file is not None and file.filename
        else request.form.get("json") or request.get_data(as_text=True)
    )
    if not raw:
        abort(400)
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        abort(400)
    if not isinstance(data, dict):
        abort(400)

    imported = Workspace.from_dict(data)
    new_board_name = (request.form.get("new_board_name") or "").strip()

    if new_board_name:
        board = Workspace(
            name=unique_board_name(new_board_name),
            owner=imported.owner if imported.owner not in {"", "unknown"} else "Alice",
        )
        board.tasks.update(imported.tasks)
        boards[board.id] = board
        session["board_id"] = board.id
    else:
        target_id = request.form.get("board_id") or current_board_id()
        target = boards.get(target_id)
        if target is None:
            for board in boards.values():
                if board.name == target_id:
                    target = board
                    break
        if target is None:
            board = imported
            boards[board.id] = board
            session["board_id"] = board.id
        else:
            replace = request.form.get("replace", "1") in {"1", "on", "true"}
            if replace:
                if imported.name and imported.name != "Imported board":
                    target.name = imported.name
                if imported.owner and imported.owner != "unknown":
                    target.owner = imported.owner
                target.tasks.clear()
                target.tasks.update(imported.tasks)
            else:
                for task in imported.tasks.values():
                    target.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
