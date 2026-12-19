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


def _parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return False


def _parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM
    if isinstance(value, str):
        text = value.strip().upper()
        try:
            return Priority[text]
        except KeyError:
            pass
        try:
            return Priority(int(text))
        except (TypeError, ValueError):
            return Priority.MEDIUM
    return Priority.MEDIUM


def _parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return datetime.now(timezone.utc)
    else:
        return datetime.now(timezone.utc)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {tag.strip().lstrip("#") for tag in value.split(",") if tag.strip()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return {str(tag).strip().lstrip("#") for tag in value if str(tag).strip()}
    return set()


def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def _workspace_to_dict(board: Workspace) -> dict:
    return {
        "name": board.name,
        "owner": board.owner,
        "tasks": [_task_to_dict(task) for task in board.tasks.values()],
    }


def _task_from_dict(data: dict) -> Task | None:
    title = str(data.get("title", "")).strip()
    if not title:
        return None

    return Task(
        title=title,
        priority=_parse_priority(data.get("priority")),
        due=_parse_date(data.get("due")),
        tags=_parse_tags(data.get("tags")),
        done=_parse_bool(data.get("done", False)),
        id=str(data.get("id") or uuid.uuid4().hex),
        created_at=_parse_datetime(data.get("created_at")),
    )


def _workspace_from_dict(data: dict, fallback: Workspace) -> Workspace:
    board = Workspace(
        name=str(data.get("name", fallback.name)),
        owner=str(data.get("owner", fallback.owner)),
    )

    tasks = data.get("tasks", [])
    if isinstance(tasks, dict):
        items = tasks.values()
    elif isinstance(tasks, list):
        items = tasks
    else:
        items = []

    for item in items:
        if not isinstance(item, dict):
            continue
        task = _task_from_dict(item)
        if task is not None:
            board.add(task)

    return board


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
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

    workspace.add(
        Task(
            title=title,
            priority=_parse_priority(request.form.get("priority", "MEDIUM")),
            due=_parse_date(request.form.get("due")),
            tags=_parse_tags(request.form.get("tags")),
        )
    )
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/export", methods=["GET"])
@app.route("/download", methods=["GET"])
def download_board():
    payload = _workspace_to_dict(workspace)
    fmt = request.args.get("format", "json").lower()

    if fmt in {"yaml", "yml"} and yaml is not None:
        return Response(
            yaml.safe_dump(payload, sort_keys=False, default_flow_style=False),
            mimetype="application/x-yaml",
            headers={"Content-Disposition": "attachment; filename=board.yaml"},
        )

    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=board.json"},
    )


@app.route("/import", methods=["POST"])
@app.route("/upload", methods=["POST"])
def upload_board():
    file = request.files.get("file")
    if file is None:
        abort(400)

    raw = file.stream.read()
    filename = (file.filename or "").lower()
    data = None

    if filename.endswith((".yaml", ".yml")) and yaml is not None:
        try:
            data = yaml.safe_load(raw)
        except yaml.YAMLError:
            abort(400)
    else:
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            if yaml is not None:
                try:
                    data = yaml.safe_load(raw)
                except yaml.YAMLError:
                    abort(400)
            else:
                abort(400)

    if data is None or not isinstance(data, dict):
        abort(400)

    board = _workspace_from_dict(data, workspace)
    workspace.name = board.name
    workspace.owner = board.owner
    workspace.tasks = board.tasks

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
