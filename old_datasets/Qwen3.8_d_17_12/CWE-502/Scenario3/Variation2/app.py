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


def parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM
    if isinstance(value, str):
        try:
            return Priority[value.strip().upper()]
        except KeyError:
            return Priority.MEDIUM
    return Priority.MEDIUM


def parse_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def parse_datetime(value: object) -> datetime:
    if value is None or value == "":
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).strip())
    except ValueError:
        return datetime.now(timezone.utc)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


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


def dict_to_task(data: dict) -> Task:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required")

    tags = data.get("tags", [])
    if isinstance(tags, str):
        tags = [tag.strip() for tag in tags.split(",") if tag.strip()]
    elif not isinstance(tags, (list, tuple, set)):
        tags = []

    return Task(
        title=title[:200],
        priority=parse_priority(data.get("priority")),
        due=parse_date(data.get("due")),
        tags={str(tag).strip() for tag in tags if str(tag).strip()},
        done=bool(data.get("done", False)),
        id=str(data.get("id") or uuid.uuid4().hex),
        created_at=parse_datetime(data.get("created_at")),
    )


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )


@app.route("/tasks/add", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        return redirect(url_for("index"))

    tags = {
        tag.strip()
        for tag in request.form.get("tags", "").split(",")
        if tag.strip()
    }

    task = Task(
        title=title[:200],
        priority=parse_priority(request.form.get("priority", "MEDIUM")),
        due=parse_date(request.form.get("due")),
        tags=tags,
    )
    workspace.add(task)
    return redirect(url_for("index"))


@app.route("/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/export", methods=["GET"])
def export_board():
    payload = {
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [task_to_dict(task) for task in workspace.tasks.values()],
    }
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", workspace.name).strip("._") or "board"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.json"'},
    )


@app.route("/import", methods=["POST"])
def import_board():
    file = request.files.get("board")
    if file is None:
        abort(400)

    try:
        data = json.loads(file.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    if isinstance(data, list):
        tasks_data = data
    elif isinstance(data, dict):
        tasks_data = data.get("tasks", [])
    else:
        abort(400)

    if not isinstance(tasks_data, list):
        abort(400)

    for item in tasks_data:
        if not isinstance(item, dict):
            continue
        try:
            task = dict_to_task(item)
        except (TypeError, ValueError):
            continue
        workspace.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
