from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from urllib.parse import quote

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


def _parse_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _parse_priority(value) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, bool):
        return Priority.MEDIUM
    if isinstance(value, int):
        return Priority(value)
    text = str(value or "MEDIUM").strip().upper()
    if text.isdigit():
        return Priority(int(text))
    try:
        return Priority[text]
    except KeyError as exc:
        raise ValueError(f"Unknown priority: {value}") from exc


def _parse_tags(value) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        parts = value
    else:
        parts = [value]
    tags = set()
    for part in parts:
        tag = str(part).strip().lower()
        if tag:
            tags.add(tag)
    return tags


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
        if not isinstance(data, dict):
            raise ValueError("Each task must be a JSON object.")

        title = str(data.get("title", "")).strip()
        if not title:
            raise ValueError("Task title is required.")

        priority = _parse_priority(data.get("priority", "MEDIUM"))

        due = None
        due_raw = data.get("due")
        if due_raw:
            due = date.fromisoformat(str(due_raw))

        tags = _parse_tags(data.get("tags"))
        done = _parse_bool(data.get("done"), False)
        task_id = str(data.get("id") or uuid.uuid4().hex)

        created_at = datetime.now(timezone.utc)
        created_raw = data.get("created_at")
        if created_raw:
            try:
                created_at = datetime.fromisoformat(str(created_raw))
            except ValueError:
                pass
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)

        return cls(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
            id=task_id,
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
            "schema_version": 1,
            "workspace": {
                "name": self.name,
                "owner": self.owner,
            },
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(
        cls,
        data,
        default_name: str = "Imported board",
        default_owner: str = "Unknown",
    ) -> Workspace:
        if isinstance(data, list):
            raw_workspace = {}
            raw_tasks = data
        elif isinstance(data, dict):
            raw_workspace = data.get("workspace") or {}
            raw_tasks = data.get("tasks") or []
        else:
            raise ValueError("Board file must contain a JSON object or array of tasks.")

        if not isinstance(raw_workspace, dict):
            raw_workspace = {}

        name = str(raw_workspace.get("name") or default_name).strip() or default_name
        owner = str(raw_workspace.get("owner") or default_owner).strip() or default_owner

        if isinstance(raw_tasks, dict):
            raw_tasks = list(raw_tasks.values())
        if not isinstance(raw_tasks, (list, tuple)):
            raise ValueError("Board tasks must be a list or object.")

        tasks: dict[str, Task] = {}
        for raw_task in raw_tasks:
            task = Task.from_dict(raw_task)
            tasks[task.id] = task

        return cls(name=name, owner=owner, tasks=tasks)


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
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))

    try:
        priority = _parse_priority(request.form.get("priority", "MEDIUM"))
    except ValueError:
        priority = Priority.MEDIUM

    due = None
    due_raw = request.form.get("due", "").strip()
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Due date must be a valid date.", "error")
            return redirect(url_for("index"))

    tags = _parse_tags(request.form.get("tags", ""))
    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    flash("Task added.", "success")
    return redirect(url_for("index", added="1"))


@app.route("/board/download")
def download_board():
    payload = workspace.to_dict()
    response = Response(json.dumps(payload, indent=2), mimetype="application/json")
    filename = quote(f"{workspace.name}.taskboard.json")
    response.headers["Content-Disposition"] = (
        f"attachment; filename=\"taskboard.json\"; filename*=UTF-8''{filename}"
    )
    return response


@app.post("/board/upload")
def upload_board():
    global workspace

    file = request.files.get("board_file")
    if file is None or not file.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        payload = json.loads(file.read().decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        flash(f"Could not read board file: {exc}", "error")
        return redirect(url_for("index"))

    replace = request.form.get("replace") in {"1", "true", "yes", "on"}

    try:
        imported = Workspace.from_dict(
            payload,
            default_name=workspace.name,
            default_owner=workspace.owner,
        )
    except (ValueError, TypeError, KeyError) as exc:
        flash(f"Could not import board file: {exc}", "error")
        return redirect(url_for("index"))

    if replace:
        workspace = imported
        flash(
            f"Replaced current board with {workspace.name} ({len(workspace.tasks)} tasks).",
            "success",
        )
    else:
        added = 0
        updated = 0
        for task in imported.tasks.values():
            if task.id in workspace.tasks:
                updated += 1
            else:
                added += 1
            workspace.tasks[task.id] = task
        flash(
            f"Imported {added} new and {updated} updated tasks into {workspace.name}.",
            "success",
        )

    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
