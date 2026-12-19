from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

try:
    import yaml
except ImportError:
    yaml = None

from flask import Flask, Response, abort, redirect, render_template, request, url_for

base_dir = os.path.dirname(os.path.abspath(__file__))
template_folder = "Templates" if os.path.isdir(os.path.join(base_dir, "Templates")) else "templates"
app = Flask(__name__, template_folder=template_folder)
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


def workspace_to_dict(board: Workspace) -> dict:
    return {
        "name": board.name,
        "owner": board.owner,
        "tasks": [task_to_dict(task) for task in board.tasks.values()],
    }


def parse_priority(value: object) -> Priority:
    name = str(value or "").strip().upper()
    try:
        return Priority[name]
    except KeyError:
        return Priority.MEDIUM


def parse_due(value: object) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {tag.strip() for tag in value.split(",") if tag.strip()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return {str(tag).strip() for tag in value if str(tag).strip()}
    return set()


def parse_created_at(value: object) -> datetime:
    now = datetime.now(timezone.utc)
    if value in (None, ""):
        return now

    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return now

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def task_from_dict(data: dict) -> Task | None:
    title = str(data.get("title", "")).strip()
    if not title:
        return None

    task_id = data.get("id")
    if task_id is None or str(task_id).strip() == "":
        task_id = uuid.uuid4().hex

    return Task(
        title=title,
        priority=parse_priority(data.get("priority")),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=bool(data.get("done", False)),
        id=str(task_id),
        created_at=parse_created_at(data.get("created_at")),
    )


def workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain an object")

    board = Workspace(
        name=str(data.get("name") or "Imported board"),
        owner=str(data.get("owner") or "Unknown"),
    )

    tasks = data.get("tasks", [])
    if not isinstance(tasks, list):
        raise ValueError("Board tasks must be a list")

    for item in tasks:
        if not isinstance(item, dict):
            continue
        task = task_from_dict(item)
        if task is not None:
            board.add(task)

    return board


def parse_board_payload(raw: bytes) -> dict:
    text = raw.decode("utf-8-sig")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        if yaml is None:
            raise
        data = yaml.safe_load(text)

    if not isinstance(data, dict):
        raise ValueError("Board file must contain an object")

    return data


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
    if not title:
        abort(400)

    task = Task(
        title=title,
        priority=parse_priority(request.form.get("priority")),
        due=parse_due(request.form.get("due")),
        tags=parse_tags(request.form.get("tags")),
    )
    workspace.add(task)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download")
def download_board():
    payload = workspace_to_dict(workspace)
    filename = (
        "".join(ch if ch.isalnum() or ch in {"-", "_", "."} else "_" for ch in workspace.name)
        .strip("_")
        or "board"
    )
    return Response(
        json.dumps(payload, indent=2, default=str),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
    )


@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    try:
        data = parse_board_payload(file.read())
        imported = workspace_from_dict(data)
    except Exception:
        abort(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
