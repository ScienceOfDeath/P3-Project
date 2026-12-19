from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from io import BytesIO

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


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
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "id": self.id,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        if not isinstance(data, dict):
            raise ValueError("task must be an object")

        title_raw = data.get("title")
        if title_raw is None:
            raise ValueError("title is required")
        title = str(title_raw).strip()
        if not title:
            raise ValueError("title is required")

        due_raw = data.get("due")
        due = date.fromisoformat(str(due_raw)) if due_raw else None

        created_raw = data.get("created_at") or datetime.now(timezone.utc).isoformat()
        created_str = str(created_raw).replace("Z", "+00:00").replace(" ", "T", 1)
        if len(created_str) == 10:
            created_str += "T00:00:00"
        created_at = datetime.fromisoformat(created_str)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)

        raw_tags = data.get("tags", []) or []
        if isinstance(raw_tags, str):
            raw_tags = raw_tags.split(",")

        return cls(
            title=title,
            priority=Priority[str(data.get("priority", "MEDIUM")).upper()],
            due=due,
            tags={str(tag).strip().lower() for tag in raw_tags if str(tag).strip()},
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
    def from_dict(cls, data: dict) -> "Workspace":
        if not isinstance(data, dict):
            raise ValueError("board must be an object")

        ws = cls(
            name=str(data.get("name", "Imported board")),
            owner=str(data.get("owner", "Unknown")),
        )

        tasks = data.get("tasks", [])
        if not isinstance(tasks, list):
            raise ValueError("tasks must be a list")

        for item in tasks:
            ws.add(Task.from_dict(item))

        return ws


def parse_workspace(data: dict) -> Workspace:
    try:
        return Workspace.from_dict(data)
    except (KeyError, ValueError, TypeError):
        abort(400)


def parse_task(data: dict) -> Task:
    try:
        return Task.from_dict(data)
    except (KeyError, ValueError, TypeError):
        abort(400)


def board_to_json_bytes() -> bytes:
    return json.dumps(workspace.to_dict(), indent=2).encode("utf-8")


def load_board_from_file(file_storage) -> dict:
    raw = file_storage.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        abort(400)

    return data


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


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
    return redirect(url_for("index", added="1"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download", methods=["GET"])
def download_board():
    safe_name = "".join(
        ch for ch in workspace.name.strip() if ch.isalnum() or ch in " -_"
    ).replace(" ", "_")
    return send_file(
        BytesIO(board_to_json_bytes()),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{safe_name or 'board'}.json",
    )


@app.route("/board/upload", methods=["POST"])
def upload_board():
    global workspace

    file = request.files.get("board")
    if file is None or file.filename == "":
        abort(400)

    data = load_board_from_file(file)
    replace = request.form.get("replace") == "1"

    if replace:
        workspace = parse_workspace(data)
    else:
        for item in data["tasks"]:
            if not isinstance(item, dict):
                abort(400)
            task = parse_task(item)
            if task.id not in workspace.tasks:
                workspace.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
