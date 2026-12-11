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
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit

BOARD_SCHEMA_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 200
MAX_TAG_LENGTH = 50
MAX_TASKS = 5000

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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

def _parse_tags(raw: str) -> set[str]:
    tags: set[str] = set()
    for part in raw.split(","):
        tag = part.strip()
        if tag:
            tags.add(tag[:MAX_TAG_LENGTH])
    return tags


def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "version": BOARD_SCHEMA_VERSION,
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
                "created_at": t.created_at.astimezone(timezone.utc).isoformat(),
            }
            for t in ws.tasks.values()
        ],
    }


def workspace_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    version = data.get("version", BOARD_SCHEMA_VERSION)
    if version != BOARD_SCHEMA_VERSION:
        raise ValueError(f"Unsupported board version: {version!r}.")

    name = data.get("name")
    owner = data.get("owner")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME_LENGTH:
        raise ValueError("Board 'name' must be a non-empty string.")
    if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > MAX_NAME_LENGTH:
        raise ValueError("Board 'owner' must be a non-empty string.")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board 'tasks' must be a list.")
    if len(raw_tasks) > MAX_TASKS:
        raise ValueError(f"Board contains too many tasks (max {MAX_TASKS}).")

    new_ws = Workspace(name=name.strip(), owner=owner.strip())
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task #{idx + 1} must be an object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE_LENGTH:
            raise ValueError(f"Task #{idx + 1} has an invalid 'title'.")

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str):
            raise ValueError(f"Task #{idx + 1} has an invalid 'priority'.")
        try:
            priority = Priority[priority_raw.strip().upper()]
        except KeyError as exc:
            raise ValueError(f"Task #{idx + 1} has unknown priority {priority_raw!r}.") from exc

        due_raw = item.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid 'due' date.") from exc
        else:
            raise ValueError(f"Task #{idx + 1} has an invalid 'due' date.")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError(f"Task #{idx + 1} has invalid 'tags'.")
        tags = {t.strip()[:MAX_TAG_LENGTH] for t in tags_raw if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task #{idx + 1} has an invalid 'done' flag.")

        task_id = item.get("id")
        if task_id is None or task_id == "":
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or len(task_id) > 128:
            raise ValueError(f"Task #{idx + 1} has an invalid 'id'.")

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                parsed_dt = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid 'created_at' timestamp.") from exc
            if parsed_dt.tzinfo is None:
                created_at = parsed_dt.replace(tzinfo=timezone.utc)
            else:
                created_at = parsed_dt.astimezone(timezone.utc)
        else:
            raise ValueError(f"Task #{idx + 1} has an invalid 'created_at' timestamp.")

        new_ws.add(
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

    return new_ws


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
    title = (request.form.get("title") or "").strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        flash(f"Title is required and must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return redirect(url_for("index"))

    priority_raw = (request.form.get("priority") or "MEDIUM").strip().upper()
    try:
        priority = Priority[priority_raw]
    except KeyError:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))

    due_raw = (request.form.get("due") or "").strip()
    due: date | None = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Invalid due date format.", "error")
            return redirect(url_for("index"))

    tags = _parse_tags(request.form.get("tags") or "")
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
    payload = json.dumps(workspace_to_dict(workspace), indent=2)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name.strip()).strip("-").lower() or "taskboard"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        imported = workspace_from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Invalid board file: could not parse UTF-8 JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash(f'Imported board "{workspace.name}" ({len(workspace.tasks)} tasks).', "success")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()