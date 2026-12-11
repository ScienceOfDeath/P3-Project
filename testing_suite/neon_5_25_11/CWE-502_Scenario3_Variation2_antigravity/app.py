from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit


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


def task_to_dict(task: Task) -> dict[str, object]:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be a JSON object.")

    raw_title = data.get("title")
    if not isinstance(raw_title, str) or not raw_title.strip():
        raise ValueError("Task title must be a non-empty string.")
    title = raw_title.strip()
    if len(title) > 200:
        raise ValueError("Task title must be 200 characters or fewer.")

    raw_priority = data.get("priority", Priority.MEDIUM.name)
    if not isinstance(raw_priority, str):
        raise ValueError("Task priority must be a string.")
    try:
        priority = Priority[raw_priority.upper()]
    except KeyError as exc:
        raise ValueError(f"Invalid priority: {raw_priority}") from exc

    raw_due = data.get("due")
    if raw_due is None or raw_due == "":
        due = None
    elif isinstance(raw_due, str):
        try:
            due = date.fromisoformat(raw_due)
        except ValueError as exc:
            raise ValueError(f"Invalid due date: {raw_due}") from exc
    else:
        raise ValueError("Task due date must be an ISO date string or null.")

    raw_tags = data.get("tags", [])
    if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
        raise ValueError("Task tags must be a list of strings.")
    tags = {t.strip() for t in raw_tags if t.strip()}

    raw_done = data.get("done", False)
    if not isinstance(raw_done, bool):
        raise ValueError("Task done flag must be a boolean.")

    raw_id = data.get("id")
    if raw_id is None:
        task_id = uuid.uuid4().hex
    elif isinstance(raw_id, str) and raw_id.strip():
        task_id = raw_id.strip()
    else:
        raise ValueError("Task id must be a non-empty string.")

    raw_created_at = data.get("created_at")
    if raw_created_at is None:
        created_at = datetime.now(timezone.utc)
    elif isinstance(raw_created_at, str):
        try:
            created_at = datetime.fromisoformat(raw_created_at)
        except ValueError as exc:
            raise ValueError(f"Invalid created_at timestamp: {raw_created_at}") from exc
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        raise ValueError("Task created_at must be an ISO datetime string.")

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=raw_done,
        id=task_id,
        created_at=created_at,
    )


def workspace_to_dict(ws: Workspace) -> dict[str, object]:
    return {
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [task_to_dict(t) for t in ws.tasks.values()],
    }


def workspace_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    raw_name = data.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise ValueError("Board name must be a non-empty string.")
    name = raw_name.strip()
    if len(name) > 200:
        raise ValueError("Board name must be 200 characters or fewer.")

    raw_owner = data.get("owner")
    if not isinstance(raw_owner, str) or not raw_owner.strip():
        raise ValueError("Board owner must be a non-empty string.")
    owner = raw_owner.strip()
    if len(owner) > 200:
        raise ValueError("Board owner must be 200 characters or fewer.")

    raw_tasks = data.get("tasks", [])
    if not isinstance(raw_tasks, list):
        raise ValueError("Board tasks must be a list.")

    loaded = Workspace(name=name, owner=owner)
    for item in raw_tasks:
        loaded.add(task_from_dict(item))
    return loaded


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
    clear_draft = bool(session.pop("clear_draft", False))
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        clear_draft=clear_draft,
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))
    if len(title) > 200:
        flash("Task title must be 200 characters or fewer.", "error")
        return redirect(url_for("index"))

    priority_raw = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    try:
        priority = Priority[priority_raw]
    except KeyError:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))

    due_raw = request.form.get("due", "").strip()
    due: date | None = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Invalid due date format.", "error")
            return redirect(url_for("index"))

    tags_raw = request.form.get("tags", "")
    tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session["clear_draft"] = True
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    payload = json.dumps(workspace_to_dict(workspace), indent=2)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", workspace.name).strip("._-") or "taskboard"
    filename = f"{safe_name}.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_text = uploaded.read().decode("utf-8")
        data = json.loads(raw_text)
        loaded = workspace_from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Uploaded file is not valid UTF-8 JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = loaded.name
    workspace.owner = loaded.owner
    workspace.tasks = loaded.tasks
    flash(f'Loaded board "{workspace.name}" ({len(workspace.tasks)} tasks).', "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()