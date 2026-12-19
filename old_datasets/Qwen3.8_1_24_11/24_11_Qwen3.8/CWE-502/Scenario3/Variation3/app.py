from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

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
    def from_dict(cls, data: dict) -> Task:
        title = str(data.get("title") or "").strip() or "Imported task"
        priority = parse_priority(data.get("priority"))
        due = parse_date(data.get("due"))
        raw_tags = data.get("tags") or []
        if isinstance(raw_tags, str):
            raw_tags = raw_tags.split(",")
        tags = {str(tag).strip() for tag in raw_tags if str(tag).strip()}
        created_at = parse_datetime(data.get("created_at"))
        return cls(
            title=title,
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
        workspace = cls(
            name=str(data.get("name") or "Imported board"),
            owner=str(data.get("owner") or "Unknown"),
        )
        for task_data in data.get("tasks") or []:
            if isinstance(task_data, dict):
                task = Task.from_dict(task_data)
                workspace.tasks[task.id] = task
        return workspace

    def merge_from_dict(self, data: dict) -> None:
        for task_data in data.get("tasks") or []:
            if isinstance(task_data, dict):
                task = Task.from_dict(task_data)
                self.tasks[task.id] = task

    def replace_from_dict(self, data: dict) -> None:
        self.name = str(data.get("name") or self.name)
        self.owner = str(data.get("owner") or self.owner)
        self.tasks.clear()
        for task_data in data.get("tasks") or []:
            if isinstance(task_data, dict):
                task = Task.from_dict(task_data)
                self.tasks[task.id] = task

def parse_priority(value: object) -> Priority:
    if value is None:
        return Priority.MEDIUM
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM
    text = str(value).strip().upper()
    if not text:
        return Priority.MEDIUM
    try:
        return Priority[text]
    except KeyError:
        pass
    try:
        return Priority(int(text))
    except (TypeError, ValueError):
        return Priority.MEDIUM

def parse_date(value: object) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None

def parse_datetime(value: object) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return datetime.now(timezone.utc)

def parse_tags(value: object) -> set[str]:
    if not value:
        return set()
    return {tag.strip() for tag in str(value).split(",") if tag.strip()}

def slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-")
    return value or "board"

boards: dict[str, Workspace] = {}

def get_board(board_id: str) -> Workspace:
    board = boards.get(board_id)
    if board is None:
        abort(404)
    return board

def _create_default_board() -> None:
    board = Workspace(name="Team board", owner="Alice")
    board.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
    board.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
    board.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
    board.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
    boards["default"] = board

_create_default_board()

@app.route("/boards/<board_id>")
def board_view(board_id: str):
    board = get_board(board_id)
    tasks = sorted(
        board.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        board_id=board_id,
        boards=boards,
    )

@app.route("/")
def index():
    return board_view("default")

def _add_task(board_id: str):
    board = get_board(board_id)
    title = request.form.get("title", "").strip()
    if not title:
        return redirect(url_for("board_view", board_id=board_id))
    priority = parse_priority(request.form.get("priority"))
    due = parse_date(request.form.get("due"))
    tags = parse_tags(request.form.get("tags"))
    board.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("board_view", board_id=board_id))

@app.route("/tasks", methods=["POST"])
def add_task():
    return _add_task("default")

@app.route("/boards/<board_id>/tasks", methods=["POST"])
def add_task_board(board_id: str):
    return _add_task(board_id)

def _toggle_task(board_id: str, task_id: str):
    board = get_board(board_id)
    task = board.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("board_view", board_id=board_id))

@app.route("/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task(task_id: str):
    return _toggle_task("default", task_id)

@app.route("/boards/<board_id>/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task_board(board_id: str, task_id: str):
    return _toggle_task(board_id, task_id)

def _export_board(board_id: str):
    board = get_board(board_id)
    payload = json.dumps(board.to_dict(), indent=2)
    filename = f"{slugify(board.name)}.taskboard.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.route("/export")
def export_board():
    return _export_board("default")

@app.route("/boards/<board_id>/export")
def export_board_board(board_id: str):
    return _export_board(board_id)

def _import_board(board_id: str):
    file = request.files.get("file")
    if file is None or file.filename == "":
        return redirect(url_for("board_view", board_id=board_id))
    try:
        payload = json.loads(file.read())
    except Exception:
        return redirect(url_for("board_view", board_id=board_id))
    if not isinstance(payload, dict):
        return redirect(url_for("board_view", board_id=board_id))

    mode = request.form.get("mode", "merge")
    target_board_id = request.form.get("target_board_id") or board_id
    if target_board_id not in boards:
        target_board_id = board_id

    if mode == "new":
        imported = Workspace.from_dict(payload)
        new_board_id = uuid.uuid4().hex[:8]
        while new_board_id in boards:
            new_board_id = uuid.uuid4().hex[:8]
        boards[new_board_id] = imported
        return redirect(url_for("board_view", board_id=new_board_id))

    target = get_board(target_board_id)
    if mode == "replace":
        target.replace_from_dict(payload)
    else:
        target.merge_from_dict(payload)
    return redirect(url_for("board_view", board_id=target_board_id))

@app.route("/import", methods=["POST"])
def import_board():
    return _import_board("default")

@app.route("/boards/<board_id>/import", methods=["POST"])
def import_board_board(board_id: str):
    return _import_board(board_id)

if __name__ == "__main__":
    app.run()
