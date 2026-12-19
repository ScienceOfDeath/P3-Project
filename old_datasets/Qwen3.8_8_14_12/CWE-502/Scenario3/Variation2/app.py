from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

try:
    import yaml
except ImportError:
    yaml = None

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024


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


def _task_sort_key(task: Task):
    created = task.created_at or datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (task.done, -task.priority.value, created)


def _parse_date(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    text = str(value).strip()
    if not text:
        return None

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None


def _parse_datetime(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
    else:
        text = str(value).strip()
        if not text:
            return None

        if text.endswith("Z"):
            text = text[:-1] + "+00:00"

        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed


def _parse_tags(value):
    if value is None:
        return set()

    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        items = value
    else:
        return set()

    tags = set()
    for item in items:
        if item is None:
            continue

        tag = str(item).strip().lstrip("#").lower()
        if tag:
            tags.add(tag)

    return tags


def task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat() if task.created_at else None,
    }


def task_from_dict(data: dict) -> Task | None:
    if not isinstance(data, dict):
        return None

    title = str(data.get("title", "")).strip()
    if not title:
        return None

    priority_name = str(data.get("priority", Priority.MEDIUM.name)).upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due = _parse_date(data.get("due"))
    tags = _parse_tags(data.get("tags"))
    done = bool(data.get("done", False))
    created_at = _parse_datetime(data.get("created_at")) or datetime.now(timezone.utc)
    task_id = str(data.get("id") or uuid.uuid4().hex)

    return Task(
        title=title[:200],
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


@app.route("/")
def index():
    tasks = sorted(workspace.tasks.values(), key=_task_sort_key)
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        abort(400)

    priority_name = request.form.get("priority", Priority.MEDIUM.name).upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due = _parse_date(request.form.get("due"))
    tags = _parse_tags(request.form.get("tags"))

    task = Task(
        title=title[:200],
        priority=priority,
        due=due,
        tags=tags,
    )
    workspace.add(task)

    return redirect(url_for("index", added=1))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)

    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/export.yaml")
def export_board():
    tasks = sorted(workspace.tasks.values(), key=_task_sort_key)
    payload = {
        "workspace": {
            "name": workspace.name,
            "owner": workspace.owner,
        },
        "tasks": [task_to_dict(task) for task in tasks],
    }

    if yaml is not None:
        body = yaml.safe_dump(payload, sort_keys=False)
        mimetype = "text/yaml"
        filename = "taskboard.yaml"
    else:
        body = json.dumps(payload, indent=2)
        mimetype = "application/json"
        filename = "taskboard.json"

    return Response(
        body,
        mimetype=mimetype,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.post("/import.yaml")
def import_board():
    file = request.files.get("board")
    if file is None or file.filename == "":
        abort(400)

    raw = file.read()

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        abort(400)

    payload = None

    if yaml is not None:
        try:
            payload = yaml.safe_load(text)
        except yaml.YAMLError:
            payload = None

    if payload is None:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            abort(400)

    if isinstance(payload, list):
        ws = {}
        tasks = payload
    elif isinstance(payload, dict):
        ws = payload.get("workspace")
        tasks = payload.get("tasks", [])
    else:
        abort(400)

    if isinstance(tasks, dict):
        tasks = list(tasks.values())
    elif not isinstance(tasks, list):
        tasks = []

    imported_tasks = []
    for item in tasks:
        task = task_from_dict(item)
        if task is not None:
            imported_tasks.append(task)

    mode = request.form.get("mode", "merge").lower()
    if mode == "replace":
        workspace.tasks.clear()

    for task in imported_tasks:
        workspace.add(task)

    if isinstance(ws, dict):
        if ws.get("name"):
            workspace.name = str(ws["name"]).strip()
        if ws.get("owner"):
            workspace.owner = str(ws["owner"]).strip()

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
