from __future__ import annotations

import json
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
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB upload limit

MAX_TITLE_LENGTH = 200
MAX_BOARD_TASKS = 10_000
MAX_TAGS_PER_TASK = 50
MAX_TAG_LENGTH = 50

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

def serialize_workspace(ws: Workspace) -> dict:
    return {
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "priority": t.priority.name,
                "due": t.due.isoformat() if t.due else None,
                "tags": sorted(t.tags),
                "done": t.done,
                "created_at": t.created_at.isoformat(),
            }
            for t in ws.tasks.values()
        ],
    }


def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    version = data.get("version", 1)
    if isinstance(version, bool) or version != 1:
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
    if len(raw_tasks) > MAX_BOARD_TASKS:
        raise ValueError(f"Board exceeds maximum of {MAX_BOARD_TASKS} tasks.")

    ws = Workspace(name=name.strip(), owner=owner.strip())
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task #{idx + 1} must be an object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"Task #{idx + 1} has an invalid or empty title.")
        title = title.strip()
        if len(title) > MAX_TITLE_LENGTH:
            raise ValueError(f"Task #{idx + 1} title exceeds {MAX_TITLE_LENGTH} characters.")

        priority_name = item.get("priority", Priority.MEDIUM.name)
        if not isinstance(priority_name, str) or priority_name not in Priority.__members__:
            raise ValueError(f"Task #{idx + 1} has an invalid priority: {priority_name!r}.")
        priority = Priority[priority_name]

        due_raw = item.get("due")
        due: date | None = None
        if due_raw is not None:
            if not isinstance(due_raw, str):
                raise ValueError(f"Task #{idx + 1} has an invalid due date.")
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid due date: {due_raw!r}.") from exc

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(tag, str) for tag in tags_raw):
            raise ValueError(f"Task #{idx + 1} 'tags' must be a list of strings.")
        tags = {tag.strip() for tag in tags_raw if tag.strip()}
        if len(tags) > MAX_TAGS_PER_TASK or any(len(tag) > MAX_TAG_LENGTH for tag in tags):
            raise ValueError(f"Task #{idx + 1} has too many or overly long tags.")

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task #{idx + 1} 'done' must be a boolean.")

        task_id = item.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not task_id.strip() or len(task_id.strip()) > 128:
            raise ValueError(f"Task #{idx + 1} has an invalid 'id'.")
        else:
            task_id = task_id.strip()

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif not isinstance(created_raw, str):
            raise ValueError(f"Task #{idx + 1} has an invalid 'created_at'.")
        else:
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid 'created_at'.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)

        ws.add(
            Task(
                title=title,
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                id=task_id,
                created_at=created_at,
            )
        )
    return ws


def _render_index(status: int = 200):
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    html = render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )
    return html if status == 200 else (html, status)


@app.route("/")
def index():
    return _render_index()


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return _render_index(400)
    if len(title) > MAX_TITLE_LENGTH:
        flash(f"Task title must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return _render_index(400)

    priority_raw = request.form.get("priority", Priority.MEDIUM.name).strip()
    if priority_raw not in Priority.__members__:
        flash("Invalid priority selected.", "error")
        return _render_index(400)
    priority = Priority[priority_raw]

    due_raw = request.form.get("due", "").strip()
    due: date | None = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Invalid due date format.", "error")
            return _render_index(400)

    tags_raw = request.form.get("tags", "")
    tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}
    if len(tags) > MAX_TAGS_PER_TASK or any(len(tag) > MAX_TAG_LENGTH for tag in tags):
        flash("Too many tags or a tag is too long.", "error")
        return _render_index(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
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
    payload = json.dumps(serialize_workspace(workspace), indent=2, ensure_ascii=False)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", workspace.name).strip("_") or "taskboard"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.json"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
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
    flash(f'Imported board "{workspace.name}" ({len(workspace.tasks)} tasks).', "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()