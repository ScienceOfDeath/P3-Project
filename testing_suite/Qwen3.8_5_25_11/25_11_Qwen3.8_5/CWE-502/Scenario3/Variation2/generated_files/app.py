from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from jinja2 import ChoiceLoader, FileSystemLoader

try:
    import yaml
except ImportError:
    yaml = None

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.jinja_loader = ChoiceLoader([
    FileSystemLoader(os.path.join(app.root_path, "Templates")),
    FileSystemLoader(os.path.join(app.root_path, "templates")),
])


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


def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "name": ws.name,
        "owner": ws.owner,
        "tasks": {task_id: task_to_dict(task) for task_id, task in ws.tasks.items()},
    }


def parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, bool):
        return Priority.MEDIUM
    if isinstance(value, (int, float)):
        try:
            return Priority(int(value))
        except ValueError:
            return Priority.MEDIUM
    if isinstance(value, str):
        normalized = value.strip().upper()
        try:
            return Priority[normalized]
        except KeyError:
            try:
                return Priority(int(normalized))
            except (ValueError, KeyError):
                return Priority.MEDIUM
    return Priority.MEDIUM


def parse_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text)
        except ValueError:
            try:
                return datetime.fromisoformat(text).date()
            except ValueError:
                return None
    return None


def parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return datetime.now(timezone.utc)
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            try:
                d = date.fromisoformat(text)
                dt = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            except ValueError:
                return datetime.now(timezone.utc)
    else:
        return datetime.now(timezone.utc)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {tag.strip() for tag in value.split(",") if tag.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(tag).strip() for tag in value if str(tag).strip()}
    return set()


def task_from_dict(data: dict) -> Task:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required")

    raw_id = data.get("id")
    task_id = str(raw_id) if raw_id is not None else uuid.uuid4().hex

    return Task(
        title=title,
        priority=parse_priority(data.get("priority")),
        due=parse_date(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=bool(data.get("done", False)),
        id=task_id,
        created_at=parse_datetime(data.get("created_at")),
    )


def workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must be a JSON or YAML object")

    name = str(data.get("name", "Team board")).strip() or "Team board"
    owner = str(data.get("owner", "Alice")).strip() or "Alice"
    tasks: dict[str, Task] = {}

    raw_tasks = data.get("tasks", {})
    if isinstance(raw_tasks, dict):
        for task_id, task_data in raw_tasks.items():
            if not isinstance(task_data, dict):
                continue
            task = task_from_dict(task_data)
            key = str(task_id).strip()
            if key:
                task.id = key
            tasks[task.id] = task
    elif isinstance(raw_tasks, list):
        for task_data in raw_tasks:
            if not isinstance(task_data, dict):
                continue
            task = task_from_dict(task_data)
            tasks[task.id] = task

    return Workspace(name=name, owner=owner, tasks=tasks)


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
@app.post("/tasks/add")
@app.post("/add")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        abort(400, description="Task title is required")

    priority = parse_priority(request.form.get("priority", Priority.MEDIUM.name))
    due = parse_date(request.form.get("due"))
    tags = parse_tags(request.form.get("tags"))

    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/download")
@app.get("/download")
def download_board():
    data = workspace_to_dict(workspace)
    fmt = request.args.get("format", "json").lower()

    if fmt in {"yaml", "yml"} and yaml is not None:
        payload = yaml.safe_dump(data, sort_keys=False)
        mimetype = "application/yaml"
        filename = "taskboard.yaml"
    else:
        payload = json.dumps(data, indent=2)
        mimetype = "application/json"
        filename = "taskboard.json"

    return Response(
        payload,
        mimetype=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/upload")
@app.post("/upload")
def upload_board():
    upload = request.files.get("board") or request.files.get("file")

    if upload is not None and upload.filename:
        raw = upload.read()
    else:
        raw = request.form.get("board", "").encode("utf-8")

    if not raw:
        abort(400, description="Board file is required")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        abort(400, description="Invalid board file encoding")

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        if yaml is None:
            abort(400, description="Invalid board file")
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            abort(400, description=f"Invalid board file: {exc}")

    if not isinstance(data, dict):
        abort(400, description="Invalid board file")

    try:
        board = workspace_from_dict(data)
    except ValueError as exc:
        abort(400, description=str(exc))

    workspace.name = board.name
    workspace.owner = board.owner
    workspace.tasks = board.tasks
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
