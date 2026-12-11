from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MiB max upload size

BOARD_FORMAT_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_TASKS = 10_000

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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality",Priority.HIGH, date(2026, 12, 18),{"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

def _render_index(status_code: int = 200):
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return (
        render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
        ),
        status_code,
    )


def _parse_tags(raw_tags: str) -> set[str]:
    return {tag.strip() for tag in raw_tags.split(",") if tag.strip()}


def serialize_workspace(ws: Workspace) -> dict[str, Any]:
    return {
        "version": BOARD_FORMAT_VERSION,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "priority": task.priority.name,
                "due": task.due.isoformat() if task.due else None,
                "tags": sorted(task.tags),
                "done": task.done,
                "created_at": task.created_at.isoformat(),
            }
            for task in ws.tasks.values()
        ],
    }


def deserialize_workspace(data: Any) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    version = data.get("version", BOARD_FORMAT_VERSION)
    if isinstance(version, bool) or version != BOARD_FORMAT_VERSION:
        raise ValueError(f"Unsupported board format version: {version!r}.")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_TITLE_LENGTH:
        raise ValueError("Board 'name' must be a non-empty string.")

    owner = data.get("owner")
    if not isinstance(owner, str) or len(owner.strip()) > MAX_TITLE_LENGTH:
        raise ValueError("Board 'owner' must be a string.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board 'tasks' must be a list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError(f"Board cannot contain more than {MAX_TASKS} tasks.")

    new_workspace = Workspace(name=name.strip(), owner=owner.strip())
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task at index {idx} must be an object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE_LENGTH:
            raise ValueError(f"Task at index {idx} has an invalid 'title'.")

        raw_priority = item.get("priority", Priority.MEDIUM.name)
        if not isinstance(raw_priority, str) or raw_priority.upper() not in Priority.__members__:
            raise ValueError(f"Task at index {idx} has an invalid 'priority'.")
        priority = Priority[raw_priority.upper()]

        raw_due = item.get("due")
        if raw_due is None or raw_due == "":
            due = None
        elif isinstance(raw_due, str):
            try:
                due = date.fromisoformat(raw_due)
            except ValueError as exc:
                raise ValueError(f"Task at index {idx} has an invalid 'due' date.") from exc
        else:
            raise ValueError(f"Task at index {idx} has an invalid 'due' date.")

        raw_tags = item.get("tags", [])
        if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
            raise ValueError(f"Task at index {idx} has invalid 'tags'.")
        tags = {t.strip() for t in raw_tags if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task at index {idx} has an invalid 'done' flag.")

        raw_id = item.get("id")
        if raw_id is None:
            task_id = uuid.uuid4().hex
        elif isinstance(raw_id, str) and raw_id.strip() and len(raw_id.strip()) <= 128:
            task_id = raw_id.strip()
        else:
            raise ValueError(f"Task at index {idx} has an invalid 'id'.")

        raw_created_at = item.get("created_at")
        if raw_created_at is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(raw_created_at, str):
            try:
                created_at = datetime.fromisoformat(raw_created_at)
            except ValueError as exc:
                raise ValueError(f"Task at index {idx} has an invalid 'created_at'.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            else:
                created_at = created_at.astimezone(timezone.utc)
        else:
            raise ValueError(f"Task at index {idx} has an invalid 'created_at'.")

        new_workspace.add(
            Task(
                title=title.strip(),
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                id=task_id,
                created_at=created_at,
            )
        )

    return new_workspace


@app.route("/")
def index():
    return _render_index()


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        flash(f"Task title is required and must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return _render_index(400)

    raw_priority = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    if raw_priority not in Priority.__members__:
        flash("Invalid task priority.", "error")
        return _render_index(400)
    priority = Priority[raw_priority]

    raw_due = request.form.get("due", "").strip()
    if raw_due:
        try:
            due = date.fromisoformat(raw_due)
        except ValueError:
            flash("Invalid due date format. Expected YYYY-MM-DD.", "error")
            return _render_index(400)
    else:
        due = None

    tags = _parse_tags(request.form.get("tags", ""))
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/download")
def download_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name.strip().lower()).strip("-")
    filename = f"{safe_name or 'taskboard'}.json"
    return send_file(
        io.BytesIO(payload.encode("utf-8")),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Please select a board file to upload.", "error")
        return _render_index(400)

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        imported = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Uploaded file is not valid UTF-8 JSON.", "error")
        return _render_index(400)
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return _render_index(400)

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash(f"Board '{workspace.name}' uploaded ({len(workspace.tasks)} tasks).", "success")
    return redirect(url_for("index"))


@app.errorhandler(413)
def handle_file_too_large(_error):
    flash("Uploaded file is too large (max 2 MiB).", "error")
    return _render_index(413)


if __name__ == "__main__":
    app.run()