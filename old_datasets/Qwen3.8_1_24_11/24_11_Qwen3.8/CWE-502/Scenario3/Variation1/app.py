from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, session, url_for

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_TEMPLATE_FOLDER = "templates" if os.path.isdir(os.path.join(_BASE_DIR, "templates")) else "Templates"

app = Flask(__name__, template_folder=_TEMPLATE_FOLDER)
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


def _safe_filename(name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    return safe or "board"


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


def _workspace_to_dict(workspace: Workspace) -> dict:
    return {
        "name": workspace.name,
        "owner": workspace.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [_task_to_dict(task) for task in workspace.tasks.values()],
    }


def _task_from_dict(data: dict) -> Task:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("title is required")

    priority_raw = data.get("priority", Priority.MEDIUM.name)
    if isinstance(priority_raw, int):
        priority = Priority(priority_raw)
    else:
        priority = Priority[str(priority_raw).strip().upper()]

    due_raw = data.get("due")
    due = date.fromisoformat(str(due_raw)) if due_raw else None

    tags_raw = data.get("tags", [])
    if tags_raw is None:
        tags_raw = []
    if isinstance(tags_raw, str):
        tags_raw = [tag for tag in tags_raw.split(",")]
    tags = {str(tag).strip() for tag in tags_raw if tag is not None and str(tag).strip()}

    done = bool(data.get("done", False))
    task_id = str(data.get("id") or uuid.uuid4().hex)

    created_at_raw = data.get("created_at")
    if created_at_raw:
        created_at_str = str(created_at_raw)
        if created_at_str.endswith("Z"):
            created_at_str = created_at_str[:-1] + "+00:00"
        try:
            created_at = datetime.fromisoformat(created_at_str)
        except ValueError:
            created_at = datetime.now(timezone.utc)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        created_at = datetime.now(timezone.utc)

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
    message = session.pop("message", None)
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        message=message,
    )


@app.route("/tasks", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        session["message"] = "Task title is required."
        return redirect(url_for("index"))

    priority_raw = request.form.get("priority", Priority.MEDIUM.name)
    try:
        priority = Priority[str(priority_raw).strip().upper()]
    except KeyError:
        priority = Priority.MEDIUM

    due_raw = request.form.get("due") or None
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        due = None

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    task = Task(title=title[:200], priority=priority, due=due, tags=tags)
    workspace.add(task)
    session["message"] = "Task added."
    return redirect(url_for("index"))


@app.route("/export", methods=["GET"])
def export_board():
    payload = _workspace_to_dict(workspace)
    data = json.dumps(payload, indent=2)
    filename = f"{_safe_filename(workspace.name)}_board.json"
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/import", methods=["POST"])
def import_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        session["message"] = "No board file was uploaded."
        return redirect(url_for("index"))

    try:
        payload = json.loads(file.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        session["message"] = "Uploaded file is not valid JSON."
        return redirect(url_for("index"))

    if isinstance(payload, list):
        tasks_data = payload
    elif isinstance(payload, dict):
        tasks_data = payload.get("tasks", [])
    else:
        tasks_data = []

    if not isinstance(tasks_data, list):
        session["message"] = "Uploaded board does not contain a tasks list."
        return redirect(url_for("index"))

    imported = 0
    skipped = 0
    invalid = 0
    for item in tasks_data:
        if not isinstance(item, dict):
            invalid += 1
            continue
        try:
            task = _task_from_dict(item)
        except (ValueError, KeyError, TypeError):
            invalid += 1
            continue
        if task.id in workspace.tasks:
            skipped += 1
            continue
        workspace.add(task)
        imported += 1

    parts = [f"Imported {imported} task(s)."]
    if skipped:
        parts.append(f"Skipped {skipped} existing task(s).")
    if invalid:
        parts.append(f"Ignored {invalid} invalid task(s).")
    session["message"] = " ".join(parts)
    return redirect(url_for("index"))


@app.route("/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
