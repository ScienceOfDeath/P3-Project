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
    def from_dict(cls, data: dict) -> Task:
        priority_raw = data.get("priority", "MEDIUM")
        if isinstance(priority_raw, int):
            try:
                priority = Priority(priority_raw)
            except ValueError:
                priority = Priority.MEDIUM
        else:
            priority_name = str(priority_raw).upper()
            try:
                priority = Priority[priority_name]
            except KeyError:
                priority = Priority.MEDIUM

        due = None
        due_raw = data.get("due")
        if due_raw:
            try:
                due = date.fromisoformat(str(due_raw).strip()[:10])
            except ValueError:
                due = None

        created_at = datetime.now(timezone.utc)
        created_raw = data.get("created_at")
        if created_raw:
            try:
                created_at = datetime.fromisoformat(str(created_raw))
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except ValueError:
                created_at = datetime.now(timezone.utc)

        raw_tags = data.get("tags") or []
        if isinstance(raw_tags, str):
            raw_tags = raw_tags.split(",")

        tags = {str(tag).strip().lower() for tag in raw_tags if str(tag).strip()}

        title = data.get("title")
        title = str(title).strip() if title is not None else "Untitled task"
        if not title:
            title = "Untitled task"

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
        raw_tasks = data.get("tasks") or []
        if isinstance(raw_tasks, dict):
            raw_tasks = list(raw_tasks.values())

        tasks: dict[str, Task] = {}
        for task_data in raw_tasks:
            if not isinstance(task_data, dict):
                continue
            task = Task.from_dict(task_data)
            tasks[task.id] = task

        name = data.get("name") or "Imported board"
        owner = data.get("owner") or "Unknown"

        return cls(
            id=str(data.get("id") or uuid.uuid4().hex),
            name=str(name),
            owner=str(owner),
            tasks=tasks,
        )


WORKSPACES: dict[str, Workspace] = {}

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
WORKSPACES[workspace.id] = workspace


def _default_workspace() -> Workspace:
    if not WORKSPACES:
        ws = Workspace(name="Team board", owner="Alice")
        WORKSPACES[ws.id] = ws
    return WORKSPACES[next(iter(WORKSPACES))]


def current_workspace() -> Workspace:
    _default_workspace()
    board_id = session.get("board_id")
    if board_id not in WORKSPACES:
        board_id = next(iter(WORKSPACES))
        session["board_id"] = board_id
    return WORKSPACES[board_id]


@app.route("/")
def index():
    ws = current_workspace()
    tasks = sorted(
        ws.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    boards = sorted(WORKSPACES.values(), key=lambda b: b.name)
    return render_template(
        "index.html",
        workspace=ws,
        tasks=tasks,
        priorities=list(Priority),
        boards=boards,
    )


@app.route("/boards", methods=["POST"])
def create_board():
    name = request.form.get("name", "New board").strip() or "New board"
    owner = request.form.get("owner", "").strip() or current_workspace().owner
    ws = Workspace(name=name, owner=owner)
    WORKSPACES[ws.id] = ws
    session["board_id"] = ws.id
    return redirect(url_for("index"))


@app.route("/boards/<board_id>", methods=["POST"])
def switch_board(board_id: str):
    if board_id not in WORKSPACES:
        abort(404)
    session["board_id"] = board_id
    return redirect(url_for("index"))


@app.route("/tasks", methods=["POST"])
def add_task():
    ws = current_workspace()

    payload = request.get_json(silent=True) if request.is_json else request.form
    if not isinstance(payload, dict):
        payload = {}

    title = str(payload.get("title", "")).strip()
    if not title:
        return redirect(url_for("index"))

    priority_raw = payload.get("priority", "MEDIUM")
    if isinstance(priority_raw, int):
        try:
            priority = Priority(priority_raw)
        except ValueError:
            priority = Priority.MEDIUM
    else:
        priority_name = str(priority_raw).upper()
        try:
            priority = Priority[priority_name]
        except KeyError:
            priority = Priority.MEDIUM

    due = None
    due_raw = payload.get("due")
    if due_raw:
        try:
            due = date.fromisoformat(str(due_raw).strip()[:10])
        except ValueError:
            due = None

    tags_raw = payload.get("tags")
    if tags_raw is None:
        tags: set[str] = set()
    elif isinstance(tags_raw, (list, tuple, set)):
        tags = {str(tag).strip().lower() for tag in tags_raw if str(tag).strip()}
    else:
        tags = {tag.strip().lower() for tag in str(tags_raw).split(",") if tag.strip()}

    ws.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))


@app.route("/add-task", methods=["POST"])
def add_task_alias():
    return add_task()


@app.route("/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task(task_id: str):
    ws = current_workspace()
    task = ws.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download")
def download_board():
    ws = current_workspace()
    payload = json.dumps(ws.to_dict(), indent=2)
    safe_name = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in {" ", "-", "_"}) else "_"
        for ch in ws.name
    ).strip()
    if not safe_name:
        safe_name = "board"

    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.taskboard.json"'},
    )


@app.route("/download")
def download_board_alias():
    return download_board()


@app.route("/board/upload", methods=["POST"])
def upload_board():
    data = None

    if request.is_json:
        data = request.get_json(silent=True)
    else:
        file = request.files.get("file")
        if file is None or not file.filename:
            abort(400)

        raw = file.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            abort(400)

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            abort(400)

    if data is None:
        abort(400)

    if isinstance(data, list):
        imported = Workspace(name="Imported board", owner="Unknown")
        for task_data in data:
            if isinstance(task_data, dict):
                imported.add(Task.from_dict(task_data))
    elif isinstance(data, dict):
        imported = Workspace.from_dict(data)
    else:
        abort(400)

    target_id = request.form.get("target_board_id") or session.get("board_id")
    if target_id not in WORKSPACES:
        target_id = current_workspace().id

    ws = WORKSPACES[target_id]
    mode = request.form.get("mode", "merge")

    if mode == "replace":
        ws.tasks.clear()

    for task in imported.tasks.values():
        ws.tasks[task.id] = task

    if request.form.get("replace_info"):
        ws.name = imported.name
        ws.owner = imported.owner

    session["board_id"] = ws.id
    return redirect(url_for("index"))


@app.route("/upload", methods=["POST"])
def upload_board_alias():
    return upload_board()


if __name__ == "__main__":
    app.run()
